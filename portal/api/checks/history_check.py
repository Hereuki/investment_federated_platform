"""The full-stack check of branch 32 (feat/portal-history-and-reopen), cell EU, through the portal the
way a browser calls it. Run by checks/history_check.sh on the running platform, in the network view
of `edge` (http://localhost:8080 is the EU portal, :8082 the sign-in pages). Fed to Python after
checks/browser.py on one stream (stdin), so the browser's names are already defined.

    1  rob.risk asks the slice question; the stream ends `answered`              (turn 1)
    2  a follow-up in the same conversation; same conversation, seq 2, answered  (turn 2; ASK-17, PRT-07)
       a follow-up naming another context: 409 conversation_pinned           (ASK-18 on the platform)
    3  turn 1 reopened: content_state shown, the same text and receipt       (ASK-19 first half, WEB-16 API half)
    4  feedback "I should not see this" on turn 1: 200; with a comment: 422  (ACL-12, PRT-11)
    5  pin turn 1: the library lists it with the generated title; unpin      (P7, WEB-19 API half)
    6  History: the conversation with its generated title and two turns; archive, restore (W7)
    7  clara.client asks a suggested Client agent question in eu-m001: the title is
       "Client agent - Mandate M-EU-001 (EU) - <date>": no client name, nothing typed   (ACL-13)
    8  NEEDS BRANCH 31: carl.compliance asks to restrict the subject of a fact turn 1 cites,
       cora.compliance approves (two people, api/oversight-service.md 5.8, 5.10); then turn 1
       reopens as restricted_since with the question only (ASK-19, WEB-16); a third question in the
       conversation is answered and its history leaves the restricted turns out (ASK-17); the
       restriction is lifted again (two people) so the platform is left as found. While the
       oversight path does not answer (501, 404, 503) the step is reported "xfail ... needs 31"
       and not counted.

ASK-20 (the entitlement removed in Keycloak) needs a temporary Keycloak administrator, an operator
action (api/keycloak-realm.md 9.5); it is in services/ask-service/checks/l3.sh, not here.

Prints one line "ok" / "FAIL" / "xfail" / "XPASS" per check, and lines "TURN1 <id>", "TURN2 <id>",
"TURN3 <id>", "SHOWN_BEFORE_3 <n>" for history_check.sh, which reads the audit trail and the
portal's database after this script. Exit code 0 only when every counted check is ok.
"""

import datetime
import json
import sys

if "Browser" not in globals():  # run as a module next to browser.py
    from browser import Browser, parse_events  # noqa: F401

QUESTION = "Which factor exposures moved most this week in mandate M-EU-001?"
FOLLOW_UP = "And which of these factor exposures moved least this week in mandate M-EU-001?"
THIRD = "Which factor exposures moved most this week in mandate M-EU-001, once more?"
CONTEXT = "eu-m001"
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
CLIENT_NAMES = ("Vossberg", "Ingrid", "CCT-EU-")  # demo-world: a client contact's name and id form
NEEDS_31 = "needs 31 feat/steward-route-and-oversight - integration"

failures = 0


def check(what: str, holds, detail: str = "") -> bool:
    global failures
    if holds:
        print(f"ok    {what}")
    else:
        failures += 1
        print(f"FAIL  {what} {detail}".rstrip())
    sys.stdout.flush()
    return bool(holds)


def xreport(what: str, holds: bool, detail: str = "") -> None:
    print(f"XPASS {what} (marked '{NEEDS_31}'; remove the mark)" if holds else f"xfail {what}: {detail} ({NEEDS_31})")
    sys.stdout.flush()


def date_today() -> str:
    now = datetime.datetime.now(datetime.timezone.utc)
    return f"{now.day} {MONTHS[now.month - 1]} {now.year}"


def body(question: str, conversation_id=None, context=CONTEXT, shown=("local",)) -> dict:
    return {"question": question, "context_id": context, "conversation_id": conversation_id, "agent": "automatic",
            "time": {"mode": "latest"}, "shown_model_routes": sorted(shown), "build_if_missing": False,
            "cross_region": None}


def ask_and_follow(browser, question: str, conversation_id=None, context=CONTEXT, shown=("local",)):
    """POST /api/v1/turns, then the stream to `done`. Returns (created, done data) or (None, answer)."""
    created = browser.api("POST", "/api/v1/turns", body(question, conversation_id, context, shown))
    if created.status != 201:
        return None, created
    made = created.json()
    answer, _ = browser.stream(made["events_url"])
    events = parse_events(answer.body)
    done = events[-1][2] if events and events[-1][1] == "done" else {}
    return made, done


def shown_routes(browser, context: str) -> tuple[str, ...]:
    items = browser.api("GET", "/api/v1/contexts").json().get("items", [])
    found = next((item for item in items if item["context_id"] == context), None)
    return tuple(sorted(set(found["automatic_model_routes"]))) if found else ("local",)


def two_people(subject: dict) -> tuple[str | None, str]:
    """Branch 31: carl.compliance asks to restrict one entity, cora.compliance approves. Returns
    (restriction_id or None, what happened)."""
    carl, cora = Browser(), Browser()
    try:
        carl.sign_in("carl.compliance", fresh=True)
        cora.sign_in("cora.compliance", fresh=True)
    except AssertionError as exc:
        return None, f"sign-in of the compliance officers: {exc}"
    asked = carl.api("POST", "/api/v1/oversight/restrictions",
                     {"entities": [{"class": subject["class"], "id": subject["id"]}], "reason_code": "correction"})
    if asked.status != 201:
        return None, f"POST /api/v1/oversight/restrictions answered {asked.status} {asked.text()[:160]}"
    approval_id = asked.json().get("approval_id")
    decided = cora.api("POST", f"/api/v1/oversight/approvals/{approval_id}/decision", {"decision": "approve"})
    execution = decided.json().get("execution", {}) if decided.status == 200 else {}
    if execution.get("state") != "done":
        return None, f"the decision answered {decided.status} {decided.text()[:160]}"
    return execution.get("restriction_id"), "restricted by two people"


def lift(restriction_id: str) -> bool:
    carl, cora = Browser(), Browser()
    carl.sign_in("carl.compliance", fresh=True)
    cora.sign_in("cora.compliance", fresh=True)
    asked = carl.api("DELETE", f"/api/v1/oversight/restrictions/{restriction_id}?reason_code=correction")
    if asked.status != 201:
        return False
    decided = cora.api("POST", f"/api/v1/oversight/approvals/{asked.json().get('approval_id')}/decision",
                       {"decision": "approve"})
    return decided.status == 200 and decided.json().get("execution", {}).get("state") == "done"


def main() -> int:
    rob = Browser()
    rob.sign_in("rob.risk")
    shown = shown_routes(rob, CONTEXT)

    # 1 turn 1
    made, done = ask_and_follow(rob, QUESTION, shown=shown)
    if not check("turn 1: the slice question is answered", made is not None and done.get("status") == "answered",
                 json.dumps(done)[:200] if made else done.text()[:200]):
        return 1
    turn1, conversation_id, title = made["turn_id"], made["conversation_id"], made["title"]
    print(f"TURN1 {turn1}")
    check(f"the title is generated: '{title}'", title == f"Risk agent - Mandate M-EU-001 (EU) - {date_today()}")

    # 2 the follow-up (ASK-17, PRT-07) and the pin of the conversation (ASK-18)
    follow, done2 = ask_and_follow(rob, FOLLOW_UP, conversation_id, shown=shown)
    check("turn 2: a follow-up in the same conversation is answered (seq 2, same conversation, same title)",
          follow is not None and follow["conversation_id"] == conversation_id and follow["seq"] == 2
          and follow["title"] == title and done2.get("status") == "answered",
          json.dumps(done2)[:200] if follow else done2.text()[:200])
    if follow:
        print(f"TURN2 {follow['turn_id']}")
    pinned = rob.api("POST", "/api/v1/turns", body(FOLLOW_UP, conversation_id, context="eu-m002", shown=shown))
    check(f"a follow-up naming another context: {pinned.status} {pinned.json().get('error', {}).get('code')}",
          pinned.status == 409 and pinned.json()["error"]["code"] == "conversation_pinned")

    # 3 reopen (ASK-19 first half, WEB-16)
    read = rob.api("GET", f"/api/v1/turns/{turn1}")
    turn = read.json().get("turn", {}) if read.status == 200 else {}
    check("turn 1 reopened: content_state shown, the question and the answer of record, a receipt",
          turn.get("content_state") == "shown" and turn.get("question") == QUESTION
          and (turn.get("answer") or {}).get("text") and (turn.get("receipt") or {}).get("audit_ref"),
          read.text()[:200])
    cited = {c["fact_id"] for c in (turn.get("answer") or {}).get("citations", []) if c.get("verified")}
    subject = None
    for item in turn.get("evidence") or []:
        for fact in item["envelope"].get("facts") or []:
            if fact["fact_id"] in cited and (fact.get("subject") or {}).get("id") and subject is None:
                subject = {"class": fact["subject"]["class"], "id": fact["subject"]["id"]}

    # 4 feedback (ACL-12, PRT-11)
    comment = rob.api("PUT", f"/api/v1/turns/{turn1}/feedback",
                      {"rating": -1, "category": "should_not_see", "comment": "HISTCHECK-COMMENT"})
    check(f"feedback with a comment field: {comment.status}", comment.status == 422)
    rated = rob.api("PUT", f"/api/v1/turns/{turn1}/feedback", {"rating": -1, "category": "should_not_see"})
    check(f"feedback 'I should not see this': {rated.status} {rated.text()[:120]}",
          rated.status == 200 and rated.json().get("category") == "should_not_see")
    again = rob.api("GET", f"/api/v1/turns/{turn1}").json()
    check("the turn shows the person's feedback (rating and category only)",
          (again.get("feedback") or {}).get("category") == "should_not_see"
          and set(again.get("feedback") or {}) == {"rating", "category", "created_at"})

    # 5 the library
    pin = rob.api("PUT", f"/api/v1/library/pins/{turn1}")
    pins = rob.api("GET", "/api/v1/library/pins").json().get("items", [])
    check("pinned: the library lists turn 1 with the conversation's generated title",
          pin.status == 200 and any(p["turn_id"] == turn1 and p["title"] == title for p in pins))
    unpin = rob.api("DELETE", f"/api/v1/library/pins/{turn1}")
    check("unpinned", unpin.status == 200 and unpin.json().get("pinned") is False)

    # 6 History
    listed = rob.api("GET", "/api/v1/conversations").json().get("items", [])
    mine = next((c for c in listed if c["conversation_id"] == conversation_id), None)
    check("History lists the conversation with its generated title and two turns",
          mine is not None and mine["title"] == title and mine["turn_count"] == 2)
    rob.api("PATCH", f"/api/v1/conversations/{conversation_id}", {"archived": True})
    hidden = all(c["conversation_id"] != conversation_id for c in rob.api("GET", "/api/v1/conversations").json()["items"])
    archived = any(c["conversation_id"] == conversation_id
                   for c in rob.api("GET", "/api/v1/conversations?archived=true").json()["items"])
    restored = rob.api("PATCH", f"/api/v1/conversations/{conversation_id}", {"archived": False})
    check("archive hides it, 'Show archived' lists it, restore brings it back",
          hidden and archived and restored.status == 200 and restored.json()["archived"] is False)

    # 7 ACL-13
    clara = Browser()
    clara.sign_in("clara.client")
    suggestions = clara.api("GET", f"/api/v1/contexts/{CONTEXT}/suggestions").json().get("items", [])
    client_question = next((s["question"] for s in suggestions if s["agent"] == "client"), None)
    if check("clara.client has a suggested Client agent question in eu-m001", client_question is not None):
        created = clara.api("POST", "/api/v1/turns", body(client_question, shown=shown_routes(clara, CONTEXT)))
        made_c = created.json() if created.status == 201 else {}
        expected = f"Client agent - Mandate M-EU-001 (EU) - {date_today()}"
        check(f"ACL-13: the title of clara.client's conversation is '{made_c.get('title')}'",
              made_c.get("title") == expected and not any(n in made_c.get("title", "") for n in CLIENT_NAMES))
        if made_c:
            clara.stream(made_c["events_url"])
    clara.api("POST", "/api/v1/auth/logout")

    # 8 the restriction (branch 31)
    if subject is None:
        check("turn 1 cites a fact with a subject (needed for the restriction step)", False)
    else:
        restriction_id, what = two_people(subject)
        if restriction_id is None:
            xreport("ASK-19, WEB-16, ASK-17: a cited fact restricted by two compliance officers", False, what)
        else:
            xreport("ASK-19, WEB-16, ASK-17: a cited fact restricted by two compliance officers", True)
            after = rob.api("GET", f"/api/v1/turns/{turn1}").json().get("turn", {})
            check("ASK-19/WEB-16: turn 1 reopens as restricted_since: the question only, no answer, no evidence",
                  after.get("content_state") == "restricted_since" and after.get("question") == QUESTION
                  and after.get("answer") is None and after.get("evidence") == [])
            states = [rob.api("GET", f"/api/v1/turns/{t}").json().get("turn", {}).get("content_state")
                      for t in (turn1, follow["turn_id"] if follow else None) if t]
            print(f"SHOWN_BEFORE_3 {states.count('shown')}")
            third, done3 = ask_and_follow(rob, THIRD, conversation_id, shown=shown)
            check("ASK-17: a third question in the conversation is answered after the restriction",
                  third is not None and done3.get("status") == "answered")
            if third:
                print(f"TURN3 {third['turn_id']}")
            check("the restriction is lifted again by two people (the platform is left as found)", lift(restriction_id))
    rob.api("POST", "/api/v1/auth/logout")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
