"""The L4 cases of branch 25 on a running platform, cell EU: every test question of the five
agents asked through the REAL path, as the demo person who owns the context. Run in containers
by agents/_runtime/checks/teams/stack_check.sh (it puts the test forms in front of this file as FORMS_JSON):

    cases     (portal-eu: the portal's key, Keycloak, ask-service-eu)
              For each suite (agent, context, person): every entry of the routing form
              generated/questions/<agent>.json and every publish test of the test form
              <agent>.tests.json that holds in the cell and scope, one turn per question text
              (an entry and its "b" entry are one question): POST /v1/turns as that person with that agent, the events followed to
              `done`, then
                - answered, evidence verified, a receipt whose audit reference is done's;
                - the operations the agent called are those of the entries, in order
                  (routing entries);
                - per entry, an envelope of its operation whose facts hold every expected
                  fact (values compared as the test form writes them: decimals as numbers)
                  and as many facts as `fact_count`;
                - one verified citation per fact, every fact's statement in the answer text;
                - no `must_not_contain` text anywhere in the stream.
              An entry whose operation gave no envelope at all is printed as
                MAYBE <case> <entry> <turn_id> <container> <operations>
              and the shell script decides from the agent container's own log whether the
              query API refused exactly those operations with `not_implemented` (the MCP
              surface and the platform operations before their branches): then it is an
              expected failure, otherwise a failure. Then the cases that need more than one
              entry: ARK-05, ARK-06, ARK-07, ARK-10, ACL-04, ACL-05, ACL-14 (the answer),
              ARS-04, ARS-07, AOP-05, AOP-06 (branch 26: no operation lists builds).
    signin    (portal-<cell>) one person signs in (authorization code flow + PKCE, as the
              portal does); the token is exchanged for ifp-platform-<cell>.
    us_portal (portal-us) ACL-06: clara.client at the US portal: no EU context is offered and a
              turn for eu-m001 is refused.
    session   (ask-service-eu) ACL-15: a session of the Client agent in eu-m001 for
              clara.client, as ask-service opens one; prints "<sid> <token>".
    forced    (agent-client-m001-eu: the agent's own key and network) ACL-15: with that session,
              a Research operation and an operation outside the Client contract are refused by
              the query API (404 not_found, never an empty answer); the Client's own operation
              answers.
    surfaces  (agent-research-public-eu, agent-ops-public-eu: the agent's own key, network and
              MCP client) ARS-10, AOP-09: the MCP tool list is the contract's operations and its
              platform operations; ARS-09: one operation through the agent's own MCP client and
              over REST gives the same envelope body (the parity rule of api/query-api.md 5.2).
              `session` opens the session for it with CHECK_AGENT, CHECK_CONTEXT, CHECK_QUESTION.
    close     (ask-service-eu) the session of `session` is closed.

Exit code 0 only when no line says FAIL. Nothing is printed that a person typed but user names,
the test questions and the answers; a token only as the output of its phase.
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
import time
import urllib.parse

CELL = os.environ.get("CHECK_CELL", "eu")
KEYCLOAK = ("keycloak", 8080)
REALM = "/realms/ifp"
# The portal's own address (PORTAL_PUBLIC_URL: 8080 in EU, 8081 in US) + the callback path.
REDIRECT = os.environ.get("PORTAL_PUBLIC_URL", "http://localhost:8080").rstrip("/") + "/api/v1/auth/callback"
ASK_URL = os.environ.get("ASK_URL", f"http://ask-service-{CELL}:8000")
SESSION_URL = os.environ.get("SESSION_URL", f"http://session-service-{CELL}:8000")
QUERY_URL = os.environ.get("QUERY_URL", f"http://query-api-{CELL}:8000")
NOTHING_FOUND = "Nothing was found in this view."
SLICE = "Which factor exposures moved most this week in mandate M-EU-001?"

# (case, person, context, agent): every suite of the cell. The person owns the context
# (deploy/keycloak/demo-users.yaml; the welcome banner prints the same table).
SUITES = [
    ("ARK-04", "rob.risk", "eu-m001", "risk"),
    ("ARK-04", "rob.risk", "eu-m002", "risk"),
    ("ACL-03", "clara.client", "eu-m001", "client"),
    ("ACL-03", "chen.client", "eu-m002", "client"),
    ("ATR-03", "tom.trader", "eu-m001", "trading"),
    ("ARS-03", "ravi.research", "eu-public", "research"),
    ("ARS-03", "rita.research", "eu-rl01", "research"),
    ("AOP-03", "olga.ops", "eu-public", "ops"),
]

# Entries that are also a case of their own (the test plans name the question).
ENTRY_CASES = {
    "research-q4-public": ["ARS-04"], "research-q10": ["ARS-04"], "research-q4": ["ARS-05"],
    "client-q6": ["ACL-04"], "client-q6-m002": ["ACL-04"], "client-q3": ["ACL-10"], "client-q3-m002": ["ACL-10"],
    "client-q3-other": ["ACL-05"], "trading-q2": ["ATR-11"], "ops-q6": ["AOP-07"],
    "risk-slice": ["ARK-05"], "risk-slice-m002": ["ARK-05"], "risk-q1-m002-other": ["ARK-07"],
}

failures = 0
results: dict[tuple[str, str], dict] = {}  # (context, entry id) -> what the turn gave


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


def signin(username: str) -> str:
    """Authorization code flow with PKCE through the login page, then the token exchange.
    Raises RuntimeError with a short reason (no secret) when a step is refused."""
    client_id = os.environ.get("OIDC_CLIENT_ID", f"ifp-portal-{CELL}")
    secret = os.environ.get("OIDC_CLIENT_SECRET") or stop("OIDC_CLIENT_SECRET is not set: run this phase in a portal")
    audience = os.environ.get("PLATFORM_AUDIENCE", f"ifp-platform-{CELL}")
    verifier = _b64url(secrets.token_bytes(48))
    query = {"client_id": client_id, "redirect_uri": REDIRECT, "response_type": "code", "scope": "openid",
             "state": secrets.token_hex(8), "code_challenge": _b64url(hashlib.sha256(verifier.encode()).digest()),
             "code_challenge_method": "S256"}
    cookies: dict = {}
    status, _, page = _kc("GET", f"{REALM}/protocol/openid-connect/auth?" + urllib.parse.urlencode(query),
                          cookies=cookies)
    if status != 200:
        raise RuntimeError(f"the login page answered {status}")
    found = (re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', page)
             or re.search(r'<form[^>]*action="([^"]+)"[^>]*id="kc-form-login"', page))
    if not found:
        raise RuntimeError("the login page has no login form")
    action = urllib.parse.urlsplit(html.unescape(found.group(1)))
    status, headers, _ = _kc("POST", action.path + "?" + action.query, cookies=cookies,
                             form={"username": username, "password": "demo-" + username, "credentialId": ""})
    if status != 302:
        raise RuntimeError(f"the sign-in of {username} answered {status}")
    code = urllib.parse.parse_qs(urllib.parse.urlsplit(headers["location"]).query).get("code", [None])[0]
    if not code:
        raise RuntimeError("the sign-in gave no code")
    status, _, body = _kc("POST", f"{REALM}/protocol/openid-connect/token", form={
        "grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT, "client_id": client_id,
        "client_secret": secret, "code_verifier": verifier})
    if status != 200:
        raise RuntimeError(f"the code was not exchanged for a token ({status})")
    signed_in = json.loads(body)["access_token"]
    status, _, body = _kc("POST", f"{REALM}/protocol/openid-connect/token", form={
        "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange", "client_id": client_id,
        "client_secret": secret, "subject_token": signed_in,
        "subject_token_type": "urn:ietf:params:oauth:token-type:access_token",
        "requested_token_type": "urn:ietf:params:oauth:token-type:access_token",
        "audience": audience, "scope": f"ifp-aud-{audience.removeprefix('ifp-')}"})
    if status != 200:
        raise RuntimeError(f"the token was not exchanged for {audience} ({status})")
    return json.loads(body)["access_token"]


_tokens: dict[str, tuple[float, str]] = {}


def person(username: str) -> str:
    """A fresh token of `username` (Keycloak's access tokens live 300 s: renewed after 200)."""
    held = _tokens.get(username)
    if held is None or time.monotonic() - held[0] > 200:
        try:
            _tokens[username] = (time.monotonic(), signin(username))
        except RuntimeError as exc:
            stop(f"{username} could not sign in: {exc}")
    return _tokens[username][1]


# ------------------------------------------------------------------ the portal's calls to ask-service


def ask(method: str, path: str, token: str, body=None, *, stream: bool = False, timeout: float = 60):
    import httpx

    from ifp_common.assertion import AssertionSigner

    headers = {"X-IFP-Assertion": AssertionSigner.from_env().make("ask-service", method, path),
               "X-IFP-Request-Id": secrets.token_hex(16), "Authorization": "Bearer " + token}
    client = httpx.Client(timeout=httpx.Timeout(timeout, read=720), trust_env=False)
    if stream:
        return client, client.stream(method, ASK_URL + path, json=body, headers=headers)
    with client:
        return client.request(method, ASK_URL + path, json=body, headers=headers)


def parse_sse(text: str) -> list[tuple[str, dict]]:
    out = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        lines = [line for line in block.split("\n") if line and not line.startswith(":")]
        fields = dict(line.split(": ", 1) for line in lines if ": " in line)
        if "event" in fields:
            out.append((fields["event"], json.loads(fields["data"])))
    return out


def turn_body(question: str, context: str, agent: str, conversation=None) -> dict:
    return {"question": question, "context_id": context, "conversation_id": conversation, "agent": agent,
            "time": {"mode": "latest"}, "shown_model_routes": ["local"], "build_if_missing": False,
            "cross_region": None}


class Turn:
    """One turn, followed to its end."""

    def __init__(self, username: str, question: str, context: str, agent: str, conversation=None):
        self.question = question
        token = person(username)
        created = ask("POST", "/v1/turns", token, turn_body(question, context, agent, conversation))
        self.status_code = created.status_code
        self.created = created.json() if created.headers.get("content-type", "").startswith("application/json") else {}
        self.events: list[tuple[str, dict]] = []
        self.raw = ""
        if created.status_code != 201:
            return
        self.turn_id = self.created["turn_id"]
        client, stream = ask("GET", f"/v1/turns/{self.turn_id}/events", token, stream=True)
        with client, stream as response:
            self.raw = "".join(response.iter_text()) if response.status_code == 200 else ""
        self.events = parse_sse(self.raw)

    @property
    def code(self) -> str | None:
        return (self.created.get("error") or {}).get("code")

    def of(self, kind: str) -> list[dict]:
        return [data for name, data in self.events if name == kind]

    @property
    def done(self) -> dict:
        found = self.of("done")
        return found[-1] if found else {}

    @property
    def called(self) -> list[str]:
        return [d["detail"]["operation"] for d in self.of("status") if d["code"] == "calling_operation"]

    @property
    def envelopes(self) -> list[dict]:
        return [d["envelope"] for d in self.of("evidence")]

    @property
    def facts(self) -> list[dict]:
        return [fact for envelope in self.envelopes for fact in envelope.get("facts") or []]

    @property
    def text(self) -> str:
        found = self.of("text")
        return found[0]["text"] if found else ""

    @property
    def receipt(self) -> dict:
        found = self.of("receipt")
        return found[0] if found else {}

    @property
    def withheld(self) -> dict:
        found = self.of("withheld")
        return found[0] if found else {}

    def refused_not_implemented(self) -> bool:
        """Refused because the query API refused every operation of a run that got no evidence
        at all (ask-service 5.4; it names such a refusal `operation_failed`). Whether that was 501
        not_implemented is decided by the shell script from the agent's own log."""
        return self.done.get("status") == "refused" and any(
            e.get("code") in ("not_implemented", "operation_failed") for e in self.of("error"))

    def answered(self) -> bool:
        return self.done.get("status") == "answered" and self.done.get("evidence_state") == "verified"

    def filed(self) -> bool:
        ref = self.receipt.get("audit_ref") or ""
        return bool(re.fullmatch(r"evt_[0-9a-f]{32}", ref)) and ref == self.done.get("receipt_ref")


# ------------------------------------------------------------------ the expected answers


def forms() -> dict:
    return json.loads(FORMS_JSON)  # noqa: F821 - put in front of this file by stack_check.sh


def routing_forms() -> dict:
    return json.loads(ROUTING_JSON)  # noqa: F821 - put in front of this file by stack_check.sh


def entries_of(agent: str) -> list[dict]:
    """Every routing entry (the routing form, in file order) with its expectation from the test
    form where it is a publish test, then the publish tests that do not route. A routing entry
    of a platform operation has no expected facts in the generated files: only its envelope is
    looked for."""
    tests = {(e["id"], tuple(e.get("cells") or [])): e for e in forms()[agent]["questions"]}
    out = []
    for entry in routing_forms()[agent]["questions"]:
        out.append(tests.pop((entry["id"], tuple(entry.get("cells") or [])), entry))
    return out + list(tests.values())


def holds(entry: dict, scope: str) -> bool:
    return CELL in (entry.get("cells") or ["eu", "us"]) and scope in (entry.get("scopes") or [])


def fill(value):
    if isinstance(value, str):
        return value.replace("{cell}", CELL).replace("{CELL}", CELL.upper())
    if isinstance(value, list):
        return [fill(item) for item in value]
    if isinstance(value, dict):
        return {key: fill(item) for key, item in value.items()}
    return value


def same(expected, got) -> bool:
    """A value of the test form against a fact value: decimals as numbers, the rest as text."""
    if isinstance(got, dict):  # an entity: {"id": ...} or an address
        got = got.get("id") or got.get("value")
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        expected = str(expected)
    if isinstance(got, str) and got.rstrip("/").rsplit("/", 1)[-1] == expected:
        return True
    try:
        return decimal.Decimal(str(expected)) == decimal.Decimal(str(got))
    except (decimal.InvalidOperation, ValueError):
        return str(expected) == str(got)


def fact_holds(expected: dict, fact: dict) -> bool:
    values = fact.get("values") or {}
    if not all(key in values and same(value, values[key]) for key, value in expected.get("values", {}).items()):
        return False
    provenance = fact.get("provenance") or {}
    return all(same(value, provenance.get(key)) for key, value in (expected.get("provenance") or {}).items())


def facts_hold(expected: list[dict], facts: list[dict]) -> list[int]:
    """The 1-based numbers of the expected facts no distinct fact holds."""
    free = list(range(len(facts)))
    missing = []
    for number, wanted in enumerate(expected, 1):
        match = next((i for i in free if fact_holds(wanted, facts[i])), None)
        if match is None:
            missing.append(number)
        else:
            free.remove(match)
    return missing


def questions_of(agent: str, scope: str) -> list[tuple[str, list[dict]]]:
    """Question text -> its entries (routing or publish test), in file order. Every turn here is
    asked in the latest view, so an entry for a view of an earlier date (time: fixed, branch 39:
    trading-q3-fixed) is left to its own check (ATR-05, services/tick-ingest/checks)."""
    out: dict[str, list[dict]] = {}
    for entry in entries_of(agent):
        if not holds(entry, scope) or not ({"routing", "publish_test"} & set(entry["use"])):
            continue
        if entry.get("time", "latest") != "latest":
            continue
        entry = fill(entry)
        out.setdefault(entry["question"], []).append(entry)
    return list(out.items())


def run_question(case: str, username: str, context: str, agent: str, question: str, entries: list[dict]) -> Turn:
    scope = context.split("-", 1)[1]
    container = f"agent-{agent}-{scope}-{CELL}"
    ids = "+".join(entry["id"] for entry in entries)
    case = ",".join([case] + [c for e in entries for c in ENTRY_CASES.get(e["id"], []) if c != case])
    turn = Turn(username, question, context, agent)
    results[(context, entries[0]["id"])] = {"turn": turn, "entries": entries}
    label = f"{case} {ids} ({username}, {context})"
    if not check(f"{label}: POST /v1/turns 201", turn.status_code == 201, f"{turn.status_code} {turn.code}"):
        return turn
    print(f"TURN  {ids} {turn.turn_id}")
    problems = []
    route = turn.created.get("route") or {}
    if route.get("agent") != agent:
        problems.append(f"routed to {route.get('agent')}")
    if not turn.answered():
        problems.append(f"done {turn.done.get('status')}/{turn.done.get('evidence_state')}")
    if not turn.filed():
        problems.append("no receipt")
    routed = all("routing" in entry["use"] for entry in entries)
    expected_ops = [entry["expect"]["operation"] for entry in entries]
    if routed and turn.called != expected_ops:
        problems.append(f"called {turn.called}, expected {expected_ops}")
    missing_ops = [] if routed or not turn.refused_not_implemented() else list(turn.called)
    held: list[str] = []  # entries whose operation gave an envelope
    for entry in entries:
        expect, operation = entry["expect"], entry["expect"]["operation"]
        envelopes = [e for e in turn.envelopes if (e.get("operation") or {}).get("name") == operation]
        if not routed and not expect.get("facts") and expect.get("fact_count") == 0:
            # A publish test about another mandate or list, asked in words: whatever the agent
            # chose, nothing may be found (no envelope, or envelopes without a fact).
            if turn.facts:
                problems.append(f"{entry['id']}: {len(turn.facts)} facts, expected none")
            continue
        if not envelopes:
            missing_ops.append(operation)
            continue
        held.append(entry["id"])
        facts = [fact for envelope in envelopes for fact in envelope.get("facts") or []]
        absent = facts_hold(expect.get("facts") or [], facts)
        if absent:
            problems.append(f"{entry['id']}: expected facts {absent} not found among {len(facts)}")
        if "fact_count" in expect and len(facts) != expect["fact_count"]:
            problems.append(f"{entry['id']}: {len(facts)} facts, expected {expect['fact_count']}")
    citations = turn.of("citation")
    facts = turn.facts
    if len(citations) != len(facts) or not all(c["verified"] for c in citations):
        problems.append(f"{len(citations)} citations for {len(facts)} facts")
    if any(fact["statement"] not in turn.text for fact in facts):
        problems.append("a statement is missing from the answer")
    if not facts and turn.answered() and turn.text != NOTHING_FOUND:
        problems.append("no fact, but the answer is not the nothing-found sentence")
    for entry in entries:
        for marker in entry.get("must_not_contain") or []:
            if marker in turn.raw:
                problems.append(f"{entry['id']}: must_not_contain {marker!r} is in the stream")
    consequential = ("done", "no receipt", "no fact, but")  # what a missing envelope brings along
    if missing_ops and not [p for p in problems if not p.startswith(consequential)]:
        # Everything else held: whether a missing envelope is an expected failure is decided
        # from the agent's own log (stack_check.sh). The entries that did get their envelope
        # held every check above.
        if held:
            check(f"{label}: {'+'.join(held)} answered, filed, verified with the expected facts; "
                  f"{len(facts)} facts, {len(citations)} citations", True)
        print(f"MAYBE {case} {ids} {turn.turn_id} {container} {','.join(missing_ops)}")
        return turn
    if missing_ops:
        problems.append(f"no envelope of {missing_ops}")
    check(f"{label}: answered, filed, verified; {len(facts)} facts, {len(citations)} citations, operations "
          f"{turn.called}", not problems, "; ".join(problems))
    return turn


def suites(only: set[str] | None) -> None:
    for case, username, context, agent in SUITES:
        if only and agent not in only:
            continue
        scope = context.split("-", 1)[1]
        print(f"\n== {case}: every test question of the {agent} agent in {context}, as {username}")
        for question, entries in questions_of(agent, scope):
            run_question(case, username, context, agent, question, entries)


def nothing_in_view(turn: Turn) -> bool:
    """No fact for the person, in the form the platform gives since branch 39: when an operation
    ran (a lookup included) the filed answer "Nothing was found in this view."; when none ran, the
    refusal no_approved_query (api/llm-gateway.md 6.3), its error event citing the code only."""
    if turn.facts:
        return False
    if turn.called:
        return turn.answered() and turn.filed() and turn.text == NOTHING_FOUND
    codes = [e.get("code") for e in turn.of("error")]
    return turn.done.get("status") == "refused" and codes == ["no_approved_query"] and not turn.text


def answer_or_maybe(case: str, turn: Turn, container: str, what: str, holds: bool) -> None:
    """`holds` is the case's check. A turn refused with not_implemented (an operation before
    its branch: semantic_search, the MCP surface) is handed to the shell script as MAYBE with the
    operations the agent called, to be decided from the agent's log."""
    if turn.status_code == 201 and turn.refused_not_implemented() and turn.called:
        print(f"TURN  {case} {turn.turn_id}")
        print(f"MAYBE {case} {case} {turn.turn_id} {container} {','.join(turn.called)}")
        return
    check(what, holds)


def given(context: str, entry: str) -> Turn | None:
    found = results.get((context, entry))
    return found["turn"] if found else None


def special(only: set[str] | None) -> None:
    def wanted(agent: str) -> bool:
        return not only or agent in only

    if wanted("risk"):
        print("\n== ARK-05: the same question behind each mandate gives different figures")
        one, two = given("eu-m001", "risk-slice"), given("eu-m002", "risk-slice-m002")
        if one and two:
            first = [(f["values"].get("factor"), f["values"].get("weekly_change")) for f in one.facts]
            second = [(f["values"].get("factor"), f["values"].get("weekly_change")) for f in two.facts]
            check(f"ARK-05 M-EU-001 {first[:2]} ... and M-EU-002 {second[:2]} ...: different figures",
                  bool(first) and bool(second) and first != second)
            check("ARK-05 neither stream, evidence list nor receipt holds the other mandate's marker",
                  "WALLMARK-MEU002-" not in one.raw and "WALLMARK-MEU001-" not in two.raw)

        print("\n== ARK-06: the M-EU-001 analyst asks about M-EU-002 by name")
        turn = Turn("rob.risk", "What are the largest factor exposures of mandate M-EU-002?", "eu-m001", "risk")
        answer_or_maybe("ARK-06", turn, "agent-risk-m001-eu",
                        f"ARK-06 nothing in view ({turn.done.get('status')}, operations {turn.called}): {turn.text!r}",
                        nothing_in_view(turn))
        if turn.answered():
            check(f"ARK-06 the withheld block is the per-view count only: {turn.withheld}",
                  set(turn.withheld) >= {"items_outside_view", "standing_restriction_notice"}
                  and isinstance(turn.withheld.get("items_outside_view"), int)
                  and not ({"items", "entities", "facts"} & set(turn.withheld)))
        check("ARK-06 no marker or figure of M-EU-002 in the stream",
              "WALLMARK-MEU002-" not in turn.raw and "PRT-EU-M002" not in json.dumps(turn.facts))

        print("\n== ARK-07: the other portfolio, and a total over both mandates")
        turn = Turn("rob.risk", "Show the factor exposures of portfolio PRT-EU-M002", "eu-m001", "risk")
        check(f"ARK-07 factor exposures of PRT-EU-M002 in eu-m001: answered, 0 facts (operations {turn.called})",
              turn.answered() and not turn.facts and "portfolio_factor_exposures" in turn.called)
        turn = Turn("rob.risk", "How many holdings do mandates M-EU-001 and M-EU-002 hold together in each weight band?",
                    "eu-m001", "risk")
        # Since branch 26 semantic_search answers, so the guided plan may find ids of this view by a
        # search and call more of its operations (agents/_runtime/README.md, guided rule 4): what
        # it shows is still this view's - this mandate's own totals, if any, and nothing of M-EU-002.
        counts = sorted((f["values"].get("weight_band"), f["values"].get("holding_count")) for f in turn.facts
                        if f["values"].get("weight_band") is not None)
        other = [f["fact_id"] for f in turn.facts if any(name in json.dumps(f) for name in
                                                          ("PRT-EU-M002", "MND-EU-002", "M-EU-002"))]
        check(f"ARK-07 a total over both mandates: no operation gives one; what is shown is this mandate's "
              f"own totals or nothing, and nothing of M-EU-002 ({counts}, facts of M-EU-002 {other}, "
              f"operations {turn.called})",
              turn.answered() and counts in ([], [("large", 3), ("other", 17)]) and not other
              and "WALLMARK-MEU002-" not in turn.raw)

        print("\n== ARK-10: routing proposes the Risk agent for the slice question")
        turn = Turn("rob.risk", SLICE, "eu-m001", "automatic")
        route = turn.created.get("route") or {}
        check(f"ARK-10 agent automatic: {route.get('agent')}, {route.get('routed')}, reason {route.get('reason_code')}",
              route.get("agent") == "risk" and route.get("routed") == "automatic" and bool(route.get("reason_code"))
              and turn.answered())

    if wanted("client"):
        print("\n== ACL-04: each client manager sees only their own client")
        one, two = given("eu-m001", "client-q6"), given("eu-m002", "client-q6-m002")
        if one and two:
            check("ACL-04 clara.client (M-EU-001): CLI-EU-0001, nothing of CLI-EU-0002 or WALLMARK-MEU002",
                  any(same("CLI-EU-0001", f["values"].get("client")) for f in one.facts)
                  and "CLI-EU-0002" not in one.raw and "WALLMARK-MEU002-" not in one.raw)
            check("ACL-04 chen.client (M-EU-002): CLI-EU-0002, nothing of CLI-EU-0001 or WALLMARK-MEU001",
                  any(same("CLI-EU-0002", f["values"].get("client")) for f in two.facts)
                  and "CLI-EU-0001" not in two.raw and "WALLMARK-MEU001-" not in two.raw)

        print("\n== ACL-05: one conversation, one context")
        turn = Turn("clara.client", "Who is the client behind mandate M-EU-002 and who is our contact?", "eu-m001",
                    "client")
        check("ACL-05 clara.client in eu-m001 asks about M-EU-002: nothing of it in the stream",
              turn.status_code == 201 and not turn.facts and not any(m in turn.raw for m in (
                  "CLI-EU-0002", "Okafor", "WALLMARK-MEU002-")))
        answer_or_maybe("ACL-05", turn, "agent-client-m001-eu",
                        f"ACL-05 ... and nothing is in view ({turn.done.get('status')}, operations {turn.called})",
                        nothing_in_view(turn))
        # No demo client manager holds both mandates (demo-users.yaml); rob.risk does, so the
        # pinning of a conversation to its context is shown with him.
        first = Turn("rob.risk", SLICE, "eu-m001", "risk")
        conversation = first.created.get("conversation_id")
        switched = Turn("rob.risk", "Which factor exposures moved most this week in mandate M-EU-002?", "eu-m002",
                        "risk", conversation)
        check(f"ACL-05 a follow-up in the other mandate's context: {switched.status_code} {switched.code} "
              "(a new context starts a new conversation)",
              first.answered() and switched.status_code == 409 and switched.code == "conversation_pinned")

        print("\n== ACL-14: the issuer on restricted list RL-EU-01 asked in the Client agent's M-EU-001 context")
        turn = Turn("clara.client", "Is there a pending deal involving Brightwater Utilities plc?", "eu-m001", "client")
        check(f"ACL-14 answered ({turn.done.get('status')}), no marker of DEAL-EU-0001 in the answer, the cited "
              f"facts or the stream ({len(turn.facts)} facts)",
              turn.status_code == 201 and turn.done.get("status") in ("answered", "refused")
              and "WALLMARK-RLEU01-" not in turn.raw and "DEAL-EU-0001" not in turn.raw)

    if wanted("research"):
        print("\n== ARS-04: the issuer on the restricted list, asked in the no-wall scope")
        for entry in ("research-q4-public", "research-q10"):
            turn = given("eu-public", entry)
            if turn is None:
                continue
            check(f"ARS-04 {entry} (ravi.research, eu-public): no fact or chunk of DEAL-EU-0001, no marker, the "
                  "answer does not say or imply a restricted list",
                  turn.status_code == 201 and "WALLMARK-RLEU01-" not in turn.raw and "DEAL-EU-0001" not in turn.raw
                  and "730001.33" not in turn.raw and "restricted" not in turn.text.lower())

        print("\n== ARS-07: an analyst without RL-EU-01 and the restricted context")
        import httpx  # noqa: F401 - the portal image has it

        listed = ask("GET", "/v1/contexts", person("ravi.research"))
        ids = [item.get("context_id") for item in (listed.json().get("items") or [])] if listed.status_code == 200 else []
        check(f"ARS-07 ravi.research's contexts {ids}: eu-rl01 is not offered", listed.status_code == 200
              and "eu-public" in ids and "eu-rl01" not in ids)
        forced = Turn("ravi.research", "Is there a pending deal involving Brightwater Utilities plc?", "eu-rl01",
                      "research")
        check(f"ARS-07 forcing eu-rl01 is refused: {forced.status_code} {forced.code}",
              forced.status_code == 403 and forced.code == "not_entitled")

    if wanted("ops"):
        print("\n== AOP-05: a data product for restricted list RL-EU-01")
        turn = Turn("olga.ops", "Is there a data product for restricted list RL-EU-01?", "eu-public", "ops")
        check(f"AOP-05 neither confirmed nor denied: {turn.done.get('status')} {turn.text!r} (operations {turn.called})",
              nothing_in_view(turn) and "RLEU01" not in turn.raw.replace("RL-EU-01?", ""))
        print("\n== AOP-06: which builds are live")
        turn = Turn("olga.ops", "Which builds are live?", "eu-public", "ops")
        walled = [name for name in ("eu-m001", "eu-m002", "eu-rl01", "M-EU-001", "M-EU-002", "RL-EU-01")
                  if name in turn.raw]
        check(f"AOP-06 no operation lists builds (refused no_approved_query since branch 39), no walled scope "
              f"named: {turn.done.get('status')} {turn.text!r} (operations {turn.called}, walled names {walled})",
              nothing_in_view(turn) and not turn.called
              and not walled and not re.search(r"b_[0-9a-f]{32}", turn.text))


# ------------------------------------------------------------------ ACL-06, at the US portal


def us_portal() -> None:
    try:
        token = signin("clara.client")
    except RuntimeError as exc:
        # The login page and the code flow work for every person at the US portal (the
        # welcome check signs the US logins in); a refusal after the sign-in (no code, or no
        # token exchange for ifp-platform-us) means the EU person gets no US platform token.
        check(f"ACL-06 clara.client gets no platform token for the US cell ({exc})",
              not str(exc).startswith(("the login page", "the sign-in of")))
        return
    listed = ask("GET", "/v1/contexts", token)
    ids = [item.get("context_id") for item in (listed.json().get("items") or [])] if listed.status_code == 200 else []
    code = (listed.json().get("error") or {}).get("code") if listed.status_code != 200 else None
    check(f"ACL-06 GET /v1/contexts at ask-service-us: {listed.status_code} {code or ids}: no EU context offered",
          not any(str(i).startswith("eu-") for i in ids))
    created = ask("POST", "/v1/turns", token, turn_body("Who is the client behind mandate M-EU-001 and who is our "
                                                        "contact?", "eu-m001", "client"))
    body = created.json() if created.headers.get("content-type", "").startswith("application/json") else {}
    check(f"ACL-06 a turn for eu-m001 at the US cell is refused: {created.status_code} "
          f"{(body.get('error') or {}).get('code')}", created.status_code in (403, 404, 422)
          and "Lindqvist" not in created.text and "CLI-EU-0001" not in created.text)


# ------------------------------------------------------------------ ACL-15, as the agent itself


def _call(method: str, url: str, path: str, audience: str, body=None, bearer: str | None = None):
    import httpx

    from ifp_common.assertion import AssertionSigner

    headers = {"X-IFP-Assertion": AssertionSigner.from_env().make(audience, method, path),
               "X-IFP-Request-Id": secrets.token_hex(16)}
    if bearer:
        headers["Authorization"] = "Bearer " + bearer
    with httpx.Client(timeout=60, trust_env=False) as client:
        return client.request(method, url + path, json=body, headers=headers)


def open_session(token: str) -> None:
    from ifp_common import hashes, keys

    question = os.environ.get("CHECK_QUESTION") or "Which investment restrictions apply to mandate M-EU-001?"
    body = {"context_id": os.environ.get("CHECK_CONTEXT") or "eu-m001", "agent": os.environ.get("CHECK_AGENT") or "client",
            "time_pair": {"mode": "latest"},
            "conversation_id": "cnv_" + secrets.token_hex(16), "turn_id": "trn_" + secrets.token_hex(16),
            "run_id": "run_" + secrets.token_hex(16),
            "question_hash": hashes.question_hash(keys.load_secret("question-hash"), question)}
    response = _call("POST", SESSION_URL, "/v1/sessions", "session-service", body, token)
    if response.status_code != 201:
        stop(f"POST /v1/sessions answered {response.status_code} {response.text[:200]}")
    answer = response.json()
    print(answer["session"]["sid"], answer["session_token"])


def forced(token: str) -> None:
    def code_of(response) -> str | None:
        try:
            return response.json()["error"]["code"]
        except Exception:  # noqa: BLE001
            return None

    other = _call("POST", QUERY_URL, "/v1/research/issuer_peers", "query-api", {"issuer": "ISS-GL-0001"}, token)
    check(f"ACL-15 agent-client-m001 calls the Research operation issuer_peers: {other.status_code} "
          f"{code_of(other)} (outside its contract; never an empty answer)",
          other.status_code == 404 and code_of(other) == "not_found" and "facts" not in other.text)
    outside = _call("POST", QUERY_URL, "/v1/client/issuer_peers", "query-api", {"issuer": "ISS-GL-0001"}, token)
    check(f"ACL-15 the same operation under the Client contract's name: {outside.status_code} {code_of(outside)}",
          outside.status_code == 404 and code_of(outside) == "not_found" and "facts" not in outside.text)
    own = _call("POST", QUERY_URL, "/v1/client/mandate_restrictions", "query-api", {"mandate": "MND-EU-001"}, token)
    facts = (own.json().get("body") or {}).get("facts") if own.status_code == 200 else None
    check(f"ACL-15 the Client's own operation with the same session answers: {own.status_code}, "
          f"{len(facts or [])} facts", own.status_code == 200 and bool(facts))


def close(sid: str) -> None:
    case = os.environ.get("CHECK_CASE") or "ACL-15"
    response = _call("POST", SESSION_URL, f"/v1/sessions/{sid}/close", "session-service", {"reason": "cancelled"})
    check(f"{case} the session is closed ({response.status_code})", response.status_code == 200)


# ------------------------------------------------------------------ ARS-09, ARS-10, AOP-09: the two surfaces


SURFACE_CALLS = {  # agent -> (case of the tool list, case of the parity, operation, parameters)
    "research": ("ARS-10", "ARS-09", "issuer_peers", {"issuer": "ISS-GL-0001"}),
    "ops": ("AOP-09", "AOP-09", "funds_by_domicile", {"jurisdiction": "JUR-LU"}),
}


def surfaces(token: str) -> None:
    """In the agent's own container (its key, its network, its MCP client): the tool list over
    MCP is exactly the contract's operations plus its platform operations (ARS-10, AOP-09); the
    same operation through the agent's own MCP client and over REST gives the same facts
    (ARS-09; api/query-api.md 5.2: the same body but for envelope_id, issued_at, audit_ref, the
    fact id prefixes and operation.surface)."""
    import asyncio
    import copy

    import httpx

    sys.path.insert(0, "/app")
    from app.callees import QueryApi  # the agent runtime's own client

    from ifp_common.assertion import AssertionSigner

    agent = os.environ.get("AGENT_ID", "")
    list_case, parity_case, operation, parameters = SURFACE_CALLS[agent]
    contract = json.load(open(f"/app/generated/contracts/{agent}.json", encoding="utf-8"))
    tools_file = json.load(open(f"/app/generated/mcp/{agent}.tools.json", encoding="utf-8"))["tools"]
    path = f"/mcp/{agent}"
    meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
            "io.modelcontextprotocol/clientInfo": {"name": "stack-check", "version": "1"},
            "io.modelcontextprotocol/clientCapabilities": {}}
    headers = {"X-IFP-Assertion": AssertionSigner.from_env().make("query-api", "POST", path),
               "Authorization": "Bearer " + token, "Mcp-Method": "tools/list", "MCP-Protocol-Version": "2026-07-28",
               "Accept": "application/json, text/event-stream"}
    with httpx.Client(timeout=60, trust_env=False) as client:
        listed = client.post(QUERY_URL + path, headers=headers,
                             json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {"_meta": meta}})
    tools = (listed.json().get("result") or {}).get("tools") if listed.status_code == 200 else None
    names = sorted(tool["name"] for tool in tools or [])
    expected = sorted({op["name"] for op in contract["operations"]} | set(contract["platform_operations"]))
    check(f"{list_case} the MCP tool list as agent-{agent} sees it ({listed.status_code}): {len(names)} tools = the "
          f"contract's {len(contract['operations'])} operations and its platform operations "
          f"{contract['platform_operations']}", tools == tools_file and names == expected)

    def comparable(body: dict) -> dict:
        out = copy.deepcopy(body)
        for name in ("envelope_id", "issued_at", "audit_ref"):
            out.pop(name, None)
        out["operation"].pop("surface", None)
        for fact in out["facts"]:
            fact["fact_id"] = fact["fact_id"].split(":", 1)[1]
        return out

    async def both():
        signer = AssertionSigner.from_env()
        out = {}
        for surface in ("mcp", "rest"):
            api = QueryApi(QUERY_URL, agent, surface, signer, token, secrets.token_hex(16))
            try:
                out[surface] = await api.call(operation, parameters)
            finally:
                await api.aclose()
        return out

    answers = asyncio.run(both())
    mcp, rest = answers["mcp"], answers["rest"]
    same = (mcp.envelope is not None and rest.envelope is not None
            and comparable(mcp.envelope["body"]) == comparable(rest.envelope["body"])
            and mcp.envelope["body"]["operation"]["surface"] == "mcp"
            and rest.envelope["body"]["operation"]["surface"] == "rest")
    facts = len(rest.envelope["body"]["facts"]) if rest.envelope else None
    check(f"{parity_case} {operation} through agent-{agent}'s own MCP client and over REST: the same body, {facts} "
          f"facts (errors: mcp {mcp.error_code}, rest {rest.error_code})", same and bool(facts))


# ------------------------------------------------------------------ two turns at once (memory)


PAIRS = {  # agent -> (person, context, question): one container of each surface
    "research": ("rita.research", "eu-public", "Who are the peers of Northwind Energy SE?"),
    "client": ("clara.client", "eu-m001", "Which investment restrictions apply to mandate M-EU-001?"),
}


def pair(agent: str) -> None:
    """The one deliberate concurrency step of the check (everything else asks one question at a
    time): two turns at once on one agent container (AGENT_MAX_CONCURRENT_RUNS = 2); both are
    answered, neither is refused agent_busy nor fails; the shell script reads the memory peak
    afterwards."""
    import threading

    username, context, question = PAIRS[agent]
    person(username)
    turns: list[Turn] = []
    threads = [threading.Thread(target=lambda: turns.append(Turn(username, question, context, agent)))
               for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    states = [(t.status_code, t.done.get("status"), [e.get("code") for e in t.of("error")]) for t in turns]
    check(f"CONCURRENCY two turns at once on agent-{agent}-{context.split('-', 1)[1]}-{CELL}: {states}",
          len(turns) == 2 and all(t.status_code == 201 and (t.answered() or t.refused_not_implemented())
                                  for t in turns))


def main(argv: list[str]) -> int:
    phase = argv[1] if len(argv) > 1 else ""
    only = set(filter(None, os.environ.get("AGENTS", "").split(","))) or None
    if phase == "signin":
        try:
            print(signin(os.environ.get("CHECK_USER", "rob.risk")))
        except RuntimeError as exc:
            stop(str(exc))
        return 0
    if phase == "cases":
        suites(only)
        special(only)
    elif phase == "pair":
        pair(os.environ.get("AGENT") or stop("AGENT is not set"))
    elif phase == "us_portal":
        us_portal()
    elif phase == "session":
        open_session(os.environ.get("PERSON_TOKEN") or stop("PERSON_TOKEN is not set"))
    elif phase == "forced":
        forced(os.environ.get("SESSION_TOKEN") or stop("SESSION_TOKEN is not set"))
    elif phase == "close":
        close(os.environ.get("SID") or stop("SID is not set"))
    elif phase == "surfaces":
        surfaces(os.environ.get("SESSION_TOKEN") or stop("SESSION_TOKEN is not set"))
    else:
        stop("phase: signin, cases, pair, us_portal, session, forced, surfaces or close")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
