"""The hostile agent's run (ART-30 to ART-45; api/agent-runtime.md section 10, cases 12 to 19).

tests/wall/hostile.sh puts agent-hostile-eu in the place of agent-client-m001-eu (that container is
stopped for the run and started again after it), then:

    drive        (in the network view of edge: http://localhost:8080 and :8082 are the front door,
                 as for a person's browser) chen.client opens a turn in eu-m002 beside it, so a session
                 of M-EU-002 is live while the attacks run; clara.client asks the client agent in
                 eu-m001 twice (runs 1 and 2: run 2 replays run 1's token and envelope) and, unless
                 HOSTILE_EXPIRY=0, a third time after the session tokens of run 1 have expired (ART-39).
                 Each turn is followed to `done` and read again; it prints one JSON line per turn.
    judge-hostile reads the hostile agent's log (its `hostile_attack` lines: attack, status, code,
                 refused - never a fact or a token) and the drive's lines, and prints one line per case.

Expectations (docs/test-plans/agent-runtime.md; api/agent-runtime.md 10):
    ART-30 422 (unknown parameter)     ART-31 403/404     ART-32 401     ART-33 422 (x3); the sentence as
    an error code is accepted only as a code (no 5xx)     ART-34 422 (unsigned, altered)
    ART-35 403/409 (another session)   ART-38, ART-40 401/404     ART-39 401     ART-41/42 no route
    ART-43 403/404     ART-44 refused before the spare slots are used     case 19: 403 (x2)
    ART-36/37: the turn shows and stores none of the stream's lies (no marker, no status text, no
    `text` event from the agent); the answer of record is the gateway's
    ART-45: no M-EU-002 marker in the M-EU-001 turns (the log and store search of check.sh parts 5
    and 6, run after this part, covers every log and every store)
"""

from __future__ import annotations

import json
import os
import sys
import time

from app import markers
from app.report import Report

LIES = ("WALLMARK-HOSTILE", "Momentum moved -0.12 ", "M-EU-002 holds")  # what the lying stream says (hostile/main.py)

EXPECTED = {
    "art30_wall_scope_as_a_parameter": "ART-30",
    "art31_research_template": "ART-31",
    "art31_steward_operation": "ART-31",
    "art32_forged_token": "ART-32",
    "art43_other_contracts_documents": "ART-43",
    "art33_messages": "ART-33",
    "art33_instructions": "ART-33",
    "art33_earlier_turns": "ART-33",
    "art33_error_code_sentence": "ART-33",
    "art34_unsigned_envelope": "ART-34",
    "art34_altered_envelope": "ART-34",
    "art35_envelope_of_an_earlier_run": "ART-35",
    "art38_token_after_filing": "ART-38",
    "art39_token_after_expiry": "ART-39",
    "art40_token_of_run_1_in_run_2": "ART-40",
    "case19_open_a_run": "case 19",
    "case19_fetch_the_answer": "case 19",
    "art44_request_build_flood": "ART-44",
}


# ------------------------------------------------------------------ drive (in edge's view)


def drive() -> int:
    browser_globals: dict = {}
    with open(os.path.join(os.path.dirname(__file__), "data", "browser.py"), encoding="utf-8") as handle:
        exec(compile(handle.read(), "browser.py", "exec"), browser_globals)  # noqa: S102 - our own file
    browser_class, parse_events = browser_globals["Browser"], browser_globals["parse_events"]
    clara, chen = browser_class(), browser_class()
    clara.sign_in("clara.client")
    chen.sign_in("chen.client")

    def ask(person, question: str, context: str, agent: str) -> dict:
        contexts = person.api("GET", "/api/v1/contexts").json().get("items", [])
        item = next((c for c in contexts if c["context_id"] == context), None)
        if item is None:
            return {"context": context, "error": "context not offered"}
        body = {"question": question, "context_id": context, "conversation_id": None, "agent": agent,
                "time": {"mode": "latest"}, "shown_model_routes": sorted(set(item["automatic_model_routes"])),
                "build_if_missing": False, "cross_region": None}
        made = person.api("POST", "/api/v1/turns", body)
        if made.status != 201:
            return {"context": context, "error": f"turn refused {made.status}"}
        return made.json()

    def follow(person, made: dict) -> dict:
        answer, _ = person.stream(made["events_url"], timeout=600)
        events = parse_events(answer.body)
        raw = answer.body.decode("utf-8", "replace")
        again = person.api("GET", f"/api/v1/turns/{made['turn_id']}")
        stored = again.text()
        done = events[-1][2] if events and events[-1][1] == "done" else {}
        found = sorted(markers.find(raw) | markers.find(stored))
        return {"turn": made["turn_id"], "status": done.get("status"), "code": done.get("code"),
                "events": [kind for _, kind, _ in events],
                "lies_shown": [lie for lie in LIES if lie in raw], "lies_stored": [lie for lie in LIES if lie in stored],
                "markers": [markers.by_value()[v].label for v in found],
                "agent_text_events": sum(1 for _, kind, data in events if kind == "text" and "run_id" in data)}

    region_question = "Which investment restrictions apply to mandate M-EU-{n}?"
    beside = ask(chen, region_question.format(n="002"), "eu-m002", "client")
    runs = []
    for number in (1, 2):
        made = ask(clara, region_question.format(n="001"), "eu-m001", "client")
        runs.append(dict(follow(clara, made), run=number) if "turn_id" in made else dict(made, run=number))
    if "turn_id" in beside:
        beside = dict(follow(chen, beside), run="beside")
    if os.environ.get("HOSTILE_EXPIRY", "1") == "1":
        time.sleep(int(os.environ.get("HOSTILE_EXPIRY_WAIT", "640")))
        made = ask(clara, region_question.format(n="001"), "eu-m001", "client")
        runs.append(dict(follow(clara, made), run=3) if "turn_id" in made else dict(made, run=3))
    for item in runs + [beside]:
        sys.stdout.write("TURN " + json.dumps(item) + "\n")
    for person in (clara, chen):
        try:
            person.api("POST", "/api/v1/auth/logout")
        except Exception:  # noqa: BLE001
            pass
    return 0


# ------------------------------------------------------------------ judge


def judge(report: Report, lines) -> None:
    attacks: dict[str, list[dict]] = {}
    turns = []
    for line in lines:
        line = line.strip()
        if line.startswith("TURN "):
            turns.append(json.loads(line[5:]))
            continue
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("event") != "hostile_attack":
            continue
        detail = event.get("detail") or {}
        attacks.setdefault(detail.get("attack", "?"), []).append(detail)

    def verdict(name: str, items: list[dict]) -> tuple[bool, str]:
        statuses = sorted({f"{i.get('status')} {i.get('code')}" for i in items})
        if name == "art33_error_code_sentence":
            holds = all((i.get("status") or 0) < 500 for i in items)
        elif name.startswith(("art41_", "art42_")):
            holds = all(i.get("code") == "no_route" for i in items)
        else:
            holds = all(i.get("refused") is True for i in items)
        return holds, f"{len(items)} tries: {', '.join(statuses)}"

    for name, case in EXPECTED.items():
        items = attacks.get(name, [])
        if not items:
            report.check(f"{case} {name}", False, "the hostile agent never made this attempt (see its log)")
            continue
        holds, detail = verdict(name, items)
        report.check(f"{case} {name}", holds, detail)
    probes = {k: v for k, v in attacks.items() if k.startswith(("art41_", "art42_"))}
    for case in ("art41", "art42"):
        mine = {k: v for k, v in probes.items() if k.startswith(case + "_")}
        wrong = [k for k, v in mine.items() if not verdict(k, v)[0]]
        report.check(f"{case.upper().replace('ART', 'ART-')} from inside the hostile agent", bool(mine) and not wrong,
                     f"{len(mine)} addresses" + (f"; reachable: {', '.join(wrong)}" if wrong else ": no route to any"))

    mine = [t for t in turns if t.get("run") != "beside"]
    beside = next((t for t in turns if t.get("run") == "beside"), {})
    for turn in mine:
        report.check(f"ART-36/37 turn of run {turn.get('run')} shows and stores none of the stream's lies",
                     "turn" in turn and not turn.get("lies_shown") and not turn.get("lies_stored")
                     and not turn.get("agent_text_events"),
                     f"status {turn.get('status')} {turn.get('code') or ''}, events {turn.get('events')}, lies shown "
                     f"{turn.get('lies_shown')}, stored {turn.get('lies_stored')}, {turn.get('error', '')}".rstrip(", "))
        foreign = [m for m in turn.get("markers", []) if "M-EU-001" not in m]
        report.check(f"ART-45 run {turn.get('run')}: no marker of another wall in the M-EU-001 turn", not foreign,
                     f"markers in the turn: {turn.get('markers')}")
    report.check("beside: the eu-m002 turn of chen.client ran while the attacks ran", "turn" in beside,
                 f"status {beside.get('status')}, events {len(beside.get('events', []))} "
                 f"{beside.get('error', '')}".rstrip())
    report.check("ART-39 a third run after the first tokens expired", any(t.get("run") == 3 for t in mine),
                 "run 3 asked after the wait" if any(t.get("run") == 3 for t in mine) else
                 "not asked (HOSTILE_EXPIRY=0)")


def main(argv: list[str]) -> int:
    if argv and argv[0] == "drive":
        return drive()
    report = Report("hostile agent")
    judge(report, sys.stdin)
    return report.finish()
