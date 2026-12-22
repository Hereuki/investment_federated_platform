"""Slice check of the answer path (plan branches 19, 20 and 21, L3 in small), compose.test.yaml.

A client plays the portal: it signs in on the real Keycloak as rob.risk (the demo risk analyst,
EU cell), exchanges the token for the platform audience, and asks the slice question through
the real ask-service, session-service, llm-gateway (stub model) and Risk agent, against fakes
of the query API, the registry and the audit service.
"""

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

from ifp_common.assertion import AssertionSigner
from ifp_common.keys import load_private_key

KC = ("keycloak", 8080)
REALM = "/realms/ifp"
PORTAL_SECRET = os.environ["IFP_KC_SECRET_PORTAL_EU"]
REDIRECT = "http://localhost:8080/api/v1/auth/callback"
ASK = "http://ask-service:8000"
GATEWAY = "http://llm-gateway:8000"
AGENT = "http://agent-risk-m001:8000"
AUDIT = "http://fake-audit:8000"
QUESTION = "Which factor exposures moved most this week in mandate M-EU-001?"

PORTAL = AssertionSigner("portal", "eu", load_private_key("assertion", keys_dir="/k/portal"))
AGENT_KEY = AssertionSigner("agent-risk-m001", "eu", load_private_key("assertion", keys_dir="/k/agent"))


def ask(method, path, token, *, json_body=None, who=PORTAL, headers=None, timeout=30):
    sent = {"X-IFP-Assertion": who.make("ask-service", method, path.split("?")[0]),
            "Authorization": "Bearer " + token, **(headers or {})}
    return httpx.request(method, ASK + path, json=json_body, headers=sent, timeout=timeout)


# ----------------------------------------------------------------- Keycloak, as the portal does it


def kc(method, path, form=None, cookies=None):
    conn = http.client.HTTPConnection(*KC, timeout=20)
    headers, body = {}, None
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
    """Authorization code flow with PKCE, then the token exchange for ifp-platform-eu."""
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
    status, _, body = kc("POST", f"{REALM}/protocol/openid-connect/token", form={
        "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange", "client_id": "ifp-portal-eu",
        "client_secret": PORTAL_SECRET, "subject_token": json.loads(body)["access_token"],
        "subject_token_type": "urn:ietf:params:oauth:token-type:access_token",
        "requested_token_type": "urn:ietf:params:oauth:token-type:access_token",
        "audience": "ifp-platform-eu", "scope": "ifp-aud-platform-eu"})
    assert status == 200, body[:300]
    return json.loads(body)["access_token"]


def wait_for(url):
    deadline = time.time() + 300
    while True:
        try:
            if httpx.get(url, timeout=5).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        assert time.time() < deadline, url + " did not start"
        time.sleep(2)


@pytest.fixture(scope="session")
def tokens():
    for url in (ASK, GATEWAY, AGENT, "http://session-service:8000"):
        wait_for(url + "/healthz")
    return {user: sign_in(user) for user in ("rob.risk", "clara.client")}


def events_of(text):
    out = []
    for block in text.split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.split("\n") if ": " in line and not line.startswith(":"))
        if "event" in lines:
            out.append((lines["event"], json.loads(lines["data"])))
    return out


def body(context_id="eu-m001", agent="automatic", question=QUESTION):
    return {"question": question, "context_id": context_id, "conversation_id": None, "agent": agent,
            "time": {"mode": "latest"}, "shown_model_routes": ["local"], "build_if_missing": False,
            "cross_region": None}


# ----------------------------------------------------------------- the slice check


def test_contexts_show_the_risk_agent_with_the_stub_route(tokens):
    r = ask("GET", "/v1/contexts", tokens["rob.risk"])
    assert r.status_code == 200, r.text
    item = next(i for i in r.json()["items"] if i["context_id"] == "eu-m001")
    assert item["label"] == "Mandate M-EU-001 (EU)" and item["barrier"] == "mandate"
    risk = item["agents"][0]
    assert risk["agent"] == "risk" and risk["display_name"] == "Risk agent" and risk["view"]["state"] == "live"
    assert risk["model_route"] == {"route": "local", "engine": "stub", "rule": "walled-or-resident",
                                   "hosted_configured": False}


@pytest.fixture(scope="session")
def answered(tokens):
    r = ask("POST", "/v1/turns", tokens["rob.risk"], json_body=body())
    assert r.status_code == 201, r.text
    created = r.json()
    stream = ask("GET", f"/v1/turns/{created['turn_id']}/events", tokens["rob.risk"], timeout=120)
    assert stream.status_code == 200, stream.text
    return created, events_of(stream.text)


def test_the_turn_is_created_with_its_route_and_context(answered):
    created, _ = answered
    assert created["route"]["display_name"] == "Risk agent" and created["route"]["reason_code"] == "rule"
    assert created["context"]["label"] == "Mandate M-EU-001 (EU)"
    assert created["route"]["model_route"]["engine"] == "stub"


def test_the_events_come_in_the_order_of_the_contract(answered):
    _, events = answered
    kinds = [k if k != "status" else "status:" + d["code"] for k, d in events]
    assert kinds == ["status:checking_access", "route", "status:access_confirmed", "status:reading_view",
                     "status:calling_operation", "status:writing_answer", "status:filing_answer", "evidence",
                     "text"] + ["citation"] * 8 + ["withheld", "receipt", "done"], kinds
    assert [d["seq"] for _, d in events] == list(range(1, len(events) + 1))
    assert events[4][1]["detail"]["operation"] == "factor_exposure_changes"


def test_the_answer_names_the_factors_that_moved_most_from_the_envelope(answered):
    _, events = answered
    text = next(d["text"] for k, d in events if k == "text")
    first = text.split("[1]")[0]
    assert "Stand-in Momentum Factor changed by -0.12 over the week, from -0.19 to -0.31." in first
    assert "Stand-in Size Factor changed by 0.08" in text.split("[2]")[0].split("[1]")[1]
    citations = [d for k, d in events if k == "citation"]
    evidence = next(d for k, d in events if k == "evidence")
    assert all(c["verified"] for c in citations)
    assert [c["fact_id"] for c in citations] == [f["fact_id"] for f in evidence["envelope"]["facts"]]
    assert evidence["envelope"]["facts"][0]["values"]["weekly_change"] == "-0.12"


def test_the_answer_is_filed_with_a_receipt_of_the_stub_route(answered):
    _, events = answered
    receipt = next(d for k, d in events if k == "receipt")
    done = events[-1][1]
    assert receipt["model"] == {"route": "local", "engine": "stub", "name": "stub", "ran_in": "EU cell",
                                "plan_mode": "guided"}
    assert receipt["evidence_state"] == "verified" and receipt["dropped_items"] == 0
    assert receipt["operations"][0]["name"] == "factor_exposure_changes"
    assert done["status"] == "answered" and done["receipt_ref"] == receipt["audit_ref"]
    filed = httpx.get(AUDIT + "/_answers").json()
    assert receipt["audit_ref"] in [a["answer_ref"] for a in filed]
    entry = next(a for a in filed if a["answer_ref"] == receipt["audit_ref"])
    assert len(entry["answer"]["citations"]) == 8 and entry["fields"]["engine"] == "stub"


def test_the_trail_holds_the_turn_and_the_session_is_closed_after_filing(answered):
    created, _ = answered
    trail = [e for e in httpx.get(AUDIT + "/_events").json() if e["ids"].get("turn_id") == created["turn_id"]
             or e["event_type"] in ("run.closed", "model.call.closed", "session.closed")]
    types = [e["event_type"] for e in trail]
    for kind in ("session.opened", "question.received", "run.opened", "model.call.opened", "model.call.closed",
                 "run.closed", "answer.filed", "session.closed"):
        assert kind in types, types
    sid = next(e["ids"]["session_id"] for e in trail if e["event_type"] == "question.received")
    closed = [e for e in trail if e["event_type"] == "session.closed" and e["ids"].get("session_id") == sid]
    assert closed and closed[0]["reason_code"] == "answer_filed"
    question = next(e for e in trail if e["event_type"] == "question.received")
    assert question["with_session"] and question["payloads"][0]["kind"] == "question"
    for event in trail:  # no question or fact text in content-free fields
        assert "-0.12" not in json.dumps(event.get("fields", {})) and QUESTION not in json.dumps(event.get("fields", {}))


def test_the_owner_reads_the_turn(tokens, answered):
    created, _ = answered
    r = ask("GET", f"/v1/turns/{created['turn_id']}", tokens["rob.risk"])
    assert r.status_code == 200, r.text
    turn = r.json()
    assert turn["status"] == "answered" and turn["content_state"] == "shown"
    assert turn["receipt"]["model"]["engine"] == "stub" and turn["question"] == QUESTION


# ----------------------------------------------------------------- refusals that guard a barrier


def test_another_person_gets_not_found_for_the_turn_and_its_stream(tokens, answered):
    created, _ = answered
    for path in (f"/v1/turns/{created['turn_id']}", f"/v1/turns/{created['turn_id']}/events"):
        r = ask("GET", path, tokens["clara.client"])
        assert r.status_code == 404 and r.json()["error"]["code"] == "not_found", r.text


def test_a_wall_scope_the_person_does_not_hold_is_refused(tokens):
    r = ask("POST", "/v1/turns", tokens["clara.client"], json_body=body(context_id="eu-m002"))
    assert r.status_code == 403 and r.json()["error"]["code"] == "not_entitled", r.text


def test_an_agent_the_role_may_not_use_is_refused(tokens):
    r = ask("POST", "/v1/turns", tokens["rob.risk"], json_body=body(agent="client"))
    assert r.status_code == 403 and r.json()["error"]["code"] == "policy_denied", r.text


def test_an_agent_identity_may_not_call_ask_service(tokens):
    r = ask("GET", "/v1/contexts", tokens["rob.risk"], who=AGENT_KEY)
    assert r.status_code == 403 and r.json()["error"]["code"] == "caller_not_allowed", r.text


def test_an_agent_may_not_open_a_run_or_read_an_answer_at_the_gateway():
    for method, path in (("POST", "/v1/runs"), ("GET", "/v1/runs/run_" + "0" * 32 + "/answer")):
        r = httpx.request(method, GATEWAY + path, json={} if method == "POST" else None,
                          headers={"X-IFP-Assertion": AGENT_KEY.make("llm-gateway", method, path)})
        assert r.status_code == 403 and r.json()["error"]["code"] == "caller_not_allowed", r.text


def test_only_ask_service_may_start_an_agent_run():
    r = httpx.post(AGENT + "/v1/runs", json={}, headers={"X-IFP-Assertion": PORTAL.make("agent-risk-m001", "POST", "/v1/runs")})
    assert r.status_code == 403 and r.json()["error"]["code"] == "caller_not_allowed", r.text
