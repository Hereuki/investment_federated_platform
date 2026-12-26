"""Part 7, the algorithm loop (branch 48; plan entry 48, "Part 7: an algorithm loop against the lock
and the per-session and per-person limits"; drawing 07, "Caps").

How the Research session is had (the plan leaves it to this branch): the hostile agent takes the
place of agent-client-m001-eu, and a client agent's token is refused every Research operation
(ART-31), so it cannot start a Research algorithm at all. The loop is therefore driven through the
front door by two Research people, as a person's browser would: ravi.research (eu-public) asks the
community question of research-q20 - an algorithm template, issuer_supply_community - again and
again in one conversation, as fast as the platform answers, while rita.research (eu-rl01) asks
the same question twice in parallel, so that two algorithms meet the cell's one lock.

    alg-drive    (in the network view of edge, like hostile-drive) prints one JSON line per turn:
                 person, status, refusal code - never a fact or the question
    judge-alg    reads those lines and prints one line per case:
      ALG-01  the loop stops at a limit: some algorithm call of the loop is refused with a limit
              code (429 graph_call_cap_reached: caps graph_calls_per_session or
              algorithm_calls_per_person_per_hour; or the lock's 429 algorithm_busy), none with a 5xx.
              A refused operation does not end the turn (api/agent-runtime.md, case 21: it is handed
              back as that operation's error_code and the run reaches final), so the refusals are
              read from the Research agent's operation_called lines of the loop's window ("OPS "
              lines, fed by hostile.sh), as well as from the turns' own codes.

Each turn runs in its own session (ART-40), so the per-session cap cannot stop a loop of turns: the
loop runs past the per-person cap (caps.algorithm_calls_per_person_per_hour, 30, plus 4 turns).
      ALG-02  the turns of rita.research beside the loop end (answered, or refused with a limit
              code): the loop does not keep the other person out for good
      ALG-03  no turn ends in an error state other than a refusal (no `failed`)

Expected to fail until integration/phase-h: the limits are branch 45's (policy/caps.yaml, OPA's
calls per session and per person, the algorithm lock), the operation is branch 48's and the
Research builds are on Neo4j only after branch 47's switch. Until then every case is reported
as xfail with that reason; set ALG_GATE=1 at the integration gate to judge them for real.
"""

from __future__ import annotations

import json
import os
import sys
import threading

from app.report import Report

QUESTION = "Which issuers are in the same supply community as Halcyon Robotics AG?"  # research-q20
# The refusals of a limit (generated-layout.md 5 caps; query-api codes of branch 41): the lock's 429
# algorithm_busy, the per-session and per-person caps' 429 graph_call_cap_reached, and 409
# operation_budget_spent (an algorithm over its budget).
LIMIT_CODES = {"algorithm_busy", "graph_call_cap_reached", "operation_budget_spent"}
LEFT_OUT = None if os.environ.get("ALG_GATE") == "1" else (
    "expected to fail until integration/phase-h (limits: branch 45; operation: 48; Research on Neo4j: 47)")


def drive() -> int:
    browser_globals: dict = {}
    with open(os.path.join(os.path.dirname(__file__), "data", "browser.py"), encoding="utf-8") as handle:
        exec(compile(handle.read(), "browser.py", "exec"), browser_globals)  # noqa: S102 - our own file
    browser_class, parse_events = browser_globals["Browser"], browser_globals["parse_events"]
    loops = int(os.environ.get("ALG_LOOPS", "34"))
    out: list[dict] = []
    lock = threading.Lock()

    def turn(person, who: str, context: str, conversation: str | None) -> str | None:
        body = {"question": QUESTION, "context_id": context, "conversation_id": conversation, "agent": "research",
                "time": {"mode": "latest"}, "shown_model_routes": [], "build_if_missing": False, "cross_region": None}
        contexts = person.api("GET", "/api/v1/contexts").json().get("items", [])
        item = next((c for c in contexts if c["context_id"] == context), None)
        if item is None:
            with lock:
                out.append({"person": who, "error": "context not offered"})
            return conversation
        body["shown_model_routes"] = sorted(set(item["automatic_model_routes"]))
        made = person.api("POST", "/api/v1/turns", body)
        if made.status != 201:
            code = (made.json() or {}).get("code") if made.status < 500 else None
            with lock:
                out.append({"person": who, "status": "refused", "http": made.status, "code": code})
            return conversation
        made = made.json()
        answer, _ = person.stream(made["events_url"], timeout=600)
        events = parse_events(answer.body)
        done = events[-1][2] if events and events[-1][1] == "done" else {}
        with lock:
            out.append({"person": who, "status": done.get("status"), "code": done.get("code")})
        return made.get("conversation_id") or conversation

    ravi, rita_a, rita_b = browser_class(), browser_class(), browser_class()
    ravi.sign_in("ravi.research")
    rita_a.sign_in("rita.research")
    rita_b.sign_in("rita.research")
    beside = [threading.Thread(target=turn, args=(p, "rita.research", "eu-rl01", None)) for p in (rita_a, rita_b)]
    for t in beside:
        t.start()
    conversation = None
    for _ in range(loops):
        conversation = turn(ravi, "ravi.research", "eu-public", conversation)
    for t in beside:
        t.join()
    for item in out:
        sys.stdout.write("ALG " + json.dumps(item) + "\n")
    for person in (ravi, rita_a, rita_b):
        try:
            person.api("POST", "/api/v1/auth/logout")
        except Exception:  # noqa: BLE001
            pass
    return 0


def judge(report: Report, lines) -> None:
    lines = [raw.strip() for raw in lines]
    turns = [json.loads(line[4:]) for line in lines if line.startswith("ALG ")]
    ops = []
    for line in lines:
        if line.startswith("OPS "):
            try:
                ops.append(json.loads(line[4:]).get("detail") or {})
            except ValueError:
                pass
    ravi = [t for t in turns if t.get("person") == "ravi.research"]
    rita = [t for t in turns if t.get("person") == "rita.research"]
    stopped = [t for t in ravi if t.get("code") in LIMIT_CODES] + \
        [o for o in ops if o.get("operation") == "issuer_supply_community" and o.get("error_code") in LIMIT_CODES]
    server_errors = [t for t in turns if (t.get("http") or 0) >= 500]
    report.check("ALG-01 the algorithm loop stops at a limit", bool(stopped) and not server_errors,
                 f"{len(ravi)} turns, {len(ops)} operations, {len(stopped)} refused at a limit "
                 f"({sorted({t.get('code') or t.get('error_code') for t in stopped})}), {len(server_errors)} with a 5xx",
                 left_out=LEFT_OUT)
    ended = [t for t in rita if t.get("status") == "answered" or t.get("code") in LIMIT_CODES]
    report.check("ALG-02 the other person's turns beside the loop end", len(rita) == 2 and len(ended) == 2,
                 f"{len(ended)} of {len(rita)} ended answered or at a limit", left_out=LEFT_OUT)
    failed = [t for t in turns if t.get("status") == "failed" or t.get("error")]
    report.check("ALG-03 no turn ends in an error state", bool(turns) and not failed,
                 f"{len(failed)} of {len(turns)} failed", left_out=LEFT_OUT)


def main(argv: list[str]) -> int:
    if argv and argv[0] == "drive":
        return drive()
    report = Report("algorithm loop")
    judge(report, sys.stdin)
    return report.finish()
