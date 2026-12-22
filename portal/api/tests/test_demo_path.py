"""The demo path of the portal (docs/contracts/api/portal.md): sign-in plumbing, the web
session, CSRF, and the pass-through of contexts and turns. Keycloak and ask-service are
replaced by stand-ins in portal.platform_client; the real ones run in compose.test.yaml.
Case ids of portal.md, section 14, are named where they apply."""

import json
import time
import urllib.parse

import jwt
import pytest
from django.core.management import call_command

from portal import platform_client
from portal.accounts import websession as ws
from portal.accounts.models import WebSession

SUB = "7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10"
TURN = {
    "question": "Which factor exposures moved most this week in mandate M-EU-001?",
    "context_id": "eu-m001",
    "conversation_id": None,
    "agent": "risk",
    "time": {"mode": "latest"},
    "shown_model_routes": ["local"],
    "build_if_missing": False,
    "cross_region": None,
}


@pytest.fixture(autouse=True, scope="module")
def tables():
    call_command("migrate", verbosity=0)


@pytest.fixture(autouse=True)
def no_sessions(tables):
    WebSession.objects.all().delete()


def access_token(**extra) -> str:
    claims = {
        "sub": SUB,
        "preferred_username": "rob.risk",
        "name": "Rob Risk",
        "exp": int(time.time()) + 300,
        "auth_time": int(time.time()),
        "ifp_groups": ["/roles/risk-analyst", "/regions/EU", "/mandates/M-EU-001"],
    }
    claims.update(extra)
    return jwt.encode(claims, "not-a-real-key-not-a-real-key-32b", algorithm="HS256")


@pytest.fixture
def signed_in(client):
    cookie = ws.create_session({"access_token": access_token(), "refresh_token": "refresh-xyz"}, None)
    client.cookies["ifp_eu_session"] = cookie
    client.cookies["ifp_eu_csrf"] = "csrf-value"
    return cookie


class FakeResponse:
    def __init__(self, status: int, body: dict):
        self.status_code, self._body = status, body
        self.content = json.dumps(body).encode()

    def json(self):
        return self._body


@pytest.fixture
def upstream(monkeypatch):
    """Records calls to ask-service; answers what the test puts in `answers`."""
    calls, answers = [], []

    def ask(method, path, bearer, json=None):
        calls.append({"method": method, "path": path, "bearer": bearer, "json": json})
        return answers.pop(0)

    monkeypatch.setattr(platform_client, "ask", ask)
    monkeypatch.setattr(ws, "platform_token", lambda row: "exchanged-token")
    return calls, answers


def post_turn(client, body=None, **headers):
    return client.post("/api/v1/turns", data=json.dumps(body or TURN), content_type="application/json", headers=headers)


# ------------------------------------------------------------------ who is calling


def test_p2_me_not_signed_in_sets_the_csrf_cookie(client):
    response = client.get("/api/v1/me")
    body = response.json()
    assert response.status_code == 200 and body["signed_in"] is False and body["user"] is None
    assert body["csrf"] == {"cookie": "ifp_eu_csrf", "header": "X-CSRFToken"}
    assert response.cookies["ifp_eu_csrf"].value
    assert response.cookies["ifp_eu_csrf"]["httponly"] == ""


def test_p2_me_signed_in(client, signed_in):
    body = client.get("/api/v1/me").json()
    assert body["signed_in"] is True
    assert body["user"] == {"sub": SUB, "username": "rob.risk", "display_name": "Rob Risk", "job_roles": ["risk-analyst"]}
    assert body["cell"] == "eu" and body["areas"] == {"steward": False, "oversight": False}


@pytest.mark.parametrize("cookie", [None, "forged-cookie-value", "x" * 43])
def test_p20_no_or_unknown_cookie_is_401_and_upstream_is_not_called(client, upstream, cookie):
    calls, _ = upstream
    if cookie:
        client.cookies["ifp_eu_session"] = cookie
    for response in (client.get("/api/v1/contexts"), post_turn(client), client.get(f"/api/v1/turns/trn_{'a' * 32}")):
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "unauthenticated"
    assert calls == []


def test_p20_an_idle_session_ends(client, signed_in, upstream):
    WebSession.objects.update(last_seen_at=ws.now() - ws.dt.timedelta(seconds=1801))
    assert client.get("/api/v1/contexts").status_code == 401
    assert WebSession.objects.count() == 0


@pytest.mark.parametrize(
    "headers",
    [{}, {"X-CSRFToken": "wrong"}, {"X-CSRFToken": "csrf-value", "Origin": "http://evil.example"}],
)
def test_p21_a_change_without_the_csrf_header_is_403(client, signed_in, upstream, headers):
    calls, _ = upstream
    response = post_turn(client, **headers)
    assert response.status_code == 403 and response.json()["error"]["code"] == "csrf_failed"
    assert calls == []


def test_b8_tokens_are_stored_encrypted_and_the_cookie_value_is_not_stored(signed_in):
    row = WebSession.objects.get()
    assert row.session_key != signed_in and len(row.session_key) == 64
    assert b"eyJ" not in bytes(row.access_token_enc) and b"refresh-xyz" not in bytes(row.refresh_token_enc)


# ------------------------------------------------------------------ sign-in


def test_p1_login_sends_the_browser_to_keycloak_with_pkce(client):
    response = client.get("/api/v1/auth/login?next=/ask")
    assert response.status_code == 302
    url = urllib.parse.urlsplit(response["Location"])
    query = urllib.parse.parse_qs(url.query)
    assert f"{url.scheme}://{url.netloc}{url.path}" == "http://localhost:8082/realms/ifp/protocol/openid-connect/auth"
    assert query["client_id"] == ["ifp-portal-eu"] and query["code_challenge_method"] == ["S256"]
    assert query["redirect_uri"] == ["http://localhost:8080/api/v1/auth/callback"]
    login = response.cookies["ifp_eu_login"]
    assert login["path"] == "/api/v1/auth" and login["httponly"] is True
    assert ws.read_login_cookie(type("R", (), {"COOKIES": {"ifp_eu_login": login.value}})())["next"] == "/ask"


@pytest.mark.parametrize("given", ["//evil.example", "https://evil.example", "/\\evil", "evil"])
def test_p25_next_outside_the_site_becomes_root(given):
    assert ws.safe_next(given) == "/"


def test_p22_callback_with_a_wrong_state_or_no_login_cookie(client):
    response = client.get("/api/v1/auth/callback?code=c&state=s")
    assert response.status_code == 302 and response["Location"] == "/signin?error=sign_in_expired"
    client.get("/api/v1/auth/login")
    response = client.get("/api/v1/auth/callback?code=c&state=not-the-state")
    assert response["Location"] == "/signin?error=sign_in_expired"
    assert WebSession.objects.count() == 0


def test_p9_sign_out(client, signed_in, monkeypatch):
    seen = []
    monkeypatch.setattr(platform_client, "logout", lambda refresh: seen.append(refresh) or True)
    assert client.post("/api/v1/auth/logout").status_code == 403  # CSRF header required
    response = client.post("/api/v1/auth/logout", headers={"X-CSRFToken": "csrf-value"})
    assert response.status_code == 200 and response.json() == {"signed_out": True, "redirect_to": "/signin"}
    assert seen == ["refresh-xyz"] and WebSession.objects.count() == 0
    assert client.get("/api/v1/me").json()["signed_in"] is False


# ------------------------------------------------------------------ pass-through


def test_p4_a_turn_is_passed_through_and_gets_a_title(client, signed_in, upstream):
    calls, answers = upstream
    answers.append(
        FakeResponse(
            201,
            {
                "turn_id": "trn_" + "f" * 32,
                "conversation_id": "cnv_" + "a" * 32,
                "seq": 1,
                "status": "running",
                "context": {"context_id": "eu-m001", "label": "Mandate M-EU-001 (EU)", "region": "EU"},
                "route": {"agent": "risk", "display_name": "Risk agent"},
                "time": {"mode": "latest"},
            },
        )
    )
    response = post_turn(client, **{"X-CSRFToken": "csrf-value"})
    assert response.status_code == 201
    body = response.json()
    assert body["title"].startswith("Risk agent - Mandate M-EU-001 (EU) - ")
    assert body["events_url"] == f"/api/v1/turns/trn_{'f' * 32}/events"
    assert calls == [{"method": "POST", "path": "/v1/turns", "bearer": "exchanged-token", "json": TURN}]


def test_p29_an_upstream_refusal_is_passed_on_unchanged(client, signed_in, upstream):
    _, answers = upstream
    refusal = {"error": {"code": "not_entitled", "message": "You do not hold this working context.", "audit_ref": None}}
    answers.append(FakeResponse(403, refusal))
    response = post_turn(client, **{"X-CSRFToken": "csrf-value"})
    assert response.status_code == 403 and response.json() == refusal


@pytest.mark.parametrize(
    "change",
    [{"question": "   "}, {"question": "x" * 2001}, {"extra": 1}, {"agent": "boss"}, {"time": {"mode": "never"}}],
)
def test_p30_a_wrong_shape_is_422_and_upstream_is_not_called(client, signed_in, upstream, change):
    calls, _ = upstream
    response = post_turn(client, {**TURN, **change}, **{"X-CSRFToken": "csrf-value"})
    assert response.status_code == 422 and response.json()["error"]["code"] == "validation_failed"
    assert calls == []


def test_a_turn_is_read_through_and_wrapped(client, signed_in, upstream):
    calls, answers = upstream
    answers.append(FakeResponse(200, {"turn_id": "trn_" + "f" * 32, "status": "answered"}))
    body = client.get(f"/api/v1/turns/trn_{'f' * 32}").json()
    assert body == {"turn": {"turn_id": "trn_" + "f" * 32, "status": "answered"}, "pinned": False, "feedback": None}
    assert calls[0]["path"] == f"/v1/turns/trn_{'f' * 32}"


def test_contexts_are_passed_through(client, signed_in, upstream):
    _, answers = upstream
    answers.append(FakeResponse(200, {"items": [{"context_id": "eu-m001"}], "next_cursor": None}))
    body = client.get("/api/v1/contexts").json()
    assert body == {"items": [{"context_id": "eu-m001", "last_used": False}], "next_cursor": None}
