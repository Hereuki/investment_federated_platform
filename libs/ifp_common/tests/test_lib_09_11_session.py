"""Session tokens: test plan cases LIB-09 to LIB-11, and the ways a check could be bypassed
(tokens.md, section 3). Approval tokens and the "still open" check are in
test_session_approval_open.py."""

import base64
import hashlib
import hmac
import json

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ed25519, rsa

from conftest import NOW, T0, KeyVolume, at, full_session_claims, policy_data, session_claims
from ifp_common import _jws, clock
from ifp_common.assertion import AssertionSigner, Caller
from ifp_common.errors import IfpError
from ifp_common.session import SessionClaims, sign_approval_token, sign_session_token, verify_session_token
from ifp_common import walls
from ifp_common.walls import NOT_HELD, PolicyDataError

KID = "eu.session-service.session"
AGENT = Caller("agent-risk-m001", "a" * 32)
NO_FLAGS = {"steward": False, "oversight": False, "aggregate_only": False, "all_walls_basis": None,
            "approval_id": None, "all_walls_exp": None}


def refused(token, keyset, audience="query-api", caller=None, **kw) -> tuple[int, str]:
    with pytest.raises(IfpError) as error:
        verify_session_token(token, audience, keyset, caller, cell="eu", **kw)
    return error.value.status, error.value.code


def by_hand(volume, claims: dict, *, typ="ifp-session+jwt", kid=KID, key=None) -> str:
    """A token signed with the real session key (or any other), with any claims."""
    return _jws.encode(typ, kid, claims, key or volume.keys[("session-service", "session")])


def part(value) -> str:
    return base64.urlsafe_b64encode(json.dumps(value, separators=(",", ":")).encode()).rstrip(b"=").decode()


@pytest.fixture
def issuer(session_volume, be):
    """This process is session-service of the EU cell."""
    be(session_volume, "session-service")
    return session_volume


# ---------------------------------------------------------------- the format


def test_a_session_token_has_the_header_and_claims_of_the_contract(issuer, scopes, frozen_now):
    token = sign_session_token(session_claims(), scopes=scopes)
    assert jwt.get_unverified_header(token) == {"alg": "EdDSA", "typ": "ifp-session+jwt", "kid": KID}
    claims = jwt.decode(token, issuer.keys[("session-service", "session")].public_key(), algorithms=["EdDSA"],
                        options={"verify_exp": False, "verify_nbf": False, "verify_iat": False,
                                 "verify_aud": False})
    assert claims == full_session_claims()  # iss, cell and jti were filled in; nothing else changed
    assert claims["iss"] == "session-service" and claims["cell"] == "eu" and claims["jti"] == claims["sid"]


def test_the_checked_claims_expose_what_services_read(issuer, scopes, frozen_now):
    token = sign_session_token(session_claims(), scopes=scopes)
    claims = verify_session_token(token, "query-api", issuer.keyset(), AGENT, cell="eu", scopes=scopes)
    assert isinstance(claims, SessionClaims)
    assert claims.sub == "person:7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10" and claims.sub_type == "person"
    assert claims.agent == "risk" and claims.projection == "risk" and claims.contract == "risk"
    assert claims.wall_scope == "eu-m001" and claims.walls == ["M-EU-001"] and claims.all_walls is False
    assert claims.region == "EU" and claims.cell == "eu" and claims.purpose == "risk_oversight"
    assert claims.run == "run_3c9a7e1b5d2f4a6c8e0b1d3f5a7c9e1b"
    assert claims.cnv == "cnv_a1b2c3d4e5f60718293a4b5c6d7e8f90"
    assert claims.trn == "trn_f0e1d2c3b4a5968778695a4b3c2d1e0f"
    assert claims.qh == "p3Yk0n1mHq7uV9sXw2bD4fG6jL8zQ0rT1yU3iO5aS7c"
    assert claims.sid == "ses_0b6e1f4a9c2d4e7f8a1b3c5d7e9f0a2b" and claims.kind == "agent"
    assert claims.holder == "agent-risk-m001" and claims.roles == ["risk-analyst"]
    assert claims.tp == {"mode": "latest"} and claims.flags["steward"] is False
    assert (claims.iat, claims.exp) == (T0, T0 + 600) and "query-api" in claims.aud
    assert claims.raw == full_session_claims()
    # The session sees rows of its one scope and rows behind no wall, and nothing else.
    assert claims.sees([]) and claims.sees(["M-EU-001"])
    assert not claims.sees(["M-EU-002"]) and not claims.sees(["M-EU-001", "M-EU-002"])
    with pytest.raises(Exception):
        claims.wall_scope = "eu-all"  # the claims cannot be changed after the check


def test_walls_are_filled_in_from_the_one_named_scope(issuer, scopes, frozen_now):
    token = sign_session_token(session_claims(walls=..., all_walls=...), scopes=scopes)
    claims = verify_session_token(token, "query-api", issuer.keyset(), cell="eu")
    assert claims.walls == ["M-EU-001"] and claims.all_walls is False
    public = sign_session_token(session_claims(wall_scope="eu-public", walls=..., all_walls=...), scopes=scopes)
    assert verify_session_token(public, "query-api", issuer.keyset(), cell="eu").walls == []


# ---------------------------------------------------------------- LIB-09


def test_lib_09_a_valid_session_token_is_accepted(issuer, scopes, frozen_now):
    token = sign_session_token(session_claims(), scopes=scopes)
    for audience in ("query-api", "llm-gateway", "graph-slot", "catalog-api", "audit-service"):
        assert verify_session_token(token, audience, issuer.keyset(), cell="eu").sid.startswith("ses_")


def test_lib_09_four_refusals_with_four_different_codes(issuer, scopes, frozen_now, tmp_path):
    keyset = issuer.keyset()
    good = sign_session_token(session_claims(), scopes=scopes)

    # 1. bad signature: the right claims, signed by someone who does not hold the session key
    forged = by_hand(issuer, full_session_claims(), key=ed25519.Ed25519PrivateKey.generate())
    bad_signature = refused(forged, keyset)

    # 2. expired
    clock.freeze(at(600 + 6))
    expired = refused(good, keyset)
    clock.freeze(NOW)

    # 3. issued for other recipients
    other_recipient = refused(good, keyset, audience="steward-query")

    # 4. signed with the other cell's session key
    us = KeyVolume(tmp_path / "us-keys", "us")
    us.add("session-service", "session")
    us_token = _jws.encode("ifp-session+jwt", "us.session-service.session",
                           full_session_claims("us", region="US", wall_scope="us-m001", walls=["M-US-001"]),
                           us.keys[("session-service", "session")])
    other_cell = refused(us_token, keyset)

    assert bad_signature == (401, "session_invalid")
    assert expired == (401, "session_expired")
    assert other_recipient == (403, "session_wrong_audience")
    assert other_cell == (403, "wrong_cell")
    assert len({bad_signature[1], expired[1], other_recipient[1], other_cell[1]}) == 4


def test_lib_09_the_other_cell_s_key_does_not_work_under_this_cell_s_key_id(issuer, frozen_now):
    """The other cell's session service signs a token that names THIS cell everywhere."""
    us_key = ed25519.Ed25519PrivateKey.generate()
    token = by_hand(issuer, full_session_claims(), key=us_key)  # kid eu.session-service.session
    assert refused(token, issuer.keyset()) == (401, "session_invalid")


def test_lib_09_the_bounds_of_expiry_are_exact(issuer, scopes):
    clock.freeze(NOW)
    keyset = issuer.keyset()
    token = sign_session_token(session_claims(), scopes=scopes)
    clock.freeze(at(600))
    verify_session_token(token, "query-api", keyset, cell="eu")       # the last second
    clock.freeze(at(605))
    verify_session_token(token, "query-api", keyset, cell="eu")       # exp + 5: inside the leeway
    clock.freeze(at(606))
    assert refused(token, keyset) == (401, "session_expired")          # exp + 6: one second too late
    # not valid yet: nbf up to 5 seconds ahead is tolerated, 6 is not
    clock.freeze(at(-5))
    verify_session_token(token, "query-api", keyset, cell="eu")
    clock.freeze(at(-6))
    assert refused(token, keyset) == (401, "session_expired")


def test_no_session_token_is_session_missing(issuer):
    assert refused(None, issuer.keyset()) == (401, "session_missing")
    assert refused("", issuer.keyset()) == (401, "session_missing")


# ---------------------------------------------------------------- LIB-10: never two wall scopes


TWO_SCOPES = [
    {"wall_scope": ["eu-m001", "eu-m002"]},
    {"wall_scope": "eu-m001,eu-m002"},
    {"wall_scope": "eu-m001 eu-m002"},
    {"wall_scope": "eu-m001+eu-m002"},
    {"wall_scope": "eu-m001-eu-m002"},
    {"wall_scope": "eu-m001|eu-m002"},
    {"wall_scope": "eu-m001\neu-m002"},
    {"wall_scope": {"eu-m001": True, "eu-m002": True}},
    {"wall_scope": "eu-m001", "wall_scopes": ["eu-m001", "eu-m002"]},
    {"wall_scope": "eu-m001", "wall_scope_2": "eu-m002"},
]
WALLS_OF_TWO_SCOPES = [
    {"wall_scope": "eu-m001", "walls": ["M-EU-001", "M-EU-002"]},   # one name, the walls of two
    {"wall_scope": "eu-m001", "walls": ["M-EU-002"]},               # one name, the walls of another
    {"wall_scope": "eu-public", "walls": ["M-EU-001"]},
    {"wall_scope": "eu-m001", "walls": ["M-EU-001", "RL-EU-01"]},
    {"wall_scope": "eu-m001", "walls": []},                          # fewer walls than the scope has
]


@pytest.mark.parametrize("over", TWO_SCOPES + WALLS_OF_TWO_SCOPES)
def test_lib_10_the_maker_refuses_to_build_a_token_with_two_wall_scopes(issuer, scopes, frozen_now, over):
    with pytest.raises(ValueError) as error:
        sign_session_token(session_claims(**over), scopes=scopes)
    assert "cannot be built" in str(error.value)


@pytest.mark.parametrize("over", TWO_SCOPES)
def test_lib_10_the_checker_refuses_a_two_scope_token_built_by_hand(issuer, frozen_now, over):
    """Signed with the REAL session key, so only the claim check can refuse it. It does so
    with the registered scopes (the default) and without them."""
    token = by_hand(issuer, full_session_claims(**over))
    assert refused(token, issuer.keyset()) == (401, "session_invalid")
    assert refused(token, issuer.keyset(), scopes=NOT_HELD) == (401, "session_invalid")


@pytest.mark.parametrize("over", WALLS_OF_TWO_SCOPES)
def test_lib_10_the_checker_with_the_scope_list_refuses_walls_beyond_the_named_scope(
        issuer, scopes, frozen_now, over):
    token = by_hand(issuer, full_session_claims(**over))
    assert refused(token, issuer.keyset(), scopes=scopes) == (401, "session_invalid")


# One scope id, but walls that are not the walls of that scope. Signed with the real key.
UNION_TOKENS = WALLS_OF_TWO_SCOPES + [
    {"wall_scope": "eu-m001", "walls": ["M-EU-001", "M-EU-002", "RL-EU-01"]},  # every wall of the cell
    {"wall_scope": "eu-public", "walls": ["M-EU-001", "M-EU-002", "RL-EU-01"]},
    {"wall_scope": "eu-zzz", "walls": ["M-EU-001", "M-EU-002"]},               # a scope nobody registered
    {"wall_scope": "eu-zzz", "walls": []},
    {"wall_scope": "eu-m001", "walls": ["M-US-001"]},                          # a wall of the other cell
]


@pytest.mark.parametrize("over", UNION_TOKENS)
def test_lib_10_the_checker_refuses_the_walls_of_two_scopes_by_default(issuer, frozen_now, over):
    """No `scopes` argument: the checker reads the registered scopes of its image and refuses
    walls that are not exactly the walls of the one named scope."""
    token = by_hand(issuer, full_session_claims(**over))
    assert refused(token, issuer.keyset()) == (401, "session_invalid")
    assert refused(token, issuer.keyset(), caller=AGENT) == (401, "session_invalid")


def test_lib_10_the_default_accepts_exactly_the_walls_of_each_registered_scope(issuer, frozen_now):
    for scope, scope_walls in (("eu-m001", ["M-EU-001"]), ("eu-m002", ["M-EU-002"]), ("eu-rl01", ["RL-EU-01"]),
                               ("eu-public", [])):
        token = by_hand(issuer, full_session_claims(wall_scope=scope, walls=scope_walls))
        claims = verify_session_token(token, "query-api", issuer.keyset(), cell="eu")
        assert (claims.wall_scope, claims.walls) == (scope, scope_walls)


def test_lib_10_without_policy_data_the_checker_accepts_nothing(issuer, scopes, frozen_now, no_policy_data):
    """An image without policy data and a service that did not say so: the walls cannot be
    compared, so no token is accepted - not even a good one. The error names the file."""
    keyset = issuer.keyset()
    good = sign_session_token(session_claims(), scopes=scopes)
    union = by_hand(issuer, full_session_claims(walls=["M-EU-001", "M-EU-002"]))
    for token in (good, union, None, "junk"):
        with pytest.raises(PolicyDataError) as stopped:
            verify_session_token(token, "query-api", keyset, cell="eu")
        assert (stopped.value.status, stopped.value.code) == (500, "internal_error")
        assert "image-generated-policy-data.json" in str(stopped.value) and "NOT_HELD" in str(stopped.value)
        assert "image-generated-policy-data.json" not in stopped.value.message  # nothing of it reaches a caller
    # the same service with scopes given works
    assert verify_session_token(good, "query-api", keyset, cell="eu", scopes=scopes).sid.startswith("ses_")
    assert refused(union, keyset, scopes=scopes) == (401, "session_invalid")


def test_lib_10_policy_data_that_cannot_be_read_is_not_no_policy_data(issuer, scopes, frozen_now,
                                                                        image_policy_data):
    keyset = issuer.keyset()
    good = sign_session_token(session_claims(), scopes=scopes)
    for content in ("{", "[]", '{"ifp": {"wall_scopes": {"eu-m001": {"cell": "us"}}}}', "\ufffe"):
        image_policy_data.write_text(content, encoding="utf-16" if content == "\ufffe" else "utf-8")
        with pytest.raises(PolicyDataError):
            verify_session_token(good, "query-api", keyset, cell="eu")
    # policy data that registers no scope at all: every token names an unregistered scope
    image_policy_data.write_text('{"ifp": {}}')
    assert refused(good, keyset) == (401, "session_invalid")


def test_lib_10_a_service_without_policy_data_says_so_and_only_then_the_walls_are_not_compared(
        issuer, scopes, frozen_now, no_policy_data):
    """The opt-out, for images that hold no policy data. It is a stated limit, not a check:
    with it the walls of a token are believed as the session key signed them."""
    keyset = issuer.keyset()
    good = sign_session_token(session_claims(), scopes=scopes)
    assert verify_session_token(good, "audit-service", keyset, cell="eu", scopes=NOT_HELD).walls == ["M-EU-001"]
    union = by_hand(issuer, full_session_claims(walls=["M-EU-001", "M-EU-002"]))
    assert verify_session_token(union, "audit-service", keyset, cell="eu", scopes=NOT_HELD).walls == [
        "M-EU-001", "M-EU-002"]
    # every other rule still holds
    assert refused(by_hand(issuer, full_session_claims(wall_scope="eu-m001,eu-m002")), keyset,
                   scopes=NOT_HELD) == (401, "session_invalid")
    assert refused(good, keyset, audience="steward-query", scopes=NOT_HELD) == (403, "session_wrong_audience")
    # the maker has no such word: it never signs without the registered scopes
    for no_scopes in (NOT_HELD, {}, "eu-m001", False):
        with pytest.raises(TypeError):
            sign_session_token(session_claims(), scopes=no_scopes)
    with pytest.raises(PolicyDataError):
        sign_session_token(session_claims())
    for no_scopes in ({}, "eu-m001", False, 0):
        with pytest.raises(TypeError):
            verify_session_token(good, "query-api", keyset, cell="eu", scopes=no_scopes)


def test_lib_10_a_scope_that_is_not_registered_or_of_another_cell_is_refused(issuer, scopes, frozen_now):
    for scope in ("eu-m003", "us-m001", "eu-", "m001", "", None, 7):
        with pytest.raises(ValueError):
            sign_session_token(session_claims(wall_scope=scope, walls=..., all_walls=...), scopes=scopes)
    # by hand: another cell's scope in a token of this cell
    token = by_hand(issuer, full_session_claims(wall_scope="us-m001", walls=["M-US-001"]))
    assert refused(token, issuer.keyset(), scopes=NOT_HELD) == (401, "session_invalid")
    assert refused(token, issuer.keyset()) == (401, "session_invalid")
    token = by_hand(issuer, full_session_claims(wall_scope="eu-m003", walls=[]))
    assert refused(token, issuer.keyset(), scopes=scopes) == (401, "session_invalid")


def test_lib_10_the_maker_reads_the_scopes_of_the_image_when_none_are_given(issuer, frozen_now, monkeypatch,
                                                                             tmp_path):
    path = tmp_path / "data.json"
    path.write_text(json.dumps(policy_data()))
    monkeypatch.setattr(walls, "DEFAULT_POLICY_DATA", str(path))
    assert sign_session_token(session_claims())
    # With policy data that registers no scope (the skeleton's), nothing can be signed.
    path.write_text('{"ifp": {}}')
    with pytest.raises(ValueError):
        sign_session_token(session_claims())
    # A changed file is read again; an unchanged one is read once.
    widened = policy_data()
    widened["ifp"]["wall_scopes"]["eu-m001"]["walls"] = ["M-EU-001", "M-EU-002"]
    path.write_text(json.dumps(widened))
    assert walls.default_scopes().walls_of("eu-m001") == {"M-EU-001", "M-EU-002"}
    assert walls.default_scopes() is walls.default_scopes()
    with pytest.raises(ValueError):
        sign_session_token(session_claims())  # walls ["M-EU-001"] are no longer the walls of eu-m001


# ---------------------------------------------------------------- LIB-11: a Keycloak-shaped token


def test_lib_11_a_keycloak_shaped_token_is_refused_where_a_session_token_is_expected(issuer, frozen_now):
    keyset = issuer.keyset()
    keycloak_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    keycloak_claims = {
        "iss": "http://localhost:8082/realms/ifp", "aud": "ifp-platform-eu", "azp": "ifp-portal-eu",
        "sub": "7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10", "preferred_username": "rob.risk",
        "auth_time": T0 - 300, "iat": T0 - 10, "exp": T0 + 290, "typ": "Bearer",
        "ifp_groups": ["/roles/risk-analyst", "/regions/EU", "/mandates/M-EU-001"],
    }
    token = jwt.encode(keycloak_claims, keycloak_key, algorithm="RS256", headers={"kid": "kc-key-1"})
    assert refused(token, keyset) == (401, "session_invalid")
    # Also when it claims the session key id, or carries the full session claims.
    token = jwt.encode(keycloak_claims, keycloak_key, algorithm="RS256", headers={"kid": KID, "typ": "ifp-session+jwt"})
    assert refused(token, keyset) == (401, "session_invalid")
    token = jwt.encode(full_session_claims(), keycloak_key, algorithm="RS256",
                       headers={"kid": KID, "typ": "ifp-session+jwt"})
    assert refused(token, keyset) == (401, "session_invalid")


def test_lib_11_other_tokens_of_the_platform_are_refused_as_session_tokens(issuer, frozen_now):
    keyset = issuer.keyset()
    # a service assertion
    assertion_token = AssertionSigner("ask-service", "eu", issuer.keys[("ask-service", "assertion")]).make(
        "query-api", "POST", "/v1/x")
    assert refused(assertion_token, keyset) == (401, "session_invalid")
    # an approval token: signed with the same session key, but it is not a session token
    approval = sign_approval_token({
        "aud": "registry-api", "apr": "apr_4d3c2b1a0f9e8d7c6b5a4f3e2d1c0b9a", "kind": "restriction_add",
        "requested_by": "0a1b2c3d", "approved_by": "9f8e7d6c", "target": {}, "reason_code": "correction",
        "iat": T0, "exp": T0 + 120,
    })
    assert refused(approval, keyset) == (401, "session_invalid")
    # the full session claims under another token type
    assert refused(by_hand(issuer, full_session_claims(), typ="ifp-approval+jwt"), keyset) == (401, "session_invalid")
    assert refused(by_hand(issuer, full_session_claims(), typ="ifp-sa+jwt"), keyset) == (401, "session_invalid")
    assert refused(by_hand(issuer, full_session_claims(), typ="JWT"), keyset) == (401, "session_invalid")


# ---------------------------------------------------------------- bypass attempts


def test_a_service_s_assertion_key_cannot_sign_a_session_token(issuer, frozen_now):
    keyset = issuer.keyset()
    ask_key = issuer.keys[("ask-service", "assertion")]
    for kid in ("eu.ask-service.assertion", "eu.ask-service.session", KID, "eu.session-service.assertion"):
        token = by_hand(issuer, full_session_claims(), kid=kid, key=ask_key)
        assert refused(token, keyset) == (401, "session_invalid"), kid
    # session-service's own ASSERTION key is not the session key either
    token = by_hand(issuer, full_session_claims(), kid="eu.session-service.assertion",
                    key=issuer.keys[("session-service", "assertion")])
    assert refused(token, keyset) == (401, "session_invalid")
    token = by_hand(issuer, full_session_claims(), key=issuer.keys[("session-service", "assertion")])
    assert refused(token, keyset) == (401, "session_invalid")


def test_algorithm_none_and_hs256_are_refused(issuer, frozen_now):
    keyset = issuer.keyset()
    for alg in ("none", "None", "NONE"):
        unsigned = part({"alg": alg, "typ": "ifp-session+jwt", "kid": KID}) + "." + part(full_session_claims())
        assert refused(unsigned + ".", keyset) == (401, "session_invalid")
    public_file = open(issuer.public_path("session-service", "session"), "rb").read()
    unsigned = part({"alg": "HS256", "typ": "ifp-session+jwt", "kid": KID}) + "." + part(full_session_claims())
    mac = hmac.new(public_file, unsigned.encode(), hashlib.sha256).digest()
    token = unsigned + "." + base64.urlsafe_b64encode(mac).rstrip(b"=").decode()
    assert refused(token, keyset) == (401, "session_invalid")


def test_a_changed_claim_under_the_old_signature_is_refused(issuer, scopes, frozen_now):
    token = sign_session_token(session_claims(), scopes=scopes)
    head, body, signature = token.split(".")
    claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    for name, value in (("wall_scope", "eu-m002"), ("walls", ["M-EU-002"]), ("exp", T0 + 99999),
                        ("holder", "agent-client-m001"), ("sub", "person:someone-else"), ("region", "US")):
        new_body = part(dict(claims, **{name: value}))
        assert refused(".".join([head, new_body, signature]), issuer.keyset()) == (401, "session_invalid"), name


def test_the_holder_check_binds_the_token_to_one_untrusted_container(issuer, scopes, frozen_now):
    keyset = issuer.keyset()
    token = sign_session_token(session_claims(), scopes=scopes)
    ok = lambda caller: verify_session_token(token, "query-api", keyset, caller, cell="eu")  # noqa: E731
    assert ok(Caller("agent-risk-m001", "a" * 32)).holder == "agent-risk-m001"
    assert ok(Caller("ask-service", "a" * 32))     # a platform service may carry it
    assert ok(Caller("llm-gateway", "a" * 32))
    for thief in ("agent-risk-m002", "agent-client-m001", "sys-sample-dashboard", "agent-risk-m001x", "agent-"):
        assert refused(token, keyset, caller=Caller(thief, "a" * 32)) == (403, "session_holder_mismatch"), thief


def steward_claims(**over) -> dict:
    claims = session_claims(
        kind="steward", holder=None, agent=None, projection=None, contract="steward",
        aud=["steward-query", "neo4j-steward", "catalog-api", "audit-service"], purpose="stewardship",
        wall_scope="eu-public", walls=[], roles=["data-steward"], run=None, cnv=None, trn=None, qh=None,
        flags=dict(NO_FLAGS, steward=True),
    )
    claims.update(over)
    return {name: value for name, value in claims.items() if value is not ...}


def test_a_session_with_no_holder_cannot_be_presented_by_an_agent_or_a_system(issuer, scopes, frozen_now):
    token = sign_session_token(steward_claims(), scopes=scopes)
    keyset = issuer.keyset()
    assert verify_session_token(token, "steward-query", keyset, Caller("oversight-service", "a" * 32), cell="eu")
    assert refused(token, keyset, "steward-query", Caller("agent-ops-public", "a" * 32)) == (
        403, "session_holder_mismatch")
    assert refused(token, keyset, "steward-query", Caller("sys-sample-dashboard", "a" * 32)) == (
        403, "session_holder_mismatch")


def test_a_token_whose_cell_claim_is_the_other_cell_is_wrong_cell(issuer, frozen_now):
    """Signed with this cell's key, but made out for the other cell: check 4."""
    token = by_hand(issuer, full_session_claims("us", region="US", wall_scope="us-m001", walls=["M-US-001"]))
    assert refused(token, issuer.keyset()) == (403, "wrong_cell")
    good = by_hand(issuer, full_session_claims())
    with pytest.raises(IfpError) as error:
        verify_session_token(good, "query-api", issuer.keyset(), cell="us")
    assert error.value.code == "wrong_cell"


def test_the_checks_come_in_the_order_of_the_contract(issuer, scopes):
    clock.freeze(NOW)
    keyset = issuer.keyset()
    token = sign_session_token(session_claims(), scopes=scopes)
    thief = Caller("agent-client-m001", "a" * 32)
    clock.freeze(at(5000))
    # expired AND wrong audience AND wrong holder -> expired (check 3)
    assert refused(token, keyset, "steward-query", thief) == (401, "session_expired")
    clock.freeze(NOW)
    # wrong audience AND wrong holder -> wrong audience (check 5)
    assert refused(token, keyset, "steward-query", thief) == (403, "session_wrong_audience")
    # wrong holder alone (check 6)
    assert refused(token, keyset, "query-api", thief) == (403, "session_holder_mismatch")


BAD_CLAIMS = [
    {"iss": "ask-service"}, {"region": "US"}, {"cell": "global"}, {"aud": "query-api"},
    {"aud": []}, {"aud": ["query-api", "query-api"]}, {"sid": "ses_short"}, {"jti": "ses_" + "f" * 32},
    {"kind": "admin"}, {"sub_type": "system"}, {"sub": "7d0c4d2e"}, {"sub": "person:"},
    {"roles": "risk-analyst"}, {"holder": None}, {"holder": "sys-sample-dashboard"}, {"holder": "ask-service"},
    {"walls": ["M-EU-002", "M-EU-001"]}, {"walls": ["M-EU-001", "M-EU-001"]}, {"walls": "M-EU-001"},
    {"walls": None}, {"all_walls": "false"}, {"all_walls": True}, {"wall_scope": "eu-all"},
    {"run": "run_1"}, {"cnv": 5}, {"trn": "trn_"}, {"qh": "short"}, {"tp": {"mode": "fixed"}},
    {"tp": {"mode": "fixed", "as_of": "30 June 2026", "known_at": "2026-07-15T23:59:59Z"}}, {"tp": "latest"},
    {"flags": {}}, {"flags": ...}, {"pdi": ""}, {"purpose": None},
    {"iat": str(T0)}, {"exp": T0 + 601}, {"exp": T0 + 86400}, {"exp": T0}, {"nbf": T0 - 1}, {"nbf": T0 + 600},
    {"exp": float(T0 + 600)}, {"extra": True}, {"scope": "openid"},
    {"flags": dict(NO_FLAGS, steward=True)},
    {"flags": dict(NO_FLAGS, oversight=True)},
    {"flags": dict(NO_FLAGS, all_walls_exp=T0 + 300)},   # exp later than all_walls_exp
    {"flags": dict(NO_FLAGS, all_walls_basis="because")},
    {"flags": dict(NO_FLAGS, approval_id="apr_1")},
    {"flags": dict(NO_FLAGS, more=True)},
]


@pytest.mark.parametrize("over", BAD_CLAIMS)
def test_claims_that_break_a_rule_are_refused_by_maker_and_checker(issuer, scopes, frozen_now, over):
    with pytest.raises(ValueError):
        sign_session_token(full_session_claims(**over), scopes=scopes)
    # The checker refuses on the claim rules alone (no registered scopes to help) ...
    token = by_hand(issuer, full_session_claims(**over))
    assert refused(token, issuer.keyset(), scopes=NOT_HELD) == (401, "session_invalid")
    # ... and with them.
    assert refused(token, issuer.keyset()) == (401, "session_invalid")


def test_the_issuer_fields_cannot_be_set_by_the_caller_of_the_maker(issuer, scopes, frozen_now):
    for over in ({"iss": "ask-service"}, {"cell": "us"}, {"jti": "ses_" + "1" * 32}):
        with pytest.raises(ValueError):
            sign_session_token(session_claims(**over), scopes=scopes)


def test_the_kinds_of_the_contract_can_all_be_built_and_checked(issuer, scopes, frozen_now):
    keyset = issuer.keyset()

    system = session_claims(kind="system", sub="system:sample-dashboard", sub_type="system", roles=[], agent=None,
                            projection="risk", contract="sys-sample-dashboard", holder="sys-sample-dashboard",
                            wall_scope="eu-public", walls=[], run=None, cnv=None, trn=None, qh=None,
                            aud=["systems-query", "graph-slot", "catalog-api", "audit-service"])
    token = sign_session_token(system, scopes=scopes)
    assert verify_session_token(token, "systems-query", keyset, Caller("sys-sample-dashboard", "a" * 32), cell="eu")
    with pytest.raises(ValueError):  # rule 4: a system gets the no-wall scope, nothing else
        sign_session_token(dict(system, wall_scope="eu-m001", walls=["M-EU-001"]), scopes=scopes)

    build_test = session_claims(kind="build_test", sub="service:projection-builder", sub_type="service", roles=[],
                                holder=None, aud=["graph-slot"], exp=T0 + 900, cnv=None, trn=None, qh=None)
    token = sign_session_token(build_test, scopes=scopes)
    assert verify_session_token(token, "graph-slot", keyset, cell="eu").kind == "build_test"

    xregion = session_claims(kind="xregion", holder=None, aud=["xregion-query", "graph-slot", "audit-service"],
                             flags=dict(NO_FLAGS, aggregate_only=True))
    token = sign_session_token(xregion, scopes=scopes)
    assert verify_session_token(token, "xregion-query", keyset, cell="eu").flags["aggregate_only"] is True
    with pytest.raises(ValueError):
        sign_session_token(dict(xregion, flags=NO_FLAGS), scopes=scopes)

    all_walls = steward_claims(
        aud=["steward-query", "neo4j-steward", "neo4j-steward-allwalls", "catalog-api", "audit-service"],
        wall_scope="eu-all", walls=..., all_walls=...,
        flags=dict(NO_FLAGS, steward=True, all_walls_basis="approval",
                   approval_id="apr_4d3c2b1a0f9e8d7c6b5a4f3e2d1c0b9a", all_walls_exp=T0 + 1800),
    )
    token = sign_session_token(all_walls, scopes=scopes)
    claims = verify_session_token(token, "neo4j-steward-allwalls", keyset, cell="eu", scopes=scopes)
    assert claims.all_walls is True and claims.walls == [] and claims.wall_scope == "eu-all"
    assert claims.sees(["M-EU-001", "M-EU-002", "RL-EU-01"]) and claims.sees([])
    # An all-walls session needs its basis, its end and its approval; an agent never gets one.
    for broken in (
        dict(all_walls, flags=dict(all_walls["flags"], all_walls_basis=None)),
        dict(all_walls, flags=dict(all_walls["flags"], approval_id=None)),
        dict(all_walls, flags=dict(all_walls["flags"], all_walls_exp=None)),
        dict(all_walls, flags=dict(all_walls["flags"], all_walls_exp=T0 + 599)),
        session_claims(wall_scope="eu-all", walls=..., all_walls=...),
    ):
        with pytest.raises(ValueError):
            sign_session_token(broken, scopes=scopes)
    # A compliance officer's all-walls session has no approval, by rule.
    alone = dict(all_walls, roles=["compliance-officer"],
                 flags=dict(all_walls["flags"], oversight=True, all_walls_basis="compliance_role", approval_id=None))
    assert sign_session_token(alone, scopes=scopes)


def test_only_session_service_s_key_folder_can_sign(session_volume, be, scopes, frozen_now):
    be(session_volume, "ask-service")  # ask-service has no session.key in its own folder
    with pytest.raises(Exception) as error:
        sign_session_token(session_claims(), scopes=scopes)
    assert "session.key" in str(error.value)


def test_the_broker_checks_a_home_session_token_with_the_keys_of_the_caller_s_cell(two_cells, be, be_broker,
                                                                                   frozen_now):
    """api/xregion-broker.md, 5.3, checks 2 to 5: the broker has no cell of its own. It takes
    the cell from the caller's checked assertion (Caller.cell) and verifies the session token
    with that cell's session key, as that cell, for the audience "query-api"."""
    from ifp_common import keys

    tokens = {}
    for cell, region in (("eu", "EU"), ("us", "US")):
        be(two_cells.volumes[cell], "session-service")
        tokens[cell] = sign_session_token(session_claims(
            region=region, wall_scope=f"{cell}-m001", walls=[f"M-{region}-001"]))

    be_broker(two_cells)
    keysets = keys.load_keysets()
    for cell, other in (("eu", "us"), ("us", "eu")):
        caller = Caller("query-api", "a" * 32, cell=cell)  # what verify_assertion returned
        claims = verify_session_token(tokens[cell], "query-api", keysets[caller.cell], caller, cell=caller.cell)
        assert claims.cell == cell and claims.kind == "agent" and "query-api" in claims.aud
        # the other cell's token offered by this cell's query-api: check 4
        with pytest.raises(IfpError) as error:
            verify_session_token(tokens[other], "query-api", keysets[caller.cell], caller, cell=caller.cell)
        assert (error.value.status, error.value.code) == (403, "wrong_cell")
    # The broker's own cell is no cell of a session token: nothing passes by default.
    with pytest.raises(IfpError) as error:
        verify_session_token(tokens["eu"], "query-api", keysets["eu"])
    assert (error.value.status, error.value.code) == (403, "wrong_cell")
