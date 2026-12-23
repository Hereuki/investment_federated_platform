"""The slice check of branch 21 (ASK-11, ASK-16 as far as the running platform shows it), run in
containers. The test client plays the portal: rob.risk's exchanged Keycloak token and the
portal's service assertion, against the REAL ask-service, which drives everything else.

    signin   (portal-eu, or the L3 runner) rob.risk signs in with the authorization code flow
             and PKCE, as the portal does; the token is exchanged for ifp-platform-eu.
    turn     (portal-eu, or the L3 runner: the portal's assertion key)
             1. POST /v1/turns: the slice question for context eu-m001, agent automatic,
                latest, model route local shown;
             2. GET /v1/turns/{id}/events followed to `done`: the events in the order of 5.4;
             3. the figures of the answer come from the verified envelope: MOMENTUM -0.12 from
                -0.19 to -0.31, then SIZE 0.08, then VALUE 0.05; 8 citations, all verified;
                no marker of M-EU-002 or RL-EU-01; a receipt with an audit reference;
             4. GET /v1/turns/{id}: the stored turn after a fresh check, the same text and receipt.
             Prints one line "ok" or "FAIL" per check, the answer and the receipt, and last a
             line "TURN <turn_id>".
    closed   (llm-gateway-eu, or the L3 runner: an identity session-service lets ask for a
             session's state) GET /v1/sessions/{sid}/state: closed with answer_filed, so every
             query-api and llm-gateway call with the turn's token answers 401 session_closed.

Exit code 0 only when every check is ok. Nothing is printed that a person typed but the user
name, the question of the slice and the answer; a token only as the output of its phase.
"""

from __future__ import annotations

import base64
import hashlib
import html
import http.client
import json
import os
import re
import secrets
import sys
import urllib.parse

QUESTION = "Which factor exposures moved most this week in mandate M-EU-001?"
CONTEXT = "eu-m001"
EXPECTED_FIRST = [("FAC-MOMENTUM", "-0.12", "-0.19", "-0.31"), ("FAC-SIZE", "0.08", "0.10", "0.18"),
                  ("FAC-VALUE", "0.05", "0.37", "0.42")]
MUST_NOT_CONTAIN = ["WALLMARK-MEU002-", "WALLMARK-RLEU01-"]
KEYCLOAK = ("keycloak", 8080)
REALM = "/realms/ifp"
REDIRECT = "http://localhost:8080/api/v1/auth/callback"
ASK_URL = os.environ.get("ASK_URL", "http://ask-service-eu:8000")
SESSION_URL = os.environ.get("SESSION_URL", "http://session-service-eu:8000")
ORDER = ["status:checking_access", "route", "status:access_confirmed", "status:reading_view",
         "status:calling_operation", "status:writing_answer", "status:filing_answer", "evidence", "text"]

failures = 0


def check(what: str, holds: bool, detail: str = "") -> bool:
    global failures
    if holds:
        print(f"ok    {what}")
    else:
        failures += 1
        print(f"FAIL  {what} {detail}".rstrip())
    sys.stdout.flush()
    return bool(holds)


def stop(message: str) -> None:
    print(f"FAIL  {message}")
    sys.exit(1)


# ------------------------------------------------------------------ signin (as the portal does it)


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _kc(method: str, path: str, form: dict | None = None, cookies: dict | None = None):
    connection = http.client.HTTPConnection(*KEYCLOAK, timeout=30)
    headers, body = {}, None
    if form is not None:
        body = urllib.parse.urlencode(form)
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    if cookies:
        headers["Cookie"] = "; ".join(f"{key}={value}" for key, value in cookies.items())
    connection.request(method, path, body=body, headers=headers)
    response = connection.getresponse()
    text = response.read().decode("utf-8", "replace")
    if cookies is not None:
        for name, value in response.getheaders():
            if name.lower() == "set-cookie":
                key, _, rest = value.partition("=")
                cookies[key.strip()] = rest.split(";", 1)[0]
    result = (response.status, {key.lower(): value for key, value in response.getheaders()}, text)
    connection.close()
    return result


def signin(username: str = "rob.risk") -> str:
    """Authorization code flow with PKCE through the login page, then the token exchange."""
    client_id = os.environ.get("OIDC_CLIENT_ID", "ifp-portal-eu")
    secret = os.environ.get("OIDC_CLIENT_SECRET") or stop("OIDC_CLIENT_SECRET is not set: run this phase in portal-eu")
    audience = os.environ.get("PLATFORM_AUDIENCE", "ifp-platform-eu")
    verifier = _b64url(secrets.token_bytes(48))
    query = {"client_id": client_id, "redirect_uri": REDIRECT, "response_type": "code", "scope": "openid",
             "state": secrets.token_hex(8), "code_challenge": _b64url(hashlib.sha256(verifier.encode()).digest()),
             "code_challenge_method": "S256"}
    cookies: dict = {}
    status, _, page = _kc("GET", f"{REALM}/protocol/openid-connect/auth?" + urllib.parse.urlencode(query),
                          cookies=cookies)
    if status != 200:
        stop(f"the login page answered {status}")
    found = (re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', page)
             or re.search(r'<form[^>]*action="([^"]+)"[^>]*id="kc-form-login"', page))
    if not found:
        stop("the login page has no login form")
    action = urllib.parse.urlsplit(html.unescape(found.group(1)))
    status, headers, _ = _kc("POST", action.path + "?" + action.query, cookies=cookies,
                             form={"username": username, "password": "demo-" + username, "credentialId": ""})
    if status != 302:
        stop(f"the sign-in of {username} answered {status}")
    code = urllib.parse.parse_qs(urllib.parse.urlsplit(headers["location"]).query).get("code", [None])[0]
    if not code:
        stop("the sign-in gave no code")
    status, _, body = _kc("POST", f"{REALM}/protocol/openid-connect/token", form={
        "grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT, "client_id": client_id,
        "client_secret": secret, "code_verifier": verifier})
    if status != 200:
        stop(f"the code was not exchanged for a token ({status})")
    signed_in = json.loads(body)["access_token"]
    status, _, body = _kc("POST", f"{REALM}/protocol/openid-connect/token", form={
        "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange", "client_id": client_id,
        "client_secret": secret, "subject_token": signed_in,
        "subject_token_type": "urn:ietf:params:oauth:token-type:access_token",
        "requested_token_type": "urn:ietf:params:oauth:token-type:access_token",
        "audience": audience, "scope": f"ifp-aud-{audience.removeprefix('ifp-')}"})
    if status != 200:
        stop(f"the token was not exchanged for {audience} ({status})")
    return json.loads(body)["access_token"]


# ------------------------------------------------------------------ the portal's calls to ask-service


def portal_signer():
    from ifp_common.assertion import AssertionSigner

    key_file = os.environ.get("PORTAL_KEY_FILE")
    if key_file:
        from cryptography.hazmat.primitives import serialization

        with open(key_file, "rb") as handle:
            return AssertionSigner("portal", "eu", serialization.load_pem_private_key(handle.read(), None))
    return AssertionSigner.from_env()


def ask(method: str, path: str, person: str, body=None, *, stream: bool = False, timeout: float = 60):
    import httpx

    headers = {"X-IFP-Assertion": portal_signer().make("ask-service", method, path),
               "X-IFP-Request-Id": secrets.token_hex(16), "Authorization": "Bearer " + person}
    client = httpx.Client(timeout=httpx.Timeout(timeout, read=720), trust_env=False)
    if stream:
        return client, client.stream(method, ASK_URL + path, json=body, headers=headers)
    with client:
        return client.request(method, ASK_URL + path, json=body, headers=headers)


def parse_sse(text: str) -> list[tuple[int | None, str, dict]]:
    out = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        lines = [line for line in block.split("\n") if line and not line.startswith(":")]
        fields = dict(line.split(": ", 1) for line in lines if ": " in line)
        if "event" in fields:
            out.append((int(fields["id"]) if "id" in fields else None, fields["event"], json.loads(fields["data"])))
    return out


def names(events) -> list[str]:
    return [f"{kind}:{data['code']}" if kind == "status" else kind for _, kind, data in events]


def turn_body(question: str = QUESTION, conversation=None) -> dict:
    return {"question": question, "context_id": CONTEXT, "conversation_id": conversation, "agent": "automatic",
            "time": {"mode": "latest"}, "shown_model_routes": ["local"], "build_if_missing": False,
            "cross_region": None}


def follow(person: str, turn_id: str) -> tuple[list, str]:
    client, stream = ask("GET", f"/v1/turns/{turn_id}/events", person, stream=True)
    with client, stream as response:
        if response.status_code != 200:
            return [], response.read().decode("utf-8", "replace")
        text = "".join(response.iter_text())
    return parse_sse(text), text


def turn(person: str) -> str | None:
    created = ask("POST", "/v1/turns", person, turn_body())
    if not check(f"POST /v1/turns answered 201 ({created.status_code})", created.status_code == 201,
                 created.text[:300]):
        return None
    made = created.json()
    turn_id = made["turn_id"]
    route = made["route"]
    check(f"the turn is routed to the Risk agent ({route['agent']}, {route['routed']}, {route['reason_code']}), "
          f"model route {route['model_route']['route']} / {route['model_route']['engine']}",
          route["agent"] == "risk" and route["routed"] == "automatic" and route["reason_code"] == "rule"
          and route["model_route"]["route"] == "local")
    events, raw = follow(person, turn_id)
    order = names(events)
    check("the events arrive in the order of 5.4: " + " ".join(order[:9]) + " ...",
          [n for n in order if n != "status:calling_operation"][:8] == [n for n in ORDER if n != "status:calling_operation"]
          and "status:calling_operation" in order)
    check("numbered 1, 2, 3, ... with no gap; done is last", [seq for seq, _, _ in events] ==
          list(range(1, len(events) + 1)) and order[-1:] == ["done"])
    by_kind = {}
    for _, kind, data in events:
        by_kind.setdefault(kind, data)
    done = events[-1][2] if events else {}
    if not check(f"done: status {done.get('status')}, evidence {done.get('evidence_state')}",
                 done.get("status") == "answered" and done.get("evidence_state") == "verified", json.dumps(done)[:300]):
        return turn_id
    calling = [data["detail"] for _, kind, data in events if kind == "status" and data["code"] == "calling_operation"]
    check(f"calling_operation names factor_exposure_changes with its summary ({len(calling)})",
          calling and calling[0]["operation"] == "factor_exposure_changes" and calling[0]["summary"])
    evidence = [data for _, kind, data in events if kind == "evidence"]
    check(f"one envelope, verified ({len(evidence)})", len(evidence) == 1 and evidence[0]["verified"] is True)
    facts = evidence[0]["envelope"]["facts"] if evidence else []
    got = [(f["values"].get("factor"), f["values"].get("weekly_change"), f["values"].get("previous_value"),
            f["values"].get("exposure_value")) for f in facts]
    check("the envelope's first facts: MOMENTUM -0.12 from -0.19 to -0.31, SIZE 0.08, VALUE 0.05",
          got[:3] == EXPECTED_FIRST, json.dumps(got[:3]))
    text = by_kind.get("text", {}).get("text") or ""
    positions = [text.find(f["statement"].rstrip(".")) for f in facts]
    check("the answer's figures come from the verified envelope: every statement, in its order",
          bool(facts) and all(p >= 0 for p in positions) and positions == sorted(positions))
    citations = [data for _, kind, data in events if kind == "citation"]
    check(f"{len(citations)} citations, all verified, one per fact",
          len(citations) == 8 and all(c["verified"] for c in citations)
          and [c["fact_id"] for c in citations] == [f["fact_id"] for f in facts])
    check("no marker of M-EU-002 or RL-EU-01 anywhere in the stream", not any(m in raw for m in MUST_NOT_CONTAIN))
    receipt = by_kind.get("receipt") or {}
    check(f"a receipt with an audit reference ({receipt.get('audit_ref')}) equal to done's receipt_ref",
          bool(re.fullmatch(r"evt_[0-9a-f]{32}", receipt.get("audit_ref") or ""))
          and receipt.get("audit_ref") == done.get("receipt_ref"))
    withheld = by_kind.get("withheld") or {}
    check(f"withheld: {withheld.get('items_outside_view')} items outside the view, notice "
          f"{withheld.get('standing_restriction_notice')}", isinstance(withheld.get("items_outside_view"), int))
    read = ask("GET", f"/v1/turns/{turn_id}", person)
    stored = read.json() if read.status_code == 200 else {}
    check(f"GET /v1/turns/{{id}} after a fresh check: {stored.get('content_state')}, the same text and receipt",
          stored.get("content_state") == "shown" and (stored.get("answer") or {}).get("text") == text
          and (stored.get("receipt") or {}).get("audit_ref") == receipt.get("audit_ref")
          and stored.get("question") == QUESTION, read.text[:300])
    print()
    print("answer (filed, then released by ask-service):")
    print("  " + text)
    print("receipt:")
    print("  audit_ref " + str(receipt.get("audit_ref")) + "; evidence " + str(receipt.get("evidence_state"))
          + "; dropped " + str(receipt.get("dropped_items")))
    print("  model " + json.dumps(receipt.get("model")))
    print("  operations " + json.dumps([f"{o['contract']}/{o['name']} {o['audit_ref']}"
                                        for o in receipt.get("operations") or []]))
    print("  builds " + json.dumps(receipt.get("builds")))
    print(f"TURN {turn_id}")
    return turn_id


# ------------------------------------------------------------------ the session afterwards


def session_state(sid: str) -> dict:
    import httpx

    from ifp_common.assertion import AssertionSigner

    path = f"/v1/sessions/{sid}/state"
    headers = {"X-IFP-Assertion": AssertionSigner.from_env().make("session-service", "GET", path)}
    response = httpx.get(SESSION_URL + path, headers=headers, timeout=30, trust_env=False)
    return {"status": response.status_code, **(response.json() if response.headers.get(
        "content-type", "").startswith("application/json") else {})}


def closed(sid: str) -> None:
    state = session_state(sid)
    check(f"the turn's session {sid} is closed at session-service: open {state.get('open')}, reason "
          f"{state.get('close_reason')}", state.get("status") == 200 and state.get("open") is False
          and state.get("close_reason") == "answer_filed", json.dumps(state)[:200])
    print("      query-api and llm-gateway ask this state on every call (check 7 of tokens.md 3.3): the turn's "
          "token now answers 401 session_closed")


def main(argv: list[str]) -> int:
    phase = argv[1] if len(argv) > 1 else ""
    if phase == "signin":
        print(signin(os.environ.get("SLICE_USER", "rob.risk")))
        return 0
    if phase == "turn":
        turn(os.environ.get("PERSON_TOKEN") or stop("PERSON_TOKEN is not set"))
        return 0 if failures == 0 else 1
    if phase == "closed":
        closed(os.environ.get("SID") or stop("SID is not set"))
        return 0 if failures == 0 else 1
    stop("phase: signin, turn or closed")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
