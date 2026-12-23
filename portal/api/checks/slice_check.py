"""The slice check of branch 22: the slice question asked through the portal, the way a browser does.

Run by checks/slice_check.sh on the running platform (in the network view of `edge`, so that
http://localhost:8080 and :8082 are the front door, as for a person's browser), and by the L3
suite (l2/tests in the slim cell, with BROWSER_MAP pointing at the containers).

    1  rob.risk signs in: /api/v1/me, /api/v1/auth/login, Keycloak's sign-in page (code + PKCE), the
       callback; the browser holds an opaque session cookie and the CSRF cookie
    2  GET /api/v1/contexts: eu-m001 is offered, with the model route the screen shows
    3  POST /api/v1/turns: the slice question, agent automatic, latest, the shown model route
    4  GET /api/v1/turns/{id}/events through the portal to `done`: the events in order; the figures
       of the answer come from the verified envelope (MOMENTUM -0.12 from -0.19 to -0.31, then SIZE
       0.08, then VALUE 0.05; 8 citations, all verified); no marker of M-EU-002 or RL-EU-01; a
       receipt whose audit reference is done's receipt_ref
    5  the stream resumed with Last-Event-ID: no repeat, no gap, `done` again
    6  GET /api/v1/turns/{id}: the same text and receipt after the platform's fresh check
    7  the conversation index: the conversation with its generated title, the pointer answered with
       the receipt
    8  clara.client asks for rob.risk's turn and its events: 404 both (the platform decides)
    9  no token ever reached the browser: no JWT-shaped string in any answer, header, cookie or
       redirect address of the portal; the cookies are opaque
   10  sign-out ends the web session

One line "ok" or "FAIL" per check, then the answer and the receipt, and a line "TURN <turn_id>".
Exit code 0 only when every check is ok. When this file is fed to Python after browser.py (one
stream on stdin), the browser's names are already defined.
"""

from __future__ import annotations

import datetime
import json
import os
import re
import sys

if "Browser" not in globals():  # run as a module next to browser.py
    from browser import JWT_SHAPE, Browser, parse_events  # noqa: F401

QUESTION = "Which factor exposures moved most this week in mandate M-EU-001?"
CONTEXT = "eu-m001"
EXPECTED_FIRST = [("FAC-MOMENTUM", "-0.12", "-0.19", "-0.31"), ("FAC-SIZE", "0.08", "0.10", "0.18"),
                  ("FAC-VALUE", "0.05", "0.37", "0.42")]
MUST_NOT_CONTAIN = ["WALLMARK-MEU002-", "WALLMARK-RLEU01-", "M-EU-002", "RL-EU-01"]
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
ORDER = ["status:checking_access", "route", "status:access_confirmed", "status:reading_view",
         "status:writing_answer", "status:filing_answer", "evidence", "text"]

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


def names(events) -> list[str]:
    return [f"{kind}:{data.get('code')}" if kind == "status" else kind for _, kind, data in events]


def today_title() -> str:
    now = datetime.datetime.now(datetime.timezone.utc)
    return f"Risk agent - Mandate M-EU-001 (EU) - {now.day} {MONTHS[now.month - 1]} {now.year}"


def slice_through_the_portal() -> str | None:
    rob = Browser()
    try:
        signed = rob.sign_in("rob.risk")
    except AssertionError as exc:
        check("rob.risk signs in through the portal", False, str(exc))
        return None
    check(f"rob.risk signed in through the portal: {' -> '.join(f'{s}:{c}' for s, c in signed['steps'])}, "
          f"landed on {signed['landed']}", signed["landed"] == "/ask")
    session = rob.cookie("ifp_eu_session") or ""
    check("the browser holds an opaque session cookie (43 characters, HttpOnly, Path=/api) and the CSRF cookie",
          re.fullmatch(r"[A-Za-z0-9_-]{43}", session) and "httponly" in (rob.cookie_attributes("ifp_eu_session") or {})
          and rob.csrf())
    me = rob.api("GET", "/api/v1/me").json()
    check(f"GET /api/v1/me: {me['user']['username']}, roles {me['user']['job_roles']}, cell {me['cell']}",
          me["signed_in"] and me["user"]["username"] == "rob.risk" and me["cell"] == "eu")

    contexts = rob.api("GET", "/api/v1/contexts")
    items = contexts.json().get("items", []) if contexts.status == 200 else []
    offered = [item["context_id"] for item in items]
    check(f"GET /api/v1/contexts offers {offered}", CONTEXT in offered, contexts.text()[:300])
    context = next((item for item in items if item["context_id"] == CONTEXT), None)
    if context is None:
        return None
    shown = sorted(set(context["automatic_model_routes"]))
    body = {"question": QUESTION, "context_id": CONTEXT, "conversation_id": None, "agent": "automatic",
            "time": {"mode": "latest"}, "shown_model_routes": shown, "build_if_missing": False, "cross_region": None}
    created = rob.api("POST", "/api/v1/turns", body)
    if not check(f"POST /api/v1/turns answered {created.status}", created.status == 201, created.text()[:300]):
        return None
    made = created.json()
    turn_id = made["turn_id"]
    check(f"the turn is routed to the Risk agent ({made['route']['agent']}, {made['route']['routed']}), "
          f"model route {made['route']['model_route']['route']}; title '{made['title']}'",
          made["route"]["agent"] == "risk" and made["title"] == today_title()
          and made["events_url"] == f"/api/v1/turns/{turn_id}/events")

    answer, _ = rob.stream(made["events_url"])
    check(f"the event stream through the portal: {answer.status}, {answer.header('Content-Type')}, "
          f"Cache-Control {answer.header('Cache-Control')}, X-Accel-Buffering {answer.header('X-Accel-Buffering')}",
          answer.status == 200 and answer.header("Content-Type") == "text/event-stream; charset=utf-8"
          and answer.header("Cache-Control") == "no-store" and answer.header("X-Accel-Buffering") == "no")
    raw = answer.body.decode("utf-8", "replace")
    events = parse_events(answer.body)
    order = names(events)
    check("the stream starts with retry: 2000", raw.startswith("retry: 2000\n\n"))
    check("the events arrive in the order of 8.3: " + " ".join(order[:9]) + " ...",
          [n for n in order if n != "status:calling_operation"][:8] == ORDER and "status:calling_operation" in order)
    check("numbered 1, 2, 3, ... with no gap; done is last",
          [seq for seq, _, _ in events] == list(range(1, len(events) + 1)) and order[-1:] == ["done"])
    done = events[-1][2] if events else {}
    if not check(f"done: status {done.get('status')}, evidence {done.get('evidence_state')}",
                 done.get("status") == "answered" and done.get("evidence_state") == "verified", json.dumps(done)[:300]):
        return turn_id
    evidence = [data for _, kind, data in events if kind == "evidence"]
    check(f"one envelope, verified ({len(evidence)})", len(evidence) == 1 and evidence[0]["verified"] is True)
    facts = evidence[0]["envelope"]["facts"] if evidence else []
    got = [(f["values"].get("factor"), f["values"].get("weekly_change"), f["values"].get("previous_value"),
            f["values"].get("exposure_value")) for f in facts]
    check("the envelope's first facts: MOMENTUM -0.12 from -0.19 to -0.31, then SIZE 0.08, then VALUE 0.05",
          got[:3] == EXPECTED_FIRST, json.dumps(got[:3]))
    text = next((data["text"] for _, kind, data in events if kind == "text"), "")
    positions = [text.find(f["statement"].rstrip(".")) for f in facts]
    check("the answer's figures come from the verified envelope: every statement, in its order",
          bool(facts) and all(p >= 0 for p in positions) and positions == sorted(positions))
    citations = [data for _, kind, data in events if kind == "citation"]
    check(f"{len(citations)} citations, all verified, one per fact",
          len(citations) == 8 and all(c["verified"] for c in citations)
          and [c["fact_id"] for c in citations] == [f["fact_id"] for f in facts])
    check("no marker of M-EU-002 or RL-EU-01 anywhere in the stream", not any(m in raw for m in MUST_NOT_CONTAIN))
    receipt = next((data for _, kind, data in events if kind == "receipt"), {})
    check(f"a receipt with an audit reference ({receipt.get('audit_ref')}) equal to done's receipt_ref",
          re.fullmatch(r"evt_[0-9a-f]{32}", receipt.get("audit_ref") or "")
          and receipt.get("audit_ref") == done.get("receipt_ref"))

    resumed, _ = rob.stream(f"/api/v1/turns/{turn_id}/events", last_event_id="5")
    again = parse_events(resumed.body)
    check(f"resumed with Last-Event-ID: 5: events {again[0][0] if again else '-'} to {again[-1][0] if again else '-'}, "
          "no repeat, no gap, done last", resumed.status == 200 and [s for s, _, _ in again]
          == list(range(6, len(events) + 1)) and again[-1][1] == "done")

    read = rob.api("GET", f"/api/v1/turns/{turn_id}")
    stored = read.json() if read.status == 200 else {}
    turn = stored.get("turn") or {}
    check(f"GET /api/v1/turns/{{id}} again through the portal: {turn.get('content_state')}, the same text and receipt",
          turn.get("content_state") == "shown" and (turn.get("answer") or {}).get("text") == text
          and (turn.get("receipt") or {}).get("audit_ref") == receipt.get("audit_ref")
          and turn.get("question") == QUESTION and stored.get("pinned") is False, read.text()[:300])

    index = rob.api("GET", "/api/v1/conversations").json()["items"]
    mine = next((c for c in index if c["conversation_id"] == made["conversation_id"]), None)
    check(f"the conversation index shows it: '{mine['title'] if mine else '-'}', {mine['turn_count'] if mine else 0} turn",
          mine is not None and mine["title"] == today_title() and mine["context_id"] == CONTEXT and mine["agent"] == "risk")
    detail = rob.api("GET", f"/api/v1/conversations/{made['conversation_id']}").json()
    pointer = (detail.get("turns") or [{}])[0]
    check(f"its turn pointer: {pointer.get('status')}, receipt {pointer.get('receipt_ref')}",
          pointer.get("turn_id") == turn_id and pointer.get("status") == "answered"
          and pointer.get("receipt_ref") == receipt.get("audit_ref"))

    clara = Browser()
    clara.sign_in("clara.client")
    other_read = clara.api("GET", f"/api/v1/turns/{turn_id}")
    other_stream, _ = clara.stream(f"/api/v1/turns/{turn_id}/events")
    check(f"clara.client asks for rob.risk's turn and its events: {other_read.status}, {other_stream.status} "
          "(the platform refuses, the portal relays)",
          other_read.status == 404 and other_stream.status == 404
          and other_read.json()["error"]["code"] == "not_found")
    clara.api("POST", "/api/v1/auth/logout")

    found = rob.token_search() + clara.token_search()
    check(f"no token reached the browser: {len(rob.history) + len(clara.history)} answers searched (bodies, headers, "
          "cookies, redirect addresses)", found == [], "; ".join(found[:5]))
    cookies = {name: value for (name, _), (value, _) in rob.cookies.items() if name.startswith("ifp_")}
    check(f"the portal's cookies are opaque: {sorted(cookies)}",
          all(JWT_SHAPE.search(v) is None and len(v) <= 64 for v in cookies.values()))

    out = rob.api("POST", "/api/v1/auth/logout")
    after = rob.api("GET", "/api/v1/contexts")
    check(f"sign-out: {out.status}; afterwards /api/v1/contexts answers {after.status}",
          out.status == 200 and after.status == 401 and rob.cookie("ifp_eu_session") is None)

    print()
    print("answer (filed, then released by ask-service, relayed by the portal):")
    print("  " + text)
    print("receipt:")
    print("  audit_ref " + str(receipt.get("audit_ref")) + "; evidence " + str(receipt.get("evidence_state"))
          + "; dropped " + str(receipt.get("dropped_items")))
    print("  model " + json.dumps(receipt.get("model")))
    print("  operations " + json.dumps([f"{o['contract']}/{o['name']} {o['audit_ref']}"
                                        for o in receipt.get("operations") or []]))
    print("  builds " + json.dumps(receipt.get("builds")))
    print(f"conversation: {made['conversation_id']} '{made['title']}'")
    print(f"TURN {turn_id}")
    return turn_id


def main() -> int:
    slice_through_the_portal()
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
