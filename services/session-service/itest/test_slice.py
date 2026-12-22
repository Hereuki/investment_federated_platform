"""Slice check of plan branch 17 against a real Keycloak, opa, PostgreSQL and a fake audit
service (compose.test.yaml). Demo users: demo-world.md, section 4."""

import base64
import hashlib
import html
import http.client
import json
import os
import re
import secrets
import time
import urllib.parse

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from ifp_common.assertion import AssertionSigner
from ifp_common.keys import KeySet, load_private_key
from ifp_common.session import verify_session_token

KC = ("keycloak", 8080)
REALM = "/realms/ifp"
PORTAL_SECRET = os.environ["IFP_KC_SECRET_PORTAL_EU"]
REDIRECT = "http://localhost:8080/api/v1/auth/callback"
SES = "http://session-service:8000"
AUDIT = "http://fake-audit:8000"


def signer(identity, folder):
    return AssertionSigner(identity, "eu", load_private_key("assertion", keys_dir=folder))


ASK = signer("ask-service", "/k/ask")
AGENT = signer("agent-risk-m001", "/k/agent")
QUERY = signer("query-api", "/k/query")
OVERSIGHT = signer("oversight-service", "/k/oversight")
BUILDER = signer("projection-builder", "/k/builder")


def call(method, path, who=ASK, *, json_body=None, bearer=None):
    headers = {"X-IFP-Assertion": who.make("session-service", method, path)}
    if bearer:
        headers["Authorization"] = "Bearer " + bearer
    return httpx.request(method, SES + path, json=json_body, headers=headers, timeout=20)


# ----------------------------------------------------------------- Keycloak, as the portal does it


def kc(method, path, form=None, cookies=None):
    conn = http.client.HTTPConnection(*KC, timeout=20)
    headers = {}
    body = None
    if form is not None:
        body = urllib.parse.urlencode(form)
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    if cookies:
        headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
    conn.request(method, path, body=body, headers=headers)
    response = conn.getresponse()
    text = response.read().decode("utf-8", "replace")
    if cookies is not None:
        for name, value in response.getheaders():
            if name.lower() == "set-cookie":
                key, _, rest = value.partition("=")
                cookies[key.strip()] = rest.split(";", 1)[0]
    out = (response.status, {k.lower(): v for k, v in response.getheaders()}, text)
    conn.close()
    return out


def b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def sign_in(username):
    """Authorization code flow with PKCE, then the token exchange for ifp-platform-eu.
    Returns (sign-in access token, exchanged token)."""
    verifier = b64url(secrets.token_bytes(48))
    query = {"client_id": "ifp-portal-eu", "redirect_uri": REDIRECT, "response_type": "code", "scope": "openid",
             "state": "s1", "code_challenge": b64url(hashlib.sha256(verifier.encode()).digest()),
             "code_challenge_method": "S256"}
    cookies = {}
    status, _, page = kc("GET", f"{REALM}/protocol/openid-connect/auth?" + urllib.parse.urlencode(query), cookies=cookies)
    assert status == 200, page[:300]
    action = html.unescape(re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', page).group(1))
    parts = urllib.parse.urlsplit(action)
    status, headers, page = kc("POST", parts.path + "?" + parts.query,
                               form={"username": username, "password": "demo-" + username, "credentialId": ""},
                               cookies=cookies)
    assert status == 302, page[:300]
    code = urllib.parse.parse_qs(urllib.parse.urlsplit(headers["location"]).query)["code"][0]
    status, _, body = kc("POST", f"{REALM}/protocol/openid-connect/token", form={
        "grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT, "client_id": "ifp-portal-eu",
        "client_secret": PORTAL_SECRET, "code_verifier": verifier})
    assert status == 200, body[:300]
    access = json.loads(body)["access_token"]
    status, _, body = kc("POST", f"{REALM}/protocol/openid-connect/token", form={
        "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange", "client_id": "ifp-portal-eu",
        "client_secret": PORTAL_SECRET, "subject_token": access,
        "subject_token_type": "urn:ietf:params:oauth:token-type:access_token",
        "requested_token_type": "urn:ietf:params:oauth:token-type:access_token",
        "audience": "ifp-platform-eu", "scope": "ifp-aud-platform-eu"})
    assert status == 200, body[:300]
    return access, json.loads(body)["access_token"]


@pytest.fixture(scope="session")
def tokens():
    deadline = time.time() + 300
    while True:
        try:
            if httpx.get(SES + "/healthz", timeout=5).status_code == 200:
                break
        except httpx.HTTPError:
            pass
        assert time.time() < deadline, "session-service did not start"
        time.sleep(2)
    return {user: sign_in(user) for user in ("rob.risk", "gina.global", "clara.client")}


def events(event_type):
    return [e for e in httpx.get(AUDIT + "/_events").json() if e["event_type"] == event_type]


def body(scope="eu-m001", agent="risk", **extra):
    return {"context_id": scope, "agent": agent, "time_pair": {"mode": "latest"},
            "conversation_id": "cnv_" + secrets.token_hex(16), "turn_id": "trn_" + secrets.token_hex(16),
            "run_id": "run_" + secrets.token_hex(16), "question_hash": b64url(secrets.token_bytes(32)), **extra}


# ----------------------------------------------------------------- the slice check


def test_contexts_of_rob_risk(tokens):
    r = call("GET", "/v1/contexts", bearer=tokens["rob.risk"][1])
    assert r.status_code == 200, r.text
    items = {i["context_id"]: i["agents"] for i in r.json()["items"]}
    assert items == {"eu-m001": ["risk"], "eu-m002": ["risk"], "eu-public": ["research"]}
    assert r.json()["person"]["preferred_username"] == "rob.risk"


def test_rob_risk_gets_a_session_token_for_m_eu_001(tokens):
    request = body()
    r = call("POST", "/v1/sessions", json_body=request, bearer=tokens["rob.risk"][1])
    assert r.status_code == 201, r.text
    answer = r.json()
    claims = verify_session_token(answer["session_token"], "query-api", KeySet.load("/k/ask"))
    assert claims.wall_scope == "eu-m001" and list(claims.walls) == ["M-EU-001"] and claims.all_walls is False
    assert claims.holder == "agent-risk-m001" and claims.purpose == "risk_oversight" and claims.region == "EU"
    assert claims.run == request["run_id"] and claims.qh == request["question_hash"]
    opened = [e for e in events("session.opened") if e["ids"]["session_id"] == claims.sid]
    assert len(opened) == 1 and opened[0]["fields"]["asked_by"] == "ask-service"
    assert answer["session"]["sub"].startswith("person:") and answer["audit_ref"].startswith("evt_")

    sid = claims.sid
    state = call("GET", f"/v1/sessions/{sid}/state", who=QUERY)
    assert state.status_code == 200 and state.json()["open"] is True
    assert call("POST", f"/v1/sessions/{sid}/close", who=OVERSIGHT, json_body={"reason": "answer_filed"}).status_code == 404
    closed = call("POST", f"/v1/sessions/{sid}/close", json_body={"reason": "answer_filed"})
    assert closed.status_code == 200 and closed.json()["open"] is False
    assert call("GET", f"/v1/sessions/{sid}/state", who=QUERY).json()["close_reason"] == "answer_filed"
    assert any(e["ids"].get("session_id") == sid for e in events("session.closed"))


@pytest.mark.parametrize("user,scope,agent", [
    ("gina.global", "eu-m002", "risk"),   # a risk analyst who holds M-EU-001 only (SES-02)
    ("gina.global", "us-m001", "risk"),   # a scope of the other cell
    ("clara.client", "eu-m001", "risk"),  # a client-role user may not use Risk
    ("rob.risk", "eu-all", "risk"),       # the all-walls scope
])
def test_not_entitled(tokens, user, scope, agent):
    r = call("POST", "/v1/sessions", json_body=body(scope, agent), bearer=tokens[user][1])
    assert r.status_code == 403 and r.json()["error"]["code"] == "not_entitled", r.text
    assert r.json()["error"]["audit_ref"] is not None


def test_wrong_caller_is_refused(tokens):
    r = call("POST", "/v1/sessions", who=AGENT, json_body=body(), bearer=tokens["rob.risk"][1])
    assert r.status_code == 403 and r.json()["error"]["code"] == "caller_not_allowed"


def test_missing_assertion_is_refused(tokens):
    r = httpx.post(SES + "/v1/sessions", json=body(), headers={"Authorization": "Bearer " + tokens["rob.risk"][1]})
    assert r.status_code == 401


def test_missing_keycloak_token():
    r = call("POST", "/v1/sessions", json_body=body())
    assert r.status_code == 401 and r.json()["error"]["code"] == "unauthenticated"


def test_forged_keycloak_token(tokens):
    real = tokens["rob.risk"][1]
    header_b64, payload_b64, _ = real.split(".")
    payload = json.loads(base64.urlsafe_b64decode(payload_b64 + "=="))
    payload["ifp_groups"] = payload["ifp_groups"] + ["/mandates/M-EU-002"]
    forged_payload = b64url(json.dumps(payload).encode())
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    signature = key.sign(f"{header_b64}.{forged_payload}".encode(), padding.PKCS1v15(), hashes.SHA256())
    forged = f"{header_b64}.{forged_payload}.{b64url(signature)}"
    r = call("POST", "/v1/sessions", json_body=body(), bearer=forged)
    assert r.status_code == 401 and r.json()["error"]["code"] == "keycloak_token_invalid"


def test_sign_in_token_not_exchanged(tokens):
    r = call("POST", "/v1/sessions", json_body=body(), bearer=tokens["rob.risk"][0])
    assert r.status_code == 401 and r.json()["error"]["code"] == "keycloak_wrong_audience"


def test_walls_in_the_body_are_refused(tokens):
    r = call("POST", "/v1/sessions", json_body=body(walls=["M-EU-002"]), bearer=tokens["rob.risk"][1])
    assert r.status_code == 422


def test_no_session_without_the_audit_event(tokens):
    httpx.post(AUDIT + "/_fail/on")
    try:
        r = call("POST", "/v1/sessions", json_body=body(), bearer=tokens["rob.risk"][1])
    finally:
        httpx.post(AUDIT + "/_fail/off")
    assert r.status_code == 503 and r.json()["error"]["code"] == "audit_unavailable"
    assert "session_token" not in r.text


def test_unknown_session_state_is_404():
    r = call("GET", "/v1/sessions/ses_" + "0" * 32 + "/state", who=QUERY)
    assert r.status_code == 404


# ----------------------------------------------------------------- 5.6 build-test sessions


def build_test_body(**extra):
    return {"projection": "risk", "wall_scope": "eu-m001", "time_pair": {"mode": "latest"}, **extra}


def test_the_builder_gets_a_build_test_session_and_closes_it_with_work_done(tokens):
    r = call("POST", "/v1/build-test-sessions", who=BUILDER, json_body=build_test_body())
    assert r.status_code == 201, r.text
    answer = r.json()
    claims = verify_session_token(answer["session_token"], "ontop-slot", KeySet.load("/k/ask"))
    assert claims.kind == "build_test" and claims.sub == "service:projection-builder"
    assert claims.sub_type == "service" and claims.roles == [] and claims.agent is None
    assert claims.projection == "risk" and claims.contract == "risk" and claims.holder is None
    assert claims.purpose == "build_verification" and claims.aud == ["ontop-slot"]
    assert claims.wall_scope == "eu-m001" and list(claims.walls) == ["M-EU-001"]
    assert claims.exp - claims.iat == 900
    opened = [e for e in events("session.opened") if e["ids"]["session_id"] == claims.sid]
    assert len(opened) == 1 and opened[0]["fields"]["kind"] == "build_test"
    assert opened[0]["ids"]["actor"] == "service:projection-builder"

    sid = claims.sid
    assert call("POST", f"/v1/sessions/{sid}/close", json_body={"reason": "work_done"}).status_code == 404
    closed = call("POST", f"/v1/sessions/{sid}/close", who=BUILDER, json_body={"reason": "work_done"})
    assert closed.status_code == 200 and closed.json()["open"] is False
    assert closed.json()["close_reason"] == "work_done"
    assert any(e["ids"].get("session_id") == sid for e in events("session.closed"))


def test_only_the_builder_may_ask_for_a_build_test_session():
    r = call("POST", "/v1/build-test-sessions", who=ASK, json_body=build_test_body())
    assert r.status_code == 403 and r.json()["error"]["code"] == "caller_not_allowed"


@pytest.mark.parametrize("change", [
    {"projection": "no-such-projection"}, {"wall_scope": "eu-all"}, {"wall_scope": "us-m001"},
    {"wall_scope": "eu-nowhere"}, {"walls": ["M-EU-002"]},
])
def test_a_build_test_session_for_an_unknown_projection_or_scope_is_422(change):
    r = call("POST", "/v1/build-test-sessions", who=BUILDER, json_body=build_test_body(**change))
    assert r.status_code == 422 and r.json()["error"]["code"] == "validation_failed", r.text
