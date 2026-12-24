"""The full-stack check of branch 31 (steward route and oversight), cell EU, run in containers of a
running platform. The client plays the portal: real sign-ins of the demo users through
ifp-portal-eu, the portal's service assertion, against the REAL ask-service, which passes every
steward and oversight request to the REAL oversight-service (and from there session-service,
registry-api, catalog-api, audit-service, steward-query and the two steward Ontop endpoints).

    signin    (portal-eu) one demo user signs in with the authorization code flow and PKCE, as the
              portal does; the token is exchanged for ifp-platform-eu and printed
    run       (portal-eu) the steps below with the tokens of STELLA, CARL, CORA and ROB
    turn      (portal-eu) ARS-08 / case P5: research-q2 asked by ROB in eu-public while the
              restriction is in force (the stub model must answer: IFP_LOCAL_ROUTE=stub)
    client    (portal-eu) ACL-07: client-q2 asked by CLARA (clara.client) in eu-m001
    erase-contact (portal-eu) ACL-08, only with ACL08=1: the contact's key destroyed by two
              people; the answer of "client" can no longer be read (irreversible on this stack)

Steps of "run" (one line "ok" or "FAIL" each; the case ids in brackets):

    roles       rob.risk and stella.steward outside their areas: 403 not_entitled   [OVS case 5, OVS-03]
    screens     contracts, glossary, data products, builds behind no wall, feedback [case 20, 21]
    console     a query behind no wall: verified, no WALLMARK; all walls without an approval
                refused; an update refused                                            [QRY-24, case 11, 13, 14]
    window      stella asks all-walls access, carl approves, stella reads every wall, carl
                alone reads every wall, stella cancels, the window is closed          [OVS-01, OVS-14, case 10, 12, 19]
    restrict    carl asks, carl alone refused, cora approves: done; the list shows it;
                the restriction.added event holds a count, no entity                  [OVS-06, case 1, 2, 17, REG-12]
    lift        cora asks to lift, carl approves: done; state=all shows removed_at   [OVS-08, case 6, REG-14]
    erasure     carl asks, cora approves: erasure.done; the event is found            [OVS-09, case 18, AUD-10]

Prints "RESTRICTION <id>" while the restriction is in force (the shell runs "turn" then) and
continues with "lift" when run with PHASE_PART=after. Exit code 0 only when every check is ok.
Nothing is printed that a person typed but user names; never a token except in "signin".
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

KEYCLOAK = ("keycloak", 8080)
REALM = "/realms/ifp"
REDIRECT = "http://localhost:8080/api/v1/auth/callback"
ASK_URL = os.environ.get("ASK_URL", "http://ask-service-eu:8000")
ENTITIES = [{"class": "ifp:Issuer", "id": "ISS-GL-0042"}, {"class": "ifp:Instrument", "id": "INS-GL-0042"}]
P = "PREFIX ifp: <https://ifp.example/ontology#> "
PUBLIC_QUERY = P + "SELECT ?f ?n WHERE { ?f a ifp:Fund ; ifp:name ?n } LIMIT 50"
WALLED_QUERY = P + "SELECT ?m ?o WHERE { ?m a ifp:Mandate ; ifp:objective ?o } LIMIT 50"
RESEARCH_Q2 = "Which suppliers does Halcyon Robotics AG depend on?"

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


# ------------------------------------------------------------------ calls as the portal makes them


def portal_signer():
    from ifp_common.assertion import AssertionSigner

    return AssertionSigner.from_env()


def ask(method: str, path: str, person: str, body=None, *, params=None, timeout: float = 160):
    import httpx

    headers = {"X-IFP-Assertion": portal_signer().make("ask-service", method, path),
               "X-IFP-Request-Id": secrets.token_hex(16), "Authorization": "Bearer " + person}
    with httpx.Client(timeout=timeout, trust_env=False) as client:
        return client.request(method, ASK_URL + path, json=body, params=params, headers=headers)


def code(response) -> str | None:
    try:
        return response.json()["error"]["code"]
    except Exception:
        return None


def console(person: str, query: str, *, all_walls: bool = False, approval_id: str | None = None):
    return ask("POST", "/v1/steward/console/queries", person, {
        "operation": "sparql", "parameters": {"query": query, "limit": 200}, "all_walls": all_walls,
        "approval_id": approval_id})


def decide(person: str, approval_id: str, decision: str = "approve"):
    return ask("POST", f"/v1/oversight/approvals/{approval_id}/decision", person, {"decision": decision})


# ------------------------------------------------------------------ the steps


def roles(t: dict) -> None:
    response = ask("GET", "/v1/oversight/approvals", t["rob"])
    check("roles: rob.risk on the oversight approvals: 403 not_entitled", code(response) == "not_entitled",
          response.text[:200])
    response = ask("GET", "/v1/oversight/restrictions", t["stella"])
    check("roles: stella.steward on the restriction list: 403 not_entitled", code(response) == "not_entitled",
          response.text[:200])
    response = decide(t["stella"], "apr_" + "0" * 32)
    check("roles: stella.steward deciding an approval: 403 not_entitled", code(response) == "not_entitled")
    response = ask("GET", "/v1/steward/glossary", t["rob"])
    check("roles: rob.risk on the steward glossary: 403 not_entitled", code(response) == "not_entitled")


def screens(t: dict) -> None:
    contracts = ask("GET", "/v1/steward/contracts", t["stella"])
    items = contracts.json().get("items", []) if contracts.status_code == 200 else []
    check(f"screens: {len(items)} contracts with their approved operations",
          len(items) == 6 and all(item["operations"] or item["platform_operations"] for item in items),
          contracts.text[:200])
    glossary = ask("GET", "/v1/steward/glossary", t["stella"], params={"q": "issuer", "limit": "5"})
    check("screens: the glossary names ifp:Issuer", glossary.status_code == 200
          and any(item.get("term") == "ifp:Issuer" for item in glossary.json().get("items", [])), glossary.text[:200])
    products = ask("GET", "/v1/steward/data-products", t["stella"])
    check(f"screens: data products behind no wall ({products.status_code})", products.status_code == 200
          and isinstance(products.json().get("items"), list), products.text[:200])
    builds = ask("GET", "/v1/steward/builds", t["stella"])
    scopes = {item.get("wall_scope") for item in builds.json().get("items", [])} if builds.status_code == 200 else {"?"}
    check(f"screens: live builds without all walls are behind no wall only ({sorted(scopes)})",
          builds.status_code == 200 and scopes <= {"eu-public"}, builds.text[:200])
    feedback = ask("GET", "/v1/steward/feedback", t["stella"])
    items = feedback.json().get("items", []) if feedback.status_code == 200 else None
    check("screens: the feedback queue holds ratings and categories, no text", items is not None and all(
        set(item) == {"turn_id", "rating", "category", "incident", "answer_ref", "wall_scope", "recorded_at",
                      "audit_ref"} for item in items), feedback.text[:200])


def console_steps(t: dict) -> None:
    public = console(t["stella"], WALLED_QUERY)
    body = public.json() if public.status_code == 200 else {}
    check("console: a steward query behind no wall is verified and holds no WALLMARK", public.status_code == 200
          and body.get("verified") is True and body.get("all_walls") is False and "WALLMARK" not in public.text,
          public.text[:300])
    funds = console(t["stella"], PUBLIC_QUERY)
    check(f"console: funds behind no wall are read ({len((funds.json().get('envelope') or {}).get('facts', []))} rows)",
          funds.status_code == 200 and (funds.json().get("envelope") or {}).get("facts"), funds.text[:300])
    refused = console(t["stella"], WALLED_QUERY, all_walls=True)
    check("console: all walls without an approval: 403 all_walls_not_approved",
          code(refused) == "all_walls_not_approved", refused.text[:200])
    update = console(t["stella"], "INSERT DATA { <https://ifp.example/id/x/1> <https://ifp.example/ontology#name> 'x' }")
    check("console: an update: 422 query_not_allowed", code(update) == "query_not_allowed", update.text[:200])


def window(t: dict) -> None:
    asked = ask("POST", "/v1/oversight/approvals", t["stella"],
                {"kind": "all_walls_session", "target": {}, "reason_code": "investigation"})
    if not check("window: stella.steward asks for all-walls access: pending", asked.status_code == 201
                 and asked.json().get("status") == "pending", asked.text[:200]):
        return
    approval_id = asked.json()["approval_id"]
    decided = decide(t["carl"], approval_id)
    answer = decided.json() if decided.status_code == 200 else {}
    check("window: carl.compliance approves: approved with a time limit, nothing executed",
          (answer.get("approval") or {}).get("status") == "approved"
          and (answer.get("approval") or {}).get("valid_until") and (answer.get("execution") or {}).get("state")
          == "not_needed", decided.text[:300])
    walled = console(t["stella"], WALLED_QUERY, all_walls=True, approval_id=approval_id)
    check("window: stella's all-walls query reads rows behind walls (WALLMARK-MEU001, WALLMARK-MEU002)",
          walled.status_code == 200 and walled.json().get("all_walls_basis") == "approval"
          and "WALLMARK-MEU001" in walled.text and "WALLMARK-MEU002" in walled.text, walled.text[:300])
    alone = console(t["carl"], WALLED_QUERY, all_walls=True)
    check("window: carl.compliance alone, signed in a moment ago: basis compliance_role",
          alone.status_code == 200 and alone.json().get("all_walls_basis") == "compliance_role", alone.text[:300])
    cancelled = ask("POST", f"/v1/oversight/approvals/{approval_id}/cancel", t["stella"])
    check("window: stella cancels her window", cancelled.status_code == 200
          and cancelled.json().get("status") == "cancelled", cancelled.text[:200])
    after = console(t["stella"], WALLED_QUERY, all_walls=True, approval_id=approval_id)
    check("window: after the cancel the window is closed: 403 all_walls_not_approved",
          code(after) == "all_walls_not_approved", after.text[:200])


def restrict(t: dict) -> str | None:
    asked = ask("POST", "/v1/oversight/restrictions", t["carl"],
                {"entities": ENTITIES, "reason_code": "inside_information"})
    if not check("restrict: carl.compliance asks to restrict ISS-GL-0042 and INS-GL-0042: pending",
                 asked.status_code == 201 and asked.json().get("kind") == "restriction_add", asked.text[:200]):
        return None
    approval_id = asked.json()["approval_id"]
    alone = decide(t["carl"], approval_id)
    check("restrict: carl approves his own request: 403 same_person", code(alone) == "same_person", alone.text[:200])
    decided = decide(t["cora"], approval_id)
    execution = (decided.json() if decided.status_code == 200 else {}).get("execution") or {}
    if not check(f"restrict: cora.compliance approves: executed ({execution.get('state')}, "
                 f"{execution.get('restriction_id')})", execution.get("state") == "done"
                 and str(execution.get("restriction_id", "")).startswith("rst_"), decided.text[:300]):
        return None
    listed = ask("GET", "/v1/oversight/restrictions", t["carl"])
    found = [item for item in listed.json().get("items", []) if item["restriction_id"] == execution["restriction_id"]] \
        if listed.status_code == 200 else []
    check("restrict: the restriction is in force with both entities", bool(found)
          and sorted(e["id"] for e in found[0]["entities"]) == ["INS-GL-0042", "ISS-GL-0042"], listed.text[:300])
    event = ask("GET", f"/v1/oversight/audit/{execution['audit_ref']}", t["carl"])
    check("restrict: the restriction.added event holds a count and no entity",
          event.status_code == 200 and event.json().get("event_type") == "restriction.added"
          and "ISS-GL-0042" not in event.text and (event.json().get("fields") or {}).get("entity_count") == 2,
          event.text[:300])
    steward = ask("GET", f"/v1/oversight/audit/{execution['audit_ref']}", t["stella"])
    check("restrict: stella.steward cannot look it up: 403 not_entitled", code(steward) == "not_entitled")
    return execution["restriction_id"]


def lift(t: dict, restriction_id: str) -> None:
    asked = ask("DELETE", f"/v1/oversight/restrictions/{restriction_id}", t["cora"],
                params={"reason_code": "correction"})
    if not check("lift: cora.compliance asks to lift it: pending", asked.status_code == 201
                 and asked.json().get("kind") == "restriction_remove", asked.text[:200]):
        return
    decided = decide(t["carl"], asked.json()["approval_id"])
    execution = (decided.json() if decided.status_code == 200 else {}).get("execution") or {}
    check("lift: carl.compliance approves: executed", execution.get("state") == "done", decided.text[:300])
    every = ask("GET", "/v1/oversight/restrictions", t["carl"], params={"state": "all"})
    found = [item for item in every.json().get("items", []) if item["restriction_id"] == restriction_id] \
        if every.status_code == 200 else []
    check("lift: the list with state=all shows removed_at", bool(found) and found[0].get("removed_at"),
          every.text[:300])


def case23(t: dict) -> None:
    """Contract case 23, the barrier behind the gate: oversight-service runs with ROLE_GATE=off
    (checks/case23_check.sh restarts it so); stella.steward lists the restrictions and looks up a
    restriction.added event. steward-query and audit-service refuse her on their own: 403
    oversight_session_required, no restricted entity. The restriction is added by carl and cora
    first and lifted again by the same two people at the end."""
    asked = ask("POST", "/v1/oversight/restrictions", t["carl"], {"entities": ENTITIES, "reason_code": "inside_information"})
    if not check("case 23: carl.compliance asks to restrict ISS-GL-0042 and INS-GL-0042: pending",
                 asked.status_code == 201, asked.text[:200]):
        return
    decided = decide(t["cora"], asked.json()["approval_id"])
    execution = (decided.json() if decided.status_code == 200 else {}).get("execution") or {}
    if not check(f"case 23: cora.compliance approves: executed ({execution.get('restriction_id')})",
                 execution.get("state") == "done", decided.text[:300]):
        return
    listed = ask("GET", "/v1/oversight/restrictions", t["stella"])
    check(f"case 23: stella.steward lists the restrictions behind the gate: {listed.status_code} {code(listed)} "
          "(from steward-query)", (listed.status_code, code(listed)) == (403, "oversight_session_required"),
          listed.text[:200])
    event = ask("GET", f"/v1/oversight/audit/{execution['audit_ref']}", t["stella"])
    check(f"case 23: stella.steward looks up the restriction.added event: {event.status_code} {code(event)} "
          "(from audit-service)", (event.status_code, code(event)) == (403, "oversight_session_required"),
          event.text[:200])
    check("case 23: no restricted entity is returned", "ISS-GL-0042" not in listed.text + event.text
          and "INS-GL-0042" not in listed.text + event.text)
    lift(t, execution["restriction_id"])


def erasure(t: dict) -> None:
    subject = os.environ.get("ERASE_SUBJECT") or f"person:stack-check-{secrets.token_hex(6)}"
    asked = ask("POST", "/v1/oversight/approvals", t["carl"],
                {"kind": "erasure", "target": {"subject_id": subject}, "reason_code": "data_subject_request"})
    if not check("erasure: carl.compliance asks to erase a data subject: pending", asked.status_code == 201,
                 asked.text[:200]):
        return
    decided = decide(t["cora"], asked.json()["approval_id"])
    execution = (decided.json() if decided.status_code == 200 else {}).get("execution") or {}
    check("erasure: cora.compliance approves: erasure.done", execution.get("state") == "done", decided.text[:300])
    if execution.get("audit_ref"):
        event = ask("GET", f"/v1/oversight/audit/{execution['audit_ref']}", t["carl"])
        check("erasure: the erasure.done event is found", event.status_code == 200
              and event.json().get("event_type") == "erasure.done", event.text[:300])


def research_turn(rob: str) -> None:
    """ARS-08 / case P5: a question about the restricted issuer in a build made before."""
    import httpx

    body = {"question": RESEARCH_Q2, "context_id": "eu-public", "conversation_id": None, "agent": "research",
            "time": {"mode": "latest"}, "shown_model_routes": ["local"], "build_if_missing": False,
            "cross_region": None}
    created = ask("POST", "/v1/turns", rob, body)
    if not check(f"ARS-08: research-q2 asked in eu-public ({created.status_code})", created.status_code == 201,
                 created.text[:300]):
        return
    turn_id = created.json()["turn_id"]
    path = f"/v1/turns/{turn_id}/events"
    headers = {"X-IFP-Assertion": portal_signer().make("ask-service", "GET", path), "Authorization": "Bearer " + rob}
    with httpx.Client(timeout=httpx.Timeout(60, read=720), trust_env=False) as client:
        text = client.get(ASK_URL + path, headers=headers).text
    events = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.split("\n") if ": " in line and not line.startswith(":"))
        if "event" in fields:
            events.append((fields["event"], json.loads(fields["data"])))
    withheld = next((data for kind, data in events if kind == "withheld"), {})
    facts = [fact for kind, data in events if kind == "evidence" for fact in data["envelope"]["facts"]]
    check("ARS-08: the standing notice is shown", withheld.get("standing_restriction_notice") is True,
          json.dumps(withheld)[:200])
    check(f"ARS-08: no fact names ISS-GL-0042 or INS-GL-0042 ({len(facts)} facts)",
          not any("ISS-GL-0042" in json.dumps(f) or "INS-GL-0042" in json.dumps(f) for f in facts))
    check("ARS-08: no count of removed facts is shown", not any("removed" in json.dumps(data).lower()
                                                                for kind, data in events if kind == "withheld"))


CLIENT_Q2 = "Who is the client behind mandate M-EU-001 and who is our contact?"
CONTACT = "data_subject:ClientContact/CCT-EU-0001"


def client_turn(clara: str) -> None:
    """ACL-07: client-q2, whose audit payloads need the key of the asker and of the contact
    (demo-world.md 8). Prints "TURN <id>"; the shell then searches the audit database."""
    import httpx

    body = {"question": CLIENT_Q2, "context_id": "eu-m001", "conversation_id": None, "agent": "client",
            "time": {"mode": "latest"}, "shown_model_routes": ["local"], "build_if_missing": False,
            "cross_region": None}
    created = ask("POST", "/v1/turns", clara, body)
    if not check(f"ACL-07: client-q2 asked by clara.client in eu-m001 ({created.status_code})",
                 created.status_code == 201, created.text[:300]):
        return
    turn_id = created.json()["turn_id"]
    path = f"/v1/turns/{turn_id}/events"
    headers = {"X-IFP-Assertion": portal_signer().make("ask-service", "GET", path), "Authorization": "Bearer " + clara}
    with httpx.Client(timeout=httpx.Timeout(60, read=720), trust_env=False) as client:
        text = client.get(ASK_URL + path, headers=headers).text
    check("ACL-07: the turn is answered", '"status":"answered"' in text.replace(" ", ""), text[-300:])
    print(f"TURN {turn_id}")


def erase_contact(t: dict, clara: str, turn_id: str) -> None:
    """ACL-08 (destructive, only with ACL08=1): the contact's key is destroyed by two people; the
    answer naming the contact can no longer be read."""
    asked = ask("POST", "/v1/oversight/approvals", t["carl"],
                {"kind": "erasure", "target": {"subject_id": CONTACT}, "reason_code": "data_subject_request"})
    if not check("ACL-08: carl.compliance asks to erase the contact CCT-EU-0001", asked.status_code == 201,
                 asked.text[:200]):
        return
    decided = decide(t["cora"], asked.json()["approval_id"])
    execution = (decided.json() if decided.status_code == 200 else {}).get("execution") or {}
    check("ACL-08: cora.compliance approves: erasure.done", execution.get("state") == "done", decided.text[:300])
    read = ask("GET", f"/v1/turns/{turn_id}", clara)
    state = read.json().get("content_state") if read.status_code == 200 else code(read)
    check(f"ACL-08: the answer can no longer be read ({state})", state in ("erased", "payload_erased")
          and "Maja Lindqvist" not in read.text, read.text[:300])


def main(argv: list[str]) -> int:
    phase = argv[1] if len(argv) > 1 else ""
    if phase == "signin":
        print(signin(os.environ.get("STACK_USER") or stop("STACK_USER is not set")))
        return 0
    tokens = {name: os.environ.get(name.upper()) for name in ("stella", "carl", "cora", "rob")}
    if phase == "run":
        if not all(tokens.values()):
            stop("STELLA, CARL, CORA and ROB must be set")
        if os.environ.get("PHASE_PART") == "after":
            lift(tokens, os.environ.get("RESTRICTION_ID") or stop("RESTRICTION_ID is not set"))
            erasure(tokens)
        else:
            roles(tokens)
            screens(tokens)
            console_steps(tokens)
            window(tokens)
            restriction_id = restrict(tokens)
            if restriction_id:
                print(f"RESTRICTION {restriction_id}")
        return 0 if failures == 0 else 1
    if phase == "case23":
        if not all(tokens.values()):
            stop("STELLA, CARL, CORA and ROB must be set")
        case23(tokens)
        return 0 if failures == 0 else 1
    if phase == "turn":
        research_turn(tokens["rob"] or stop("ROB is not set"))
        return 0 if failures == 0 else 1
    if phase == "client":
        client_turn(os.environ.get("CLARA") or stop("CLARA is not set"))
        return 0 if failures == 0 else 1
    if phase == "erase-contact":
        erase_contact(tokens, os.environ.get("CLARA") or stop("CLARA is not set"),
                      os.environ.get("TURN_ID") or stop("TURN_ID is not set"))
        return 0 if failures == 0 else 1
    stop("phase: signin, run, case23, turn, client or erase-contact")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
