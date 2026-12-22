"""Check 7 of tokens.md, 3.3 ("is the session still open?") and approval tokens (5.3)."""

import asyncio

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ed25519

from conftest import NOW, T0, KeyVolume, at, session_claims
from ifp_common import _jws, clock
from ifp_common.assertion import AssertionSigner
from ifp_common.errors import IfpError
from ifp_common.http import ServiceClient
from ifp_common.session import (
    SessionClaims, require_open, sign_approval_token, sign_session_token, verify_approval_token,
    verify_session_token,
)

KID = "eu.session-service.session"
SID = "ses_0b6e1f4a9c2d4e7f8a1b3c5d7e9f0a2b"


@pytest.fixture
def issuer(session_volume, be):
    be(session_volume, "session-service")
    return session_volume


# ---------------------------------------------------------------- check 7: is the session still open?


def state_client(volume, handler) -> ServiceClient:
    signer = AssertionSigner("query-api", "eu", volume.keys[("query-api", "assertion")])
    return ServiceClient("session-service", "http://session-service-eu:8000", signer=signer,
                         transport=httpx.MockTransport(handler))


def checked(issuer, scopes) -> SessionClaims:
    token = sign_session_token(session_claims(), scopes=scopes)
    return verify_session_token(token, "query-api", issuer.keyset(), cell="eu")


def test_require_open_asks_session_service_every_time(issuer, scopes, frozen_now):
    claims = checked(issuer, scopes)
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, "x-ifp-assertion" in request.headers,
                     "authorization" in request.headers))
        return httpx.Response(200, json={"sid": claims.sid, "open": True, "expires_at": "2026-12-21T09:25:00Z",
                                         "closed_at": None, "close_reason": None})

    client = state_client(issuer, handler)
    asyncio.run(require_open(claims, client))
    asyncio.run(require_open(claims, client))
    # asked twice (never cached), with an assertion and without the session token
    assert seen == [("GET", f"/v1/sessions/{SID}/state", True, False)] * 2


@pytest.mark.parametrize("status,body,expected", [
    (200, {"sid": SID, "open": False, "expires_at": "x", "closed_at": "y", "close_reason": "answer_filed"},
     (401, "session_closed")),
    (404, {"error": {"code": "not_found", "message": "No.", "audit_ref": None}}, (401, "session_closed")),
    (500, {"error": {"code": "internal_error", "message": "x", "audit_ref": None}},
     (503, "session_state_unavailable")),
    (503, None, (503, "session_state_unavailable")),
    (401, {"error": {"code": "assertion_invalid", "message": "x", "audit_ref": None}},
     (503, "session_state_unavailable")),
    (200, "not json", (503, "session_state_unavailable")),
    (200, {"open": True}, (503, "session_state_unavailable")),                      # no sid
    (200, {"sid": "ses_" + "9" * 32, "open": True}, (503, "session_state_unavailable")),  # another session
    (200, {"sid": SID, "open": "true"}, (503, "session_state_unavailable")),
    (200, {"sid": SID, "open": 1}, (503, "session_state_unavailable")),
    (200, {"sid": SID}, (503, "session_state_unavailable")),
    (200, [True], (503, "session_state_unavailable")),
    (204, None, (503, "session_state_unavailable")),
    (302, None, (503, "session_state_unavailable")),
])
def test_require_open_refuses_unless_the_answer_is_a_clear_yes(issuer, scopes, frozen_now, status, body, expected):
    claims = checked(issuer, scopes)

    def handler(request: httpx.Request) -> httpx.Response:
        if isinstance(body, str):
            return httpx.Response(status, text=body)
        if body is None:
            return httpx.Response(status)
        return httpx.Response(status, json=body)

    with pytest.raises(IfpError) as error:
        asyncio.run(require_open(claims, state_client(issuer, handler)))
    assert (error.value.status, error.value.code) == expected


def test_require_open_fails_closed_when_session_service_cannot_be_reached(issuer, scopes, frozen_now):
    claims = checked(issuer, scopes)

    def unreachable(request):
        raise httpx.ConnectError("no route")

    def too_slow(request):
        raise httpx.ReadTimeout("timed out")

    for handler in (unreachable, too_slow):
        with pytest.raises(IfpError) as error:
            asyncio.run(require_open(claims, state_client(issuer, handler)))
        assert (error.value.status, error.value.code) == (503, "session_state_unavailable")


# ---------------------------------------------------------------- approval tokens (tokens.md, 5.3)


def approval_claims(**over) -> dict:
    claims = {
        "aud": "registry-api",
        "apr": "apr_4d3c2b1a0f9e8d7c6b5a4f3e2d1c0b9a",
        "kind": "restriction_add",
        "requested_by": "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d",
        "approved_by": "9f8e7d6c-5b4a-4f3e-9d2c-1b0a9f8e7d6c",
        "target": {"entities": [{"class": "ifp:Issuer", "id": "ISS-GL-0042"}]},
        "reason_code": "inside_information",
        "iat": T0, "exp": T0 + 120,
    }
    claims.update(over)
    return {name: value for name, value in claims.items() if value is not ...}


def full_approval_claims(cell="eu", **over) -> dict:
    claims = approval_claims()
    claims.update({"iss": "session-service", "cell": cell, "jti": claims["apr"]})
    claims.update(over)
    if "apr" in over and "jti" not in over:
        claims["jti"] = over["apr"]
    return {name: value for name, value in claims.items() if value is not ...}


def approval_refused(token, keyset, audience="registry-api", cell="eu") -> tuple[int, str]:
    with pytest.raises(IfpError) as error:
        verify_approval_token(token, audience, keyset, cell=cell)
    return error.value.status, error.value.code


def approval_by_hand(volume, claims, *, typ="ifp-approval+jwt", kid=KID, key=None) -> str:
    return _jws.encode(typ, kid, claims, key or volume.keys[("session-service", "session")])


def test_an_approval_token_is_made_and_checked(issuer, frozen_now):
    token = sign_approval_token(approval_claims())
    assert jwt.get_unverified_header(token) == {"alg": "EdDSA", "typ": "ifp-approval+jwt", "kid": KID}
    claims = verify_approval_token(token, "registry-api", issuer.keyset(), cell="eu")
    assert claims == full_approval_claims()
    assert claims["iss"] == "session-service" and claims["cell"] == "eu" and claims["jti"] == claims["apr"]

    erasure = sign_approval_token(approval_claims(kind="erasure", aud="audit-service",
                                                  target={"subject_id": "person:x"},
                                                  reason_code="data_subject_request"))
    assert verify_approval_token(erasure, "audit-service", issuer.keyset(), cell="eu")["kind"] == "erasure"


@pytest.mark.parametrize("over", [
    {"approved_by": "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"},          # the same person twice
    {"kind": "all_walls_session"},                                      # this kind has no token
    {"kind": "erasure"},                                                # erasure goes to audit-service
    {"aud": "audit-service"}, {"aud": ["registry-api"]}, {"apr": "apr_1"}, {"exp": T0 + 121},
    {"exp": T0}, {"reason_code": "because"}, {"target": "ISS-GL-0042"}, {"requested_by": ""},
    {"approved_by": None}, {"iat": ...}, {"more": 1},
])
def test_an_approval_token_that_breaks_a_rule_is_refused_by_maker_and_checker(issuer, frozen_now, over):
    with pytest.raises(ValueError):
        sign_approval_token(approval_claims(**over))
    full = full_approval_claims(**over)
    audience = full["aud"] if isinstance(full.get("aud"), str) else "registry-api"
    assert approval_refused(approval_by_hand(issuer, full), issuer.keyset(), audience=audience) == (
        403, "approval_invalid")


def test_the_issuer_fields_of_an_approval_cannot_be_set_by_the_caller(issuer, frozen_now):
    for over in ({"iss": "oversight-service"}, {"cell": "us"}, {"jti": "apr_" + "1" * 32}):
        with pytest.raises(ValueError):
            sign_approval_token(approval_claims(**over))


def test_an_approval_token_is_refused_when_late_elsewhere_or_forged(issuer, scopes, tmp_path):
    clock.freeze(NOW)
    keyset = issuer.keyset()
    token = sign_approval_token(approval_claims())
    assert approval_refused(None, keyset) == (403, "approval_invalid")
    assert approval_refused("", keyset) == (403, "approval_invalid")
    assert approval_refused("not.a.token", keyset) == (403, "approval_invalid")
    assert approval_refused(token, keyset, audience="audit-service") == (403, "approval_invalid")
    assert approval_refused(token, keyset, cell="us") == (403, "approval_invalid")
    # forged; a session token offered as an approval; the approval claims under another type
    forged = approval_by_hand(issuer, full_approval_claims(), key=ed25519.Ed25519PrivateKey.generate())
    assert approval_refused(forged, keyset) == (403, "approval_invalid")
    assert approval_refused(sign_session_token(session_claims(), scopes=scopes), keyset) == (403, "approval_invalid")
    assert approval_refused(approval_by_hand(issuer, full_approval_claims(), typ="ifp-session+jwt"), keyset) == (
        403, "approval_invalid")
    # signed with a service's assertion key
    ask = approval_by_hand(issuer, full_approval_claims(), key=issuer.keys[("ask-service", "assertion")],
                           kid="eu.ask-service.assertion")
    assert approval_refused(ask, keyset) == (403, "approval_invalid")
    # the other cell's approval
    us = KeyVolume(tmp_path / "us-keys", "us")
    us.add("session-service", "session")
    other = _jws.encode("ifp-approval+jwt", "us.session-service.session", full_approval_claims("us"),
                        us.keys[("session-service", "session")])
    assert approval_refused(other, keyset) == (403, "approval_invalid")
    assert approval_refused(approval_by_hand(issuer, full_approval_claims("us")), keyset) == (403, "approval_invalid")
    # 120 seconds, plus the leeway of 5
    clock.freeze(at(125))
    verify_approval_token(token, "registry-api", keyset, cell="eu")
    clock.freeze(at(126))
    assert approval_refused(token, keyset) == (403, "approval_invalid")
    clock.freeze(at(-6))
    assert approval_refused(token, keyset) == (403, "approval_invalid")
