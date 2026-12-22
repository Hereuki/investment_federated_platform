"""ifp_common.keycloak: the Keycloak token check of tokens.md, 2.5, and the entitlements of 2.4.

The library half of session-service cases SES-05 (each wrong token refused with its own
code) and SES-20 (a token with 200 groups). A test RSA key acts as Keycloak; the JWKS comes
from a callable or from an in-process HTTP transport, so no socket is opened.
"""

import asyncio
import json

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from conftest import T0
from ifp_common import keycloak as kc
from ifp_common.errors import IfpError

ISSUER = "http://localhost:8082/realms/ifp"
AUDIENCE = "ifp-platform-eu"
ALLOWED = ["ifp-portal-eu", "sys-sample-dashboard"]


class FakeKeycloak:
    """One realm key pair; mints tokens and hands out the JWKS."""

    def __init__(self, kid: str = "kc-key-1"):
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.kid = kid
        self.fetches = 0
        self.up = True
        self.extra_keys: list[dict] = []

    def jwks(self) -> dict:
        public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key()))
        public.update({"kid": self.kid, "use": "sig", "alg": "RS256"})
        return {"keys": [public] + self.extra_keys}

    async def source(self) -> dict:
        self.fetches += 1
        if not self.up:
            raise OSError("keycloak is down")
        return self.jwks()

    def token(self, *, key=None, kid=None, **changes) -> str:
        claims = {
            "iss": ISSUER, "aud": AUDIENCE, "azp": "ifp-portal-eu", "sub": "7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10",
            "preferred_username": "rob.risk", "name": "Rob Risk", "auth_time": T0 - 300, "iat": T0 - 10,
            "exp": T0 + 290, "typ": "Bearer",
            "ifp_groups": ["/roles/risk-analyst", "/regions/EU", "/mandates/M-EU-001", "/mandates/M-EU-002"],
        }
        claims.update(changes)
        claims = {name: value for name, value in claims.items() if value is not ...}
        return jwt.encode(claims, key or self.key, algorithm="RS256", headers={"kid": kid or self.kid})


@pytest.fixture
def realm():
    return FakeKeycloak()


@pytest.fixture
def verifier(realm, frozen_now):
    return kc.KeycloakVerifier(ISSUER, realm.source, AUDIENCE, ALLOWED)


def run(coro):
    return asyncio.run(coro)


def code_of(coro) -> tuple[int, str]:
    with pytest.raises(IfpError) as refused:
        run(coro)
    return refused.value.status, refused.value.code


def test_a_valid_exchanged_token_is_accepted(realm, verifier):
    claims = run(verifier.verify(realm.token()))
    assert claims.sub == "7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10"
    assert claims.azp == "ifp-portal-eu"
    assert claims.auth_time == T0 - 300
    assert claims.system is None
    assert kc.entitlements_from_claims(claims).as_dict() == {
        "roles": ["risk-analyst"], "regions": ["EU"], "mandates": ["M-EU-001", "M-EU-002"],
        "restricted_lists": [], "walls": ["M-EU-001", "M-EU-002"],
    }


def test_an_audience_list_is_accepted(realm, verifier):
    assert run(verifier.verify(realm.token(aud=["ifp-portal-eu", AUDIENCE]))).sub


@pytest.mark.parametrize("case,changes,expected", [
    ("no token", None, (401, "unauthenticated")),
    ("wrong issuer", {"iss": "http://keycloak:8080/realms/ifp"}, (401, "keycloak_token_invalid")),
    ("expired", {"exp": T0 - 6, "iat": T0 - 306}, (401, "keycloak_token_invalid")),
    ("issued in the future", {"iat": T0 + 60}, (401, "keycloak_token_invalid")),
    ("sign-in token, not exchanged", {"aud": "ifp-portal-eu"}, (401, "keycloak_wrong_audience")),
    ("audience of the other cell", {"aud": "ifp-platform-us"}, (401, "keycloak_wrong_audience")),
    ("unknown client", {"azp": "some-other-client"}, (403, "keycloak_client_not_allowed")),
    ("other cell's portal", {"azp": "ifp-portal-us"}, (403, "keycloak_client_not_allowed")),
    ("no subject", {"sub": ...}, (401, "keycloak_token_invalid")),
])
def test_each_wrong_token_has_its_code(realm, verifier, case, changes, expected):
    token = None if changes is None else realm.token(**changes)
    assert code_of(verifier.verify(token)) == expected, case


def test_the_leeway_is_five_seconds(realm, verifier):
    assert run(verifier.verify(realm.token(exp=T0 - 5)))
    assert code_of(verifier.verify(realm.token(exp=T0 - 6))) == (401, "keycloak_token_invalid")


def test_a_bad_signature_is_refused(realm, verifier):
    stranger = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    assert code_of(verifier.verify(realm.token(key=stranger))) == (401, "keycloak_token_invalid")
    head, body, signature = realm.token().split(".")
    other_body = jwt.utils.base64url_encode(json.dumps({"sub": "x", "iss": ISSUER}).encode()).decode()
    assert code_of(verifier.verify(".".join([head, other_body, signature]))) == (401, "keycloak_token_invalid")


def test_other_algorithms_are_refused(realm, verifier):
    hs = jwt.encode({"iss": ISSUER, "aud": AUDIENCE, "azp": "ifp-portal-eu", "sub": "a", "exp": T0 + 60},
                    "secret", algorithm="HS256", headers={"kid": realm.kid})
    assert code_of(verifier.verify(hs)) == (401, "keycloak_token_invalid")
    assert code_of(verifier.verify("not.a.token")) == (401, "keycloak_token_invalid")


def test_the_allowed_clients_can_be_replaced_for_one_call(realm, verifier):
    token = realm.token(azp="ifp-portal-us")
    assert run(verifier.verify(token, ["ifp-portal-eu", "ifp-portal-us"])).azp == "ifp-portal-us"


def test_a_system_token_has_no_groups(realm, verifier):
    claims = run(verifier.verify(realm.token(azp="sys-sample-dashboard", ifp_groups=..., auth_time=...,
                                             ifp_system="sample-dashboard", sub="service-account-id")))
    assert claims.system == "sample-dashboard"
    assert claims.auth_time is None
    assert kc.entitlements_from_claims(claims).as_dict() == {
        "roles": [], "regions": [], "mandates": [], "restricted_lists": [], "walls": []}


def test_entitlements_ignore_other_paths():
    claims = kc.KeycloakClaims(sub="s", azp="ifp-portal-eu", preferred_username=None, name=None, auth_time=None,
                               exp=T0, groups=["/roles/trader", "/teams/x", "/mandates/", "/mandates/A/B",
                                               "/restricted-lists/RL-EU-01", "/regions/EU", "/regions/EU", 7],
                               system=None, raw={})
    assert kc.entitlements_from_claims(claims).as_dict() == {
        "roles": ["trader"], "regions": ["EU"], "mandates": [], "restricted_lists": ["RL-EU-01"],
        "walls": ["RL-EU-01"]}


def test_a_token_with_200_groups_is_accepted(realm, verifier):
    groups = ["/roles/risk-analyst", "/regions/EU"] + [f"/mandates/KCK10-{n:03d}" for n in range(1, 201)]
    token = realm.token(ifp_groups=groups)
    assert 6000 < len(token) < kc.MAX_TOKEN_CHARS
    assert len(kc.entitlements_from_claims(run(verifier.verify(token))).walls) == 200


def test_the_jwks_is_kept_and_read_again_on_an_unknown_key(realm, verifier, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(kc, "_monotonic", lambda: clock[0])
    run(verifier.verify(realm.token()))
    run(verifier.verify(realm.token()))
    assert realm.fetches == 1
    # Keycloak gets a new key: a token with its id makes one more fetch.
    new = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    entry = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(new.public_key()))
    entry.update({"kid": "kc-key-2", "use": "sig", "alg": "RS256"})
    realm.extra_keys.append(entry)
    assert run(verifier.verify(realm.token(key=new, kid="kc-key-2"))).sub
    assert realm.fetches == 2
    # Made-up key ids do not make a fetch each: one forced read per 10 seconds at most.
    for _ in range(5):
        assert code_of(verifier.verify(realm.token(kid="made-up"))) == (401, "keycloak_token_invalid")
    assert realm.fetches == 2
    clock[0] += kc.FORCED_REREAD_SECONDS
    for _ in range(5):
        assert code_of(verifier.verify(realm.token(kid="made-up"))) == (401, "keycloak_token_invalid")
    assert realm.fetches == 3
    # 600 seconds after the last read the JWKS is read again.
    clock[0] += 601
    run(verifier.verify(realm.token()))
    assert realm.fetches == 4


def test_keycloak_down_with_and_without_a_cached_jwks(realm, verifier, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(kc, "_monotonic", lambda: clock[0])
    realm.up = False
    assert code_of(verifier.verify(realm.token())) == (503, "identity_unavailable")
    assert run(verifier.ready()) is False
    realm.up = True
    run(verifier.verify(realm.token()))
    realm.up = False
    clock[0] += 300
    assert run(verifier.verify(realm.token())).sub  # from the cache
    assert run(verifier.jwks(force=True)) == realm.jwks()  # a failed re-read keeps the cache
    clock[0] += 301
    assert code_of(verifier.verify(realm.token())) == (503, "identity_unavailable")


def test_the_jwks_is_fetched_from_keycloak_by_address(realm, frozen_now):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, json=realm.jwks())

    verifier = kc.KeycloakVerifier(ISSUER, "http://keycloak:8080/", AUDIENCE, ALLOWED,
                                   transport=httpx.MockTransport(handler))
    assert run(verifier.verify(realm.token())).sub
    assert seen == ["http://keycloak:8080/realms/ifp/protocol/openid-connect/certs"]


def test_a_wrong_answer_of_keycloak_is_unavailable(realm, frozen_now):
    verifier = kc.KeycloakVerifier(ISSUER, "http://keycloak:8080", AUDIENCE, ALLOWED,
                                   transport=httpx.MockTransport(lambda request: httpx.Response(500, text="no")))
    assert code_of(verifier.verify(realm.token())) == (503, "identity_unavailable")


def test_fresh_sign_in(frozen_now):
    def claims(auth_time):
        return kc.KeycloakClaims(sub="s", azp="ifp-portal-eu", preferred_username=None, name=None,
                                 auth_time=auth_time, exp=T0 + 60, groups=[], system=None, raw={})

    kc.require_fresh_sign_in(claims(T0 - 900))
    for stale in (T0 - 901, None, T0 + 60):
        with pytest.raises(IfpError) as refused:
            kc.require_fresh_sign_in(claims(stale))
        assert (refused.value.status, refused.value.code) == (403, "fresh_sign_in_required")


def test_session_service_jwks_asks_with_an_assertion(realm, frozen_now):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from ifp_common.assertion import AssertionSigner

    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, "X-IFP-Assertion" in request.headers))
        return httpx.Response(200, json=realm.jwks())

    signer = AssertionSigner("ask-service", "eu", Ed25519PrivateKey.generate())
    source = kc.session_service_jwks("http://session-service-eu:8000", signer, transport=httpx.MockTransport(handler))
    verifier = kc.KeycloakVerifier(ISSUER, source, AUDIENCE, ["ifp-portal-eu"])
    assert run(verifier.verify(realm.token())).sub
    assert seen == [("/v1/keycloak/jwks", True)]


def test_require_person_checks_the_assertion_first_then_the_token(realm, frozen_now, volume, be):
    import fastapi
    from fastapi.testclient import TestClient

    from ifp_common import settings
    from ifp_common.app import create_app
    from ifp_common.assertion import AssertionSigner, require_caller
    from ifp_common.settings import BaseSettings

    volume.add("session-service", "assertion")
    be(volume, "session-service")
    app = create_app(settings.load(BaseSettings))
    app.state.keycloak = kc.KeycloakVerifier(ISSUER, realm.source, AUDIENCE, ["ifp-portal-eu"])

    @app.get("/v1/who")
    async def who(caller=fastapi.Depends(require_caller("ask-service")),
                  person: kc.KeycloakClaims = fastapi.Depends(kc.require_person())) -> dict:
        return {"sub": person.sub, "caller": caller.identity}

    def assertion() -> str:
        return AssertionSigner("ask-service", "eu", volume.keys[("ask-service", "assertion")]).make(
            "session-service", "GET", "/v1/who")

    client = TestClient(app)
    answer = client.get("/v1/who", headers={"X-IFP-Assertion": assertion(), "Authorization": "Bearer " + realm.token()})
    assert answer.status_code == 200, answer.text
    assert answer.json() == {"sub": "7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10", "caller": "ask-service"}
    no_assertion = client.get("/v1/who", headers={"Authorization": "Bearer " + realm.token()})
    assert no_assertion.json()["error"]["code"] == "assertion_missing"
    no_token = client.get("/v1/who", headers={"X-IFP-Assertion": assertion()})
    assert (no_token.status_code, no_token.json()["error"]["code"]) == (401, "unauthenticated")
    wrong = client.get("/v1/who", headers={"X-IFP-Assertion": assertion(),
                                          "Authorization": "Bearer " + realm.token(aud="ifp-portal-eu")})
    assert (wrong.status_code, wrong.json()["error"]["code"]) == (401, "keycloak_wrong_audience")
