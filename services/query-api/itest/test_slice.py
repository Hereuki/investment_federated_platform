"""Slice check of plan branch 18 (L3 in small), compose.test.yaml.

Real: Keycloak with the demo realm, opa with the bundle, session-service, an Ontop slot on the
fixture build, the query API. Fakes: registry-api, audit-service. This client signs in as
rob.risk (the demo risk analyst, EU cell), opens sessions as ask-service would, and calls the
query API as the Risk agent of eu-m001.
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
from ifp_common.envelope import verify_envelope
from ifp_common.keys import KeySet, load_private_key

KC = ("keycloak", 8080)
REALM = "/realms/ifp"
PORTAL_SECRET = os.environ["IFP_KC_SECRET_PORTAL_EU"]
REDIRECT = "http://localhost:8080/api/v1/auth/callback"
SESSION = "http://session-service:8000"
QUERY = "http://query-api:8000"
AUDIT = "http://fake-audit:8000"
PATH = "/v1/risk/factor_exposure_changes"

ASK = AssertionSigner("ask-service", "eu", load_private_key("assertion", keys_dir="/k/ask"))
AGENT = AssertionSigner("agent-risk-m001", "eu", load_private_key("assertion", keys_dir="/k/agent"))
KEYSET = KeySet.load("/k/ask")


def b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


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


def sign_in(username):
    """Authorization code flow with PKCE as the portal, then the exchange for ifp-platform-eu."""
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


def wait_for(url, seconds=300):
    deadline = time.time() + seconds
    while True:
        try:
            if httpx.get(url, timeout=5).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        assert time.time() < deadline, url + " did not start"
        time.sleep(2)


def open_session(person_token, context_id):
    """As ask-service does it: POST /v1/sessions with the person's exchanged token."""
    path = "/v1/sessions"
    body = {"context_id": context_id, "agent": "risk", "time_pair": {"mode": "latest"}, "conversation_id": None,
            "turn_id": None, "run_id": "run_" + secrets.token_hex(16), "question_hash": None}
    r = httpx.post(SESSION + path, json=body, timeout=20,
                   headers={"X-IFP-Assertion": ASK.make("session-service", "POST", path),
                            "Authorization": "Bearer " + person_token})
    assert r.status_code == 201, r.text
    return r.json()


def call(token, body, who=AGENT):
    return httpx.post(QUERY + PATH, json=body, timeout=60,
                      headers={"X-IFP-Assertion": who.make("query-api", "POST", PATH), "Authorization": "Bearer " + token})


def code_of(r):
    return r.status_code, r.json()["error"]["code"]


@pytest.fixture(scope="session")
def person():
    for url in (SESSION, QUERY, AUDIT):
        wait_for(url + "/healthz")
    return sign_in("rob.risk")


@pytest.fixture(scope="session")
def m001(person):
    return open_session(person, "eu-m001")


@pytest.fixture(scope="session")
def answered(m001):
    """The slice call. The slot may still be starting Ontop: 503 build_unavailable until then."""
    deadline = time.time() + 300
    while True:
        r = call(m001["session_token"], {"portfolio": "PRT-EU-M001"})
        if r.status_code != 503 or time.time() > deadline:
            break
        time.sleep(3)
    assert r.status_code == 200, r.text
    return r.json()


# ----------------------------------------------------------------- the slice check


def test_the_agent_gets_a_signed_envelope_of_its_session(m001, answered):
    session = m001["session"]
    body = verify_envelope(answered, KEYSET, signer="query-api", session_id=session["sid"], run_id=session["run_id"])
    assert answered["sig"]["kid"] == "eu.query-api.envelope"
    assert body["kind"] == "graph" and body["cell"] == "eu" and body["region"] == "EU"
    assert body["build"]["build_id"] == "b_" + "1" * 32 and body["build"]["wall_scope"] == "eu-m001"
    assert body["build"]["projection"] == "risk" and body["build"]["synthetic"] is True
    assert body["operation"] == {"contract": "risk", "name": "factor_exposure_changes", "template_version": "1.0.0",
                                 "surface": "rest"}
    assert body["time_pair"] == {"mode": "latest", "as_of": "2026-12-18", "known_at": "2026-12-18T06:00:00Z"}
    assert body["withheld"] == {"items_outside_view": 117, "standing_restriction_notice": False}
    assert body["truncated"] is False and body["origin"] is None


def test_the_facts_give_momentum_first_and_term_last(answered):
    facts = answered["body"]["facts"]
    got = [(f["values"]["factor"], f["values"]["exposure_value"], f["values"]["previous_value"],
            f["values"]["weekly_change"]) for f in facts]
    assert got == [("FAC-MOMENTUM", "-0.31", "-0.19", "-0.12"), ("FAC-SIZE", "0.18", "0.10", "0.08"),
                   ("FAC-VALUE", "0.42", "0.37", "0.05"), ("FAC-GROWTH", "0.09", "0.13", "-0.04"),
                   ("FAC-QUALITY", "0.07", "0.04", "0.03"), ("FAC-LOWVOL", "-0.05", "-0.03", "-0.02"),
                   ("FAC-CARRY", "0.03", "0.02", "0.01"), ("FAC-TERM", "-0.02", "-0.02", "0.00")]
    first = facts[0]
    assert first["statement"] == ("The exposure of Mandate M-EU-001 portfolio to the factor Stand-in Momentum "
                                  "Factor changed by -0.12 over the week, from -0.19 to -0.31.")
    assert first["subject"]["id"] == "FEX-PRT-EU-M001-FAC-MOMENTUM"
    assert first["provenance"] == {"data_product": "derived.factor_exposures", "owner": "risk-data",
                                   "valid_from": "2026-12-18", "valid_to": None, "known_at": "2026-12-18T06:00:00Z",
                                   "quality_score": "1.000", "freshness_ok": True, "synthetic": True}


def test_query_opened_and_closed_are_written_with_the_envelope_id(answered):
    events = httpx.get(AUDIT + "/_events", timeout=10).json()
    body = answered["body"]
    opened = next(e for e in events if e["event_id"] == body["audit_ref"])
    assert opened["event_type"] == "query.opened" and opened["with_session"]
    assert opened["ids"]["operation"] == "risk/factor_exposure_changes"
    closed = [e for e in events if e["event_type"] == "query.closed" and e["pair_of"] == body["audit_ref"]]
    assert len(closed) == 1 and closed[0]["outcome"] == "ok"
    assert closed[0]["fields"]["envelope_id"] == body["envelope_id"] and closed[0]["fields"]["fact_count"] == 8
    assert closed[0]["ids"]["build_id"] == body["build"]["build_id"]


# ----------------------------------------------------------------- refusals on the path


def test_a_portfolio_of_another_wall_gives_no_fact(m001, answered):
    # api/query-api.md, test 12: the build of eu-m001 holds no row of M-EU-002.
    r = call(m001["session_token"], {"portfolio": "PRT-EU-M002"})
    assert r.status_code == 200, r.text
    assert r.json()["body"]["facts"] == [] and "M002" not in json.dumps(r.json()["body"]["facts"])


def test_a_session_of_another_wall_scope_is_refused(person, answered):
    m002 = open_session(person, "eu-m002")
    assert m002["session"]["holder"] == "agent-risk-m002"
    assert code_of(call(m002["session_token"], {"portfolio": "PRT-EU-M002"})) == (403, "session_holder_mismatch")


def test_a_caller_that_is_not_an_agent_is_refused(m001, answered):
    assert code_of(call(m001["session_token"], {"portfolio": "PRT-EU-M001"}, who=ASK)) == (403, "caller_not_allowed")


def test_a_parameter_the_token_owns_is_refused(m001, answered):
    r = call(m001["session_token"], {"portfolio": "PRT-EU-M001", "wall_scope": "eu-m002"})
    assert code_of(r) == (422, "validation_failed") and r.json()["error"]["audit_ref"]


def test_a_closed_session_is_refused(person, answered):
    s = open_session(person, "eu-m001")
    assert call(s["session_token"], {"portfolio": "PRT-EU-M001"}).status_code == 200
    path = f"/v1/sessions/{s['session']['sid']}/close"
    r = httpx.post(SESSION + path, json={"reason": "answer_filed"}, timeout=20,
                   headers={"X-IFP-Assertion": ASK.make("session-service", "POST", path)})
    assert r.status_code == 200 and r.json()["open"] is False, r.text
    assert code_of(call(s["session_token"], {"portfolio": "PRT-EU-M001"})) == (401, "session_closed")
