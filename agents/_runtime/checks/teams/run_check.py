"""L3 of branch 25: one run of each new team through its REAL agent container, a test client
playing ask-service (as agents/_runtime/checks/slice_check.py does for the Risk agent). Run by
agents/_runtime/checks/teams/l3.sh in the test client `ask` of agents/_runtime/compose.test.yaml:

    signin  (CHECK_USER) the person signs in with the code flow and PKCE; token exchanged
    turn    (AGENT, PERSON_TOKEN) for the agent's L3 question below:
            1. GET /v1/contexts and POST /v1/sessions at session-service (holder
               agent-<agent>-<scope>, the keyed hash of the question);
            2. POST /v1/builds/resolve at registry-api: the agent's live build of the scope;
            3. POST /v1/runs at llm-gateway: the run opened, the local route, the plan mode;
            4. POST /v1/runs at agent-<agent>-<scope>-eu: the event stream to `done`, read three
               times in a row on the same container (one session and run each);
            5. GET /v1/runs/{run_id}/answer: the answer of record; every envelope verified
               (query-api's signature, this cell, this session, this run) and its facts
               compared with the test form's; one citation per fact;
            6. the session closed (answer_filed), the token then refused by the gateway.
            Before branch 26 the MCP surface of the query API answered 501: a run of the
            Research or Ops agent whose operation is refused with exactly not_implemented
            over MCP is still printed as "xfail" (the run itself must be final). Since
            branch 26 such a run answers and is checked like a REST run.

Exit code 0 only when no line says FAIL.
"""

import base64
import decimal
import hashlib
import html
import http.client
import json
import os
import re
import secrets
import sys
import urllib.parse

KEYCLOAK = ("keycloak", 8080)
REALM = "/realms/ifp"
REDIRECT = "http://localhost:8080/api/v1/auth/callback"
SESSION_URL = os.environ.get("SESSION_URL", "http://session-service-eu:8000")
REGISTRY_URL = os.environ.get("REGISTRY_URL", "http://registry-api-eu:8000")
GATEWAY_URL = os.environ.get("LLM_GATEWAY_URL", "http://llm-gateway-eu:8000")
NOTHING_FOUND = "Nothing was found in this view."

# agent -> (person, context, surface, question, operation, expected facts (values), fact count).
# The values are those of generated/questions/<agent>.tests.json, cell EU.
CASES = {
    "research": ("ravi.research", "eu-public", "mcp", "Who are the peers of Northwind Energy SE?", "issuer_peers",
                 [{"peer": "ISS-GL-0002", "peer_name": "Brightwater Utilities plc"},
                  {"peer": "ISS-GL-0005", "peer_name": "Meridian Power SA"}], 2),
    "client": ("clara.client", "eu-m001", "rest", "Which investment restrictions apply to mandate M-EU-001?",
               "mandate_restrictions", [{"restriction": "RST-EU-M001-01", "excluded_sector": "SEC-C2b"},
                                        {"restriction": "RST-EU-M001-02"}], 2),
    "trading": ("tom.trader", "eu-m001", "rest", "What is the M-EU-001 position in Northwind Energy SE?",
                "portfolio_position", [{"portfolio": "PRT-EU-M001", "instrument": "INS-GL-0001", "quantity": "457",
                                        "weight_pct": "3.1"}], 1),
    "ops": ("olga.ops", "eu-public", "mcp", "Which funds are domiciled in Luxembourg?", "funds_by_domicile",
            [{"fund": "FND-EU-0001", "fund_name": "Atlas Europe Equity Fund"},
             {"fund": "FND-EU-0002", "fund_name": "Borealis Euro Bond Fund"}], 2),
}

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
    client_id = os.environ.get("OIDC_CLIENT_ID", "ifp-portal-eu")
    secret = os.environ.get("OIDC_CLIENT_SECRET") or stop("OIDC_CLIENT_SECRET is not set")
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


def parse_sse(text: str) -> list[tuple[str, dict]]:
    out = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        lines = [line for line in block.split("\n") if line and not line.startswith(":")]
        if lines:
            fields = dict(line.split(": ", 1) for line in lines if ": " in line)
            out.append((fields.get("event", ""), json.loads(fields.get("data", "{}"))))
    return out


def same(expected, got) -> bool:
    if isinstance(got, dict):
        got = got.get("id") or got.get("value")
    if isinstance(got, str) and got.rstrip("/").rsplit("/", 1)[-1] == str(expected):
        return True
    try:
        return decimal.Decimal(str(expected)) == decimal.Decimal(str(got))
    except (decimal.InvalidOperation, ValueError):
        return str(expected) == str(got)


def one_run(agent: str, person_token: str, number: int) -> None:
    from ifp_common import _jws, hashes, keys
    from ifp_common.envelope import verify_envelope
    from ifp_common.keys import KeySet

    username, context, surface, question, operation, expected, count = CASES[agent]
    scope = context.split("-", 1)[1]
    holder = f"agent-{agent}-{scope}"
    run_id = "run_" + secrets.token_hex(16)
    body = {"context_id": context, "agent": agent, "time_pair": {"mode": "latest"},
            "conversation_id": "cnv_" + secrets.token_hex(16), "turn_id": "trn_" + secrets.token_hex(16),
            "run_id": run_id, "question_hash": hashes.question_hash(keys.load_secret("question-hash"), question)}
    opened = _call("POST", SESSION_URL, "/v1/sessions", "session-service", body, person_token)
    if not check(f"run {number}: a session for the {agent} agent in {context} ({opened.status_code})",
                 opened.status_code == 201, opened.text[:200]):
        return
    sid, token = opened.json()["session"]["sid"], opened.json()["session_token"]
    check(f"run {number}: the token's holder is {holder}", _jws.peek_claims(token).get("holder") == holder)
    resolved = _call("POST", REGISTRY_URL, "/v1/builds/resolve", "registry-api",
                     {"projection": agent, "wall_scope": context, "time_pair": {"mode": "latest"}})
    if not check(f"run {number}: the live {agent} build of {context} ({resolved.status_code})",
                 resolved.status_code == 200, resolved.text[:200]):
        return
    build = resolved.json()["build"]
    stamps = {"build_id": build["build_id"], "synthetic": build["synthetic"], "resident": build["resident"]}
    started = _call("POST", GATEWAY_URL, "/v1/runs", "llm-gateway",
                    {"question": question, "history": [], "build": stamps, "accept_model_routes": ["local"]}, token)
    if not check(f"run {number}: the run is opened at llm-gateway ({started.status_code})", started.status_code == 201,
                 started.text[:300]):
        return
    plan_mode = started.json()["plan_mode"]
    client, stream = _call("POST", f"http://{holder}-eu:8000", "/v1/runs", holder,
                           {"run_id": run_id, "question": question, "plan_mode": plan_mode,
                            "time_pair": {"mode": "latest"}, "cross_region": False}, token, stream=True)
    with client, stream as response:
        status = response.status_code
        text = "".join(response.iter_text())
    if not check(f"run {number}: {holder}-eu started the run ({status}, plan mode {plan_mode})", status == 200,
                 text[:300]):
        return
    events = parse_sse(text)
    done = events[-1][1] if events else {}
    tools = [data for name, data in events if name == "tool"]
    check(f"run {number}: done {done.get('outcome')}; tool events {[(t['operation'], t['surface'], t['outcome'], t['error_code'], t['fact_count']) for t in tools]}",
          done.get("outcome") == "final" and [t["operation"] for t in tools] == [operation]
          and all(t["surface"] == surface for t in tools))
    record = _call("GET", GATEWAY_URL, f"/v1/runs/{run_id}/answer", "llm-gateway", None, token)
    answer = record.json() if record.status_code == 200 else {}
    envelopes = answer.get("envelopes") or []
    text_of_record = (answer.get("answer") or {}).get("text") or ""
    refused_501 = bool(tools) and tools[0]["outcome"] == "refused" and tools[0]["error_code"] == "not_implemented"
    if surface == "mcp" and refused_501:
        print(f"xfail run {number}: {agent}/{operation} over MCP refused 501 not_implemented by query-api-eu "
              "(the MCP surface before branch 26)")
        check(f"run {number}: the run is still final at the gateway ({answer.get('status')}), no envelope, the "
              f"answer of record says {text_of_record!r}",
              answer.get("status") == "final" and not envelopes and text_of_record == NOTHING_FOUND)
    elif check(f"run {number}: the answer of record ({record.status_code}, {answer.get('status')}) has one envelope",
               answer.get("status") == "final" and len(envelopes) == 1):
        try:
            body = verify_envelope(envelopes[0], KeySet.load(), signer="query-api", session_id=sid, run_id=run_id)
        except Exception as exc:  # noqa: BLE001
            check(f"run {number}: the envelope verifies", False, type(exc).__name__)
            return
        facts = body["facts"]
        missing = [w for w in expected if not any(all(k in f["values"] and same(v, f["values"][k])
                                                      for k, v in w.items()) for f in facts)]
        check(f"run {number}: the envelope verifies; {body['operation']['name']} gave {len(facts)} facts, the "
              "test form's expected facts among them",
              body["operation"]["name"] == operation and len(facts) == count and not missing, json.dumps(missing))
        citations = (answer.get("answer") or {}).get("citations") or []
        check(f"run {number}: {len(citations)} citations, one per fact; every statement in the answer",
              [c.get("fact_id") for c in citations] == [f["fact_id"] for f in facts]
              and all(f["statement"] in text_of_record for f in facts))
        check(f"run {number}: the stream carried no statement, fact value or question",
              not any(f["statement"] in text for f in facts) and question not in text)
    closed = _call("POST", SESSION_URL, f"/v1/sessions/{sid}/close", "session-service", {"reason": "answer_filed"})
    late = _call("GET", GATEWAY_URL, f"/v1/runs/{run_id}/answer", "llm-gateway", None, token)
    check(f"run {number}: session closed ({closed.status_code}); the token is then refused ({late.status_code})",
          closed.status_code == 200 and late.status_code == 401)
    if number == 1:
        print(f"      answer of record: {text_of_record}")


def main(argv: list[str]) -> int:
    phase = argv[1] if len(argv) > 1 else ""
    if phase == "signin":
        print(signin(os.environ.get("CHECK_USER") or stop("CHECK_USER is not set")))
        return 0
    if phase == "turn":
        agent = os.environ.get("AGENT") or stop("AGENT is not set")
        token = os.environ.get("PERSON_TOKEN") or stop("PERSON_TOKEN is not set")
        for number in (1, 2, 3):  # the same container, three runs in a row (the fix of branch 22)
            one_run(agent, token, number)
        return 0 if failures == 0 else 1
    stop("phase: signin or turn")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
