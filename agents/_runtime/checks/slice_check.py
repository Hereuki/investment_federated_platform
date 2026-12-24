"""The slice check of branch 20 (ART-12; ARK-03 as far as this branch goes), run in containers.

A test client plays `ask-service` for one turn of the slice question, with the REAL session
token of rob.risk in eu-m001, and drives the REAL agent container through the REAL gateway:

    signin   (portal-eu, or the L3 runner) rob.risk signs in with the authorization code flow
             and PKCE, as the portal does; the token is exchanged for ifp-platform-eu.
    turn     (ask-service-eu, or the L3 runner: ask-service's assertion and question-hash key)
             1. GET /v1/contexts and POST /v1/sessions at session-service: a session for the
                Risk agent in eu-m001 with a run, a conversation, a turn and the keyed hash of
                the slice question (holder agent-risk-m001);
             2. POST /v1/builds/resolve at registry-api: the live Risk build's stamps;
             3. POST /v1/runs at llm-gateway: the run opened (question, no history, the build's
                stamps, the local route accepted) - the gateway answers with the plan mode;
             4. POST /v1/runs at agent-risk-m001-eu with the session token: the agent's event
                stream is read to its end;
             5. GET /v1/runs/{run_id}/answer at llm-gateway: the answer of record; its envelopes
                are verified (signature, signer, cell, session, run) and its figures compared
                with the expected answer of risk-slice;
             6. POST /v1/sessions/{sid}/close (answer_filed), as ask-service does after filing;
                the agent's token is then refused by the gateway.
             It prints one line "ok" or "FAIL" per check and, last, the answer of record.

Usage (agents/_runtime/checks/slice_check.sh runs it):

    docker compose exec -T portal-eu      python - signin < slice_check.py   -> the person's token
    docker compose exec -T ask-service-eu python - turn   < slice_check.py   (PERSON_TOKEN=...)

Exit code 0 only when every check is ok. Nothing is printed that a person typed but the user
name and the answer of record; a token only as the output of its phase.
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
CONTEXT, AGENT, HOLDER = "eu-m001", "risk", "agent-risk-m001"
# The expected answer of risk-slice (generated/questions/risk.tests.json, cell EU), in its order.
EXPECTED = [
    ("FAC-MOMENTUM", "-0.12", "-0.19", "-0.31"), ("FAC-SIZE", "0.08", "0.10", "0.18"),
    ("FAC-VALUE", "0.05", "0.37", "0.42"), ("FAC-GROWTH", "-0.04", "0.13", "0.09"),
    ("FAC-QUALITY", "0.03", "0.04", "0.07"), ("FAC-LOWVOL", "-0.02", "-0.03", "-0.05"),
    ("FAC-CARRY", "0.01", "0.02", "0.03"), ("FAC-TERM", "0.00", "-0.02", "-0.02"),
]
MUST_NOT_CONTAIN = ["WALLMARK-MEU002-", "WALLMARK-RLEU01-"]
KEYCLOAK = ("keycloak", 8080)
REALM = "/realms/ifp"
REDIRECT = "http://localhost:8080/api/v1/auth/callback"
SESSION_URL = os.environ.get("SESSION_URL", "http://session-service-eu:8000")
REGISTRY_URL = os.environ.get("REGISTRY_URL", "http://registry-api-eu:8000")
GATEWAY_URL = os.environ.get("LLM_GATEWAY_URL", "http://llm-gateway-eu:8000")
AGENT_URL = os.environ.get("AGENT_URL", "http://agent-risk-m001-eu:8000")
STAGES = ("started", "planning", "calling_model", "calling_operation", "handing_back", "writing_answer")
# The gateway's local route (slice_check.sh passes LOCAL_ROUTE): the stub's answer is every
# statement in order; the real model's is checked by citations and figures (branch 28).
ROUTE = os.environ.get("LOCAL_ROUTE", "stub")
_FIGURE = re.compile(r"(?<![\w.-])[+-]?\d+(?:[.,]\d+)?%?(?![\w-])")
_MARKER = re.compile(r"\[\d+\]")

failures = 0


def _norm(number: str) -> str:
    number = number.replace(",", ".").rstrip("%").lstrip("+")
    negative = number.startswith("-")
    digits = number.lstrip("-")
    if "." in digits:
        digits = digits.rstrip("0").rstrip(".") or "0"
    digits = digits.lstrip("0") or "0"
    if digits.startswith("."):
        digits = "0" + digits
    return ("-" if negative and digits != "0" else "") + digits


def figures(text: str) -> set[str]:
    """The figures of a text (0.10 = 0.1, +0.08 = 0.08), citation markers left out."""
    return {_norm(m) for m in _FIGURE.findall(_MARKER.sub(" ", (text or "").replace("\u2212", "-")))}


def allowed_figures(facts: list[dict]) -> set[str]:
    """What the real model may write: the figures of the facts' statements (and their size),
    of the question, and counts up to the number of facts."""
    allowed = set().union(*(figures(f["statement"]) for f in facts)) if facts else set()
    allowed |= figures(QUESTION)
    allowed |= {value.lstrip("-") for value in allowed}
    return allowed | {str(n) for n in range(1, len(facts) + 1)}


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


# ------------------------------------------------------------------ signin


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


def signin(username: str) -> str:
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


# ------------------------------------------------------------------ the turn, as ask-service


def _call(method: str, url: str, path: str, audience: str, body=None, bearer: str | None = None, stream=False):
    import httpx

    from ifp_common.assertion import AssertionSigner

    headers = {"X-IFP-Assertion": AssertionSigner.from_env().make(audience, method, path),
               "X-IFP-Request-Id": secrets.token_hex(16)}
    if bearer:
        headers["Authorization"] = "Bearer " + bearer
    client = httpx.Client(timeout=httpx.Timeout(60, read=600), trust_env=False)
    if stream:
        return client, client.stream(method, url + path, json=body, headers=headers)
    with client:
        return client.request(method, url + path, json=body, headers=headers)


def open_session(person_token: str) -> tuple[str, str, str]:
    from ifp_common import hashes, keys

    contexts = _call("GET", SESSION_URL, "/v1/contexts", "session-service", bearer=person_token)
    if contexts.status_code != 200:
        stop(f"GET /v1/contexts answered {contexts.status_code}")
    ids = [item["context_id"] for item in contexts.json()["items"]]
    if CONTEXT not in ids:
        stop(f"{CONTEXT} is not among the person's contexts {ids}")
    run_id = "run_" + secrets.token_hex(16)
    body = {"context_id": CONTEXT, "agent": AGENT, "time_pair": {"mode": "latest"},
            "conversation_id": "cnv_" + secrets.token_hex(16), "turn_id": "trn_" + secrets.token_hex(16),
            "run_id": run_id, "question_hash": hashes.question_hash(keys.load_secret("question-hash"), QUESTION)}
    response = _call("POST", SESSION_URL, "/v1/sessions", "session-service", body, person_token)
    if response.status_code != 201:
        stop(f"POST /v1/sessions answered {response.status_code} {response.text[:200]}")
    answer = response.json()
    return answer["session"]["sid"], answer["session_token"], run_id


def parse_sse(text: str) -> list[tuple[str, dict]]:
    out = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        lines = [line for line in block.split("\n") if line and not line.startswith(":")]
        if not lines:
            continue
        fields = dict(line.split(": ", 1) for line in lines if ": " in line)
        out.append((fields.get("event", ""), json.loads(fields.get("data", "{}"))))
    return out


def turn(person_token: str) -> None:
    from ifp_common import _jws
    from ifp_common.envelope import verify_envelope
    from ifp_common.keys import KeySet

    sid, token, run_id = open_session(person_token)
    claims = _jws.peek_claims(token)
    check(f"session opened for the Risk agent in {CONTEXT}: holder {claims.get('holder')}, run and question hash "
          f"in the token", claims.get("holder") == HOLDER and claims.get("run") == run_id and bool(claims.get("qh")))

    resolved = _call("POST", REGISTRY_URL, "/v1/builds/resolve", "registry-api",
                     {"projection": AGENT, "wall_scope": CONTEXT, "time_pair": {"mode": "latest"}})
    if not check(f"the live Risk build of {CONTEXT} resolved at registry-api ({resolved.status_code})",
                 resolved.status_code == 200, resolved.text[:200]):
        return
    build = resolved.json()["build"]
    stamps = {"build_id": build["build_id"], "synthetic": build["synthetic"], "resident": build["resident"]}

    opened = _call("POST", GATEWAY_URL, "/v1/runs", "llm-gateway",
                   {"question": QUESTION, "history": [], "build": stamps, "accept_model_routes": ["local"]}, token)
    if not check(f"the run is opened at llm-gateway ({opened.status_code})", opened.status_code == 201,
                 opened.text[:300]):
        return
    route = opened.json()
    check(f"the gateway chose the local route, backend {route.get('backend')}, plan mode {route.get('plan_mode')}",
          route.get("route") == "local" and route.get("plan_mode") in ("guided", "model"))

    client, stream = _call("POST", AGENT_URL, "/v1/runs", HOLDER,
                           {"run_id": run_id, "question": QUESTION, "plan_mode": route["plan_mode"],
                            "time_pair": {"mode": "latest"}, "cross_region": False}, token, stream=True)
    with client, stream as response:
        status = response.status_code
        text = "".join(response.iter_text())
    if not check(f"the agent container started the run: 200 text/event-stream ({status})", status == 200, text[:300]):
        return
    events = parse_sse(text)
    names = [name for name, _ in events]
    check(f"the stream has only the four events and ends with done ({' '.join(names)})",
          set(names) <= {"status", "tool", "error", "done"} and names[-1:] == ["done"])
    done = events[-1][1] if events else {}
    tools = [data for name, data in events if name == "tool"]
    check(f"done: outcome {done.get('outcome')}, {done.get('steps')} step, {done.get('operations')} operation",
          done.get("outcome") == "final" and done.get("steps") == 1 and done.get("operations") == 1)
    check("the one operation was risk/factor_exposure_changes over REST, ok, with 8 facts",
          len(tools) == 1 and tools[0]["operation"] == "factor_exposure_changes" and tools[0]["surface"] == "rest"
          and tools[0]["outcome"] == "ok" and tools[0]["fact_count"] == 8, json.dumps(tools)[:300])
    check("every stage is a known word", all(data["stage"] in STAGES for name, data in events if name == "status"))

    answer = _call("GET", GATEWAY_URL, f"/v1/runs/{run_id}/answer", "llm-gateway", None, token)
    if not check(f"the gateway has the answer of record ({answer.status_code})", answer.status_code == 200,
                 answer.text[:300]):
        return
    record = answer.json()
    check(f"the run is final at the gateway ({record.get('status')}), model {record.get('model')}",
          record.get("status") == "final")
    envelopes = record.get("envelopes") or []
    check(f"one envelope in the answer of record ({len(envelopes)})", len(envelopes) == 1)
    try:
        body = verify_envelope(envelopes[0], KeySet.load(), signer="query-api", session_id=sid, run_id=run_id)
        check("the envelope verifies: query-api's signature, this cell, this session, this run", True)
    except Exception as exc:  # noqa: BLE001
        check("the envelope verifies", False, type(exc).__name__)
        return
    check("the envelope is the agent's call: operation, envelope id",
          body["operation"]["name"] == "factor_exposure_changes" and body["envelope_id"] == tools[0]["envelope_id"])
    facts = body["facts"]
    got = [(f["values"].get("factor"), f["values"].get("weekly_change"), f["values"].get("previous_value"),
            f["values"].get("exposure_value")) for f in facts]
    check("the envelope's facts are the expected answer of risk-slice, in its order", got == EXPECTED, json.dumps(got))
    text_of_record = (record.get("answer") or {}).get("text") or ""
    citations = (record.get("answer") or {}).get("citations") or []
    if ROUTE == "llama":
        model = record.get("model") or {}
        check(f"LLM-32 the answer is the real local model's: backend {model.get('backend')}, model {model.get('model')}",
              model.get("backend") == "llama" and model.get("model") == "Qwen3-4B-Q4_K_M" and model.get("location") == "in_cell")
        fact_ids = {f["fact_id"] for f in facts}
        check(f"LLM-32 {len(citations)} citations, each naming a fact of the envelope",
              bool(citations) and all(c.get("fact_id") in fact_ids for c in citations))
        invented = sorted(figures(text_of_record) - allowed_figures(facts))
        check(f"ARK-12 every figure of the answer is in the envelope's facts (not found: {invented})",
              bool(text_of_record) and not invented)
        check(f"unresolved citations removed by the gateway: {(record.get('answer') or {}).get('unresolved_citations')}",
              isinstance((record.get("answer") or {}).get("unresolved_citations"), int))
    else:
        check(f"{len(citations)} citations, one per fact, in the facts' order",
              [c.get("fact_id") for c in citations] == [f["fact_id"] for f in facts])
        positions = [text_of_record.find(f["statement"]) for f in facts]
        check("the answer's figures come from the envelope: every statement, in order (MOMENTUM -0.12 from -0.19 "
              "to -0.31, then SIZE 0.08, then VALUE 0.05)", all(p >= 0 for p in positions)
              and positions == sorted(positions) and "-0.12" in facts[0]["statement"]
              and "-0.19" in facts[0]["statement"] and "-0.31" in facts[0]["statement"])
    check("the stream carried no answer text, no statement, no fact value, no parameter value",
          not any(f["statement"] in text for f in facts) and "PRT-EU-M001" not in text and "-0.31" not in text
          and QUESTION not in text and text_of_record not in text)
    check("no marker of M-EU-002 or RL-EU-01 in the answer", not any(m in json.dumps(record) for m in MUST_NOT_CONTAIN))

    closed = _call("POST", SESSION_URL, f"/v1/sessions/{sid}/close", "session-service", {"reason": "answer_filed"})
    check(f"the session is closed as ask-service closes it after filing ({closed.status_code})", closed.status_code == 200)
    late = _call("GET", GATEWAY_URL, f"/v1/runs/{run_id}/answer", "llm-gateway", None, token)
    code = (late.json().get("error") or {}).get("code") if late.headers.get("content-type", "").startswith(
        "application/json") else None
    check(f"after the close the token is refused at the gateway (401 session_closed: {late.status_code} {code})",
          late.status_code == 401 and code == "session_closed")
    print()
    print("answer of record (llm-gateway, run " + run_id + "):")
    print("  " + text_of_record)


def main(argv: list[str]) -> int:
    phase = argv[1] if len(argv) > 1 else ""
    if phase == "signin":
        print(signin(os.environ.get("SLICE_USER", "rob.risk")))
        return 0
    if phase == "turn":
        turn(os.environ.get("PERSON_TOKEN") or stop("PERSON_TOKEN is not set"))
        return 0 if failures == 0 else 1
    stop("phase: signin or turn")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
