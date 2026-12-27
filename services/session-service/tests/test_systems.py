"""System sessions (api/session-service.md, 5.5): SES-14, SES-15 and the contract's cases 14
and 15, with the real policy engine.

A registered system signs in at Keycloak with its client credentials (a token whose azp is
sys-<system> and which carries ifp_system) and calls this path through api-door with an
assertion signed by its own key. It always gets the cell's "no wall" scope.

A second registered-looking identity, sys-other-system, has a key here (and no Keycloak client
and no contract): it stands for "an assertion of another identity" of case 15.
"""

from __future__ import annotations

import pytest

import conftest
from conftest import decode, error_code

SYSTEM = "sample-dashboard"
IDENTITY = "sys-sample-dashboard"
OTHER = "sys-other-system"
PATH = "/v1/system-sessions"


@pytest.fixture(autouse=True)
def other_system_key(monkeypatch):
    """Give sys-other-system a key pair in the test key folder (before `keys` is made)."""
    monkeypatch.setattr(conftest, "IDENTITIES", conftest.IDENTITIES + (OTHER,))


def system_token(realm, **changes) -> str:
    """A client-credentials token of the sample system, as Keycloak issues it
    (api/keycloak-realm.md, 7.3): no groups, no auth_time, both platform audiences."""
    claims = {"azp": IDENTITY, "ifp_groups": ..., "auth_time": ..., "name": ..., "ifp_system": SYSTEM,
              "sub": "5b0c6a43-0f6e-4b7e-9d36-6a6e1d2c3b4a", "preferred_username": f"service-account-{IDENTITY}",
              "aud": ["ifp-platform-eu", "ifp-platform-us"]}
    claims.update(changes)
    return realm.token("nina.none", **claims)


def ask(call, identity=IDENTITY, json=None, bearer=None, **kw):
    return call(identity, "POST", PATH, json={} if json is None else json,
                bearer=system_token(call.parts.realm) if bearer is None else bearer, **kw)


# ------------------------------------------------------------------ SES-14, case 14


def test_ses14_case14_a_registered_system_gets_a_no_wall_token_bound_to_its_key(call, parts):
    from ifp_common.assertion import Caller
    from ifp_common.errors import IfpError
    from ifp_common.session import verify_session_token

    response = ask(call)
    assert response.status_code == 201, response.text
    answer = response.json()
    header, raw = decode(answer["session_token"])
    assert header["kid"] == "eu.session-service.session"
    assert (raw["kind"], raw["sub"], raw["sub_type"], raw["roles"], raw["agent"]) == \
        ("system", f"system:{SYSTEM}", "system", [], None)
    assert (raw["wall_scope"], raw["walls"], raw["all_walls"], raw["holder"]) == ("eu-public", [], False, IDENTITY)
    assert (raw["contract"], raw["projection"], raw["purpose"]) == ("sys-sample-dashboard", "ops", "system_integration")
    assert raw["aud"] == ["systems-query", "graph-slot", "catalog-api", "audit-service"]  # case 30
    assert (raw["run"], raw["cnv"], raw["trn"], raw["qh"], raw["tp"]) == (None, None, None, None, {"mode": "latest"})
    assert raw["flags"] == {"steward": False, "oversight": False, "aggregate_only": False, "all_walls_basis": None,
                            "approval_id": None, "all_walls_exp": None}
    assert raw["exp"] - raw["iat"] == 600 and raw["region"] == "EU" and raw["cell"] == "eu"

    # Bound to its key: systems-query accepts it from sys-sample-dashboard only (check 6).
    keyset = parts.keys.keyset()
    claims = verify_session_token(answer["session_token"], "systems-query", keyset,
                                  Caller(identity=IDENTITY, jti="0" * 32), cell="eu")
    assert claims.holder == IDENTITY
    with pytest.raises(IfpError) as refused:
        verify_session_token(answer["session_token"], "systems-query", keyset,
                             Caller(identity=OTHER, jti="1" * 32), cell="eu")
    assert refused.value.code == "session_holder_mismatch"
    with pytest.raises(IfpError) as refused:
        verify_session_token(answer["session_token"], "query-api", keyset,
                             Caller(identity=IDENTITY, jti="2" * 32), cell="eu")
    assert refused.value.code == "session_wrong_audience"

    session = answer["session"]
    assert (session["kind"], session["sub"], session["wall_scope"], session["walls"], session["holder"],
            session["contract"], session["projection"], session["purpose"], session["region"]) == \
        ("system", f"system:{SYSTEM}", "eu-public", [], IDENTITY, "sys-sample-dashboard", "ops",
         "system_integration", "EU")
    assert session["sid"] == raw["sid"] and session["policy_decision_id"] == raw["pdi"]

    # The row and session.opened, with the system as actor.
    row = parts.store.rows[raw["sid"]]
    assert (row["kind"], row["sub"], row["holder"], row["wall_scope"], row["agent"]) == \
        ("system", f"system:{SYSTEM}", IDENTITY, "eu-public", None)
    [opened] = parts.audit.of_type("session.opened")
    assert opened["event_id"] == answer["audit_ref"]
    assert opened["ids"]["actor"] == f"system:{SYSTEM}" and opened["ids"]["wall_scope"] == "eu-public"
    assert opened["fields"]["kind"] == "system" and opened["fields"]["holder"] == IDENTITY
    assert opened["fields"]["asked_by"] == IDENTITY and opened["fields"]["contract"] == "sys-sample-dashboard"


def test_ses14_the_session_is_open_for_systems_query_and_ends_at_expires_at(call, parts):
    from ifp_common import clock

    sid = ask(call).json()["session"]["sid"]
    state = call("systems-query", "GET", f"/v1/sessions/{sid}/state")
    assert state.status_code == 200 and state.json()["open"] is True
    # Nobody may close a system session.
    for closer in ("ask-service", "oversight-service", "projection-builder", "xregion-broker"):
        response = call(closer, "POST", f"/v1/sessions/{sid}/close", json={"reason": "work_done"})
        assert response.status_code == 404, closer
    import datetime

    clock.freeze(clock.now() + datetime.timedelta(seconds=601))
    assert call("systems-query", "GET", f"/v1/sessions/{sid}/state").json()["open"] is False


def test_ses14_opa_is_asked_with_exactly_the_system_input(call, parts):
    from conftest import FakeOpa

    fake = FakeOpa("allow")
    parts.runtime.opa = fake.engine()
    assert ask(call).status_code == 201
    [document] = fake.inputs
    assert document == {
        "cell": "eu", "region": "EU", "caller": IDENTITY, "kind": "system",
        "subject": {"type": "system", "id": SYSTEM, "auth_time": None},
        "entitlements": {"roles": [], "regions": [], "mandates": [], "restricted_lists": [], "walls": []},
        "requested": {"wall_scope": "eu-public", "agent": None, "contract": "sys-sample-dashboard",
                      "purpose": "system_integration", "all_walls": False, "all_walls_basis": None,
                      "aggregate_only": False},
        "approval": None,
    }


# ------------------------------------------------------------------ SES-15: no walled scope


@pytest.mark.parametrize("body", [
    {"wall_scope": "eu-m001"}, {"context_id": "eu-m001"}, {"walls": ["M-EU-001"]}, {"scope": ["M-EU-001"]},
    {"contract": "risk"}, {"holder": "sys-sample-dashboard"}, [], "eu-m001", None,
])
def test_ses15_a_system_cannot_ask_for_a_walled_scope(call, parts, body):
    response = call(IDENTITY, "POST", PATH, json=body, bearer=system_token(parts.realm))
    assert (response.status_code, error_code(response)) == (422, "validation_failed")
    assert not parts.store.rows and not parts.audit.of_type("session.opened")


def test_ses15_the_policy_refuses_walled_scopes_to_systems(real_opa):
    """The second barrier: even if a system session were derived with a walled scope, opa says
    "walled scopes are not available to systems" (system_scope_not_public)."""
    import httpx

    from app.opa import session_input

    def decide(scope):
        document = session_input(cell="eu", region="EU", caller=IDENTITY, kind="system", subject_type="system",
                                 subject_id=SYSTEM, auth_time=None, entitlements={}, wall_scope=scope, agent=None,
                                 contract="sys-sample-dashboard", purpose="system_integration")
        return httpx.post(real_opa + "/v1/data/ifp/session", json={"input": document}).json()["result"]

    assert decide("eu-public")["allow"] is True
    for scope in ("eu-m001", "eu-m002", "eu-rl01", "eu-all"):
        result = decide(scope)
        assert result["allow"] is False and "system_scope_not_public" in result["deny"], scope


def test_ses15_no_body_or_a_body_that_is_not_json(call, parts):
    token = system_token(parts.realm)
    for content in (b"", b"{", b"{} {}", b'{"a":1'):
        response = call.client.post(PATH, content=content, headers={
            "X-IFP-Assertion": parts.keys.assertion(IDENTITY, "POST", PATH), "Authorization": "Bearer " + token,
            "Content-Type": "application/json"})
        assert (response.status_code, error_code(response)) == (422, "validation_failed"), content


# ------------------------------------------------------------------ case 15 and the other refusals


def test_case15_an_assertion_of_another_identity_with_the_systems_token(call, parts):
    response = ask(call, identity=OTHER)
    assert (response.status_code, error_code(response)) == (403, "system_key_mismatch")
    [event] = parts.audit.of_type("session.refused")
    assert event["reason_code"] == "system_key_mismatch" and event["ids"]["actor"] == f"system:{SYSTEM}"
    assert response.json()["error"]["audit_ref"] == event["event_id"]
    assert not parts.store.rows


def test_case15_a_persons_token(call, parts):
    response = ask(call, bearer=parts.realm.token("rob.risk"))
    assert (response.status_code, error_code(response)) == (403, "keycloak_client_not_allowed")
    response = ask(call, bearer=parts.realm.token("olga.ops"))
    assert (response.status_code, error_code(response)) == (403, "keycloak_client_not_allowed")
    assert not parts.store.rows


def test_a_service_that_is_not_a_system_may_not_ask(call, parts):
    for identity in ("ask-service", "oversight-service", "systems-query", "wall-tests"):
        response = ask(call, identity=identity)
        assert (response.status_code, error_code(response)) == (403, "caller_not_allowed"), identity
    response = call(None, "POST", PATH, json={}, bearer=system_token(parts.realm))
    assert (response.status_code, error_code(response)) == (401, "assertion_missing")


@pytest.mark.parametrize("changes", [
    {"ifp_system": ...},                    # no ifp_system: not a registered system's token
    {"ifp_system": "other-system"},          # a client that is not sys-<ifp_system>
    {"ifp_system": ""},
    {"azp": "sys-other-system", "ifp_system": "other-system"},   # no such Keycloak client here
    {"azp": "ifp-portal-eu"},
])
def test_a_token_that_is_not_a_registered_systems_own(call, parts, changes):
    response = ask(call, bearer=system_token(parts.realm, **changes))
    assert (response.status_code, error_code(response)) == (403, "keycloak_client_not_allowed")
    assert not parts.store.rows


def test_keycloak_checks_come_first(call, parts):
    from cryptography.hazmat.primitives.asymmetric import rsa

    response = ask(call, bearer=system_token(parts.realm, aud=["ifp-platform-us"]))
    assert (response.status_code, error_code(response)) == (401, "keycloak_wrong_audience")
    other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    response = ask(call, bearer=parts.realm.token("nina.none", key=other_key, azp=IDENTITY, ifp_system=SYSTEM))
    assert (response.status_code, error_code(response)) == (401, "keycloak_token_invalid")
    response = call(IDENTITY, "POST", PATH, json={})
    assert (response.status_code, error_code(response)) == (401, "unauthenticated")


def test_policy_says_no_or_cannot_be_asked(call, parts):
    from conftest import FakeOpa

    parts.runtime.opa = FakeOpa("deny").engine()
    response = ask(call)
    assert (response.status_code, error_code(response)) == (403, "policy_denied")
    assert parts.audit.of_type("session.refused")[-1]["reason_code"] == "policy_denied"
    parts.runtime.opa = FakeOpa("down").engine()
    response = ask(call)
    assert (response.status_code, error_code(response)) == (503, "policy_unavailable")
    assert not parts.store.rows


def test_audit_down_no_token_and_no_row(call, parts):
    parts.audit.fail_types = {"session.opened"}
    response = ask(call)
    assert (response.status_code, error_code(response)) == (503, "audit_unavailable")
    assert not parts.store.rows and parts.store.rolled_back == 1


def test_the_system_contract_is_found_by_its_system(policy):
    from app.systems import system_contract

    contract = system_contract(policy, SYSTEM)
    assert (contract.contract, contract.projection, contract.purpose) == \
        ("sys-sample-dashboard", "ops", "system_integration")
    assert system_contract(policy, "other-system") is None
    assert policy.system_clients() == [IDENTITY]
