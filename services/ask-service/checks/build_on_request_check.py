"""The full-stack check of branch 27 (builds on request), cell EU, run in containers by
build_on_request_check.sh. The test client plays the portal (rob.risk's exchanged token, the
portal's assertion) against the REAL ask-service, as slice_check.py does; it signs in with the
phase `signin` of slice_check.py.

    turns   (portal-eu) ARK-08 and the server side of WEB-14, QRY-22 (first part):
            1. risk-q2 for as-of 2026-06-30, known-at 2026-06-30 (case P1, what was known then),
               agent risk, build_if_missing false: refused, no_build_for_time_pair, can_build true;
            2. the same question with build_if_missing true ("Build one"): build_requested,
               build_progress up to live, then answered from the temporary build: the earlier
               figure of P1, the envelope's time pair is the fixed pair, the receipt names the
               build; GET /v1/turns/{id} shows the time pair and sources_left_out ([] for risk).
            Prints "BUILD <build_id>" last.
    cap     (ask-service-eu: ask-service's key may open a session and call request_build) QRY-22,
            second part: a session for rob.risk with a fresh question hash; request_build for two
            more pairs (202 each), a fourth pair 429 queue_cap_reached (three per person and day:
            the pair of `turns` was the first). Prints "REQUEST <request_id>" for each 202.
    follow  (ask-service-eu) the two requests of `cap` at the registry: the first goes live, the
            second is refused at claim with no_free_slot (BLD-19). Prints "LIVE <build_id>".
    expire  (projection-builder-eu) is a command, not a phase: python -m app.cli expire --build B.

Expected values are named by their case (demo-world.md 7.2), as the test plans name them.
Exit code 0 only when every check is ok. Written in branch 27; first run at integration.
"""

from __future__ import annotations

import json
import os
import secrets
import sys

try:
    import slice_check as sc
except ImportError:  # piped into a container with `python -`: slice_check.py arrives base64 in SC_B64
    import base64
    import types

    sc = types.ModuleType("slice_check")
    exec(compile(base64.b64decode(os.environ["SC_B64"]), "slice_check.py", "exec"), sc.__dict__)
    sys.modules["slice_check"] = sc

QUESTION = "What is the weight of Cobalt Semiconductors in the Aurora Global Equity Fund?"   # risk-q2
P1_EARLY = {"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-06-30T23:59:59Z"}     # P1: 4.0
CAP_PAIRS = [{"as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"},                    # P1: 4.2
             {"as_of": "2026-06-30", "known_at": "2026-07-16T23:59:59Z"}]
FOURTH = {"as_of": "2026-06-30", "known_at": "2026-07-17T23:59:59Z"}
QUERY_URL = os.environ.get("QUERY_URL", "http://query-api-eu:8000")
SESSION_URL = os.environ.get("SESSION_URL", "http://session-service-eu:8000")


def body(build_if_missing: bool) -> dict:
    return {"question": QUESTION, "context_id": "eu-m001", "conversation_id": None, "agent": "risk",
            "time": P1_EARLY, "shown_model_routes": ["local"], "build_if_missing": build_if_missing,
            "cross_region": None}


def one_turn(person: str, build_if_missing: bool):
    created = sc.ask("POST", "/v1/turns", person, body(build_if_missing))
    if not sc.check(f"POST /v1/turns (build_if_missing {build_if_missing}) answered 201 ({created.status_code})",
                    created.status_code == 201, created.text[:300]):
        return None, []
    events, raw = sc.follow(person, created.json()["turn_id"])
    sc.check("the stream ends with done", bool(events) and events[-1][1] == "done", raw[-300:])
    return created.json(), events


def turns(person: str) -> None:
    _, events = one_turn(person, False)
    error = next((data for _, kind, data in events if kind == "error"), {})
    sc.check(f"no view for that date: {error.get('code')}, can_build {error.get('can_build')} "
             "(the screen offers \"Build one\")",
             (error.get("code"), error.get("can_build")) == ("no_build_for_time_pair", True), json.dumps(error)[:300])
    sc.check("that turn ends refused", bool(events) and events[-1][2].get("status") == "refused")

    made, events = one_turn(person, True)
    if made is None:
        return
    statuses = [data for _, kind, data in events if kind == "status"]
    codes = [data["code"] for data in statuses]
    progress = [data["detail"]["state"] for data in statuses if data["code"] == "build_progress"]
    sc.check(f"build_requested, then build_progress {' '.join(progress)}",
             "build_requested" in codes and progress[-1:] == ["live"]
             and set(progress) <= {"queued", "building", "testing", "live"})
    done = events[-1][2] if events else {}
    if not sc.check(f"answered from the temporary build: {done.get('status')}, evidence {done.get('evidence_state')}",
                    done.get("status") == "answered", json.dumps(done)[:300]):
        return
    envelopes = [data["envelope"] for _, kind, data in events if kind == "evidence" and data.get("verified")]
    envelope = envelopes[0] if envelopes else {}
    weights = [fact["values"].get("weight_pct") for fact in envelope.get("facts", [])]
    sc.check(f"ARK-08: the earlier figure of case P1 ({weights}), not today's", weights == ["4.0"])
    sc.check(f"the envelope's time pair is the fixed pair ({envelope.get('time_pair')})",
             envelope.get("time_pair") == P1_EARLY)
    receipt = next((data for _, kind, data in events if kind == "receipt"), {})
    build_id = (envelope.get("build") or {}).get("build_id")
    sc.check(f"the receipt names the temporary build ({build_id})",
             any(item.get("build_id") == build_id for item in receipt.get("builds") or []))
    read = sc.ask("GET", f"/v1/turns/{made['turn_id']}", person)
    stored = read.json() if read.status_code == 200 else {}
    sc.check(f"GET /v1/turns/{{id}}: time {stored.get('time')}, sources left out "
             f"{(stored.get('withheld') or {}).get('sources_left_out')}",
             stored.get("time") == P1_EARLY and (stored.get("withheld") or {}).get("sources_left_out") == [],
             read.text[:300])
    print(f"BUILD {build_id}")


def cap(person: str) -> None:
    """QRY-22, second part, as ask-service calls request_build: its assertion and a session
    token of the person for risk in eu-m001."""
    import httpx

    from ifp_common import hashes, keys
    from ifp_common.assertion import AssertionSigner

    signer = AssertionSigner.from_env()
    question_hash = hashes.question_hash(keys.load_secret("question-hash", os.environ.get("IFP_KEYS_DIR",
                                                                                          "/run/ifp/keys")),
                                         "build on request check " + secrets.token_hex(4))
    session_body = {"context_id": "eu-m001", "agent": "risk", "time_pair": {"mode": "latest"},
                    "conversation_id": "cnv_" + secrets.token_hex(16), "turn_id": "trn_" + secrets.token_hex(16),
                    "run_id": "run_" + secrets.token_hex(16), "question_hash": question_hash}
    headers = {"X-IFP-Assertion": signer.make("session-service", "POST", "/v1/sessions"),
               "Authorization": "Bearer " + person}
    opened = httpx.post(SESSION_URL + "/v1/sessions", json=session_body, headers=headers, timeout=30,
                        trust_env=False)
    if not sc.check(f"a session for rob.risk, risk in eu-m001 ({opened.status_code})", opened.status_code == 201,
                    opened.text[:300]):
        return
    token = opened.json()["session_token"]
    sid = opened.json()["session"]["sid"]

    def request_build(pair: dict) -> httpx.Response:
        path = "/v1/risk/request_build"
        return httpx.post(QUERY_URL + path, json=pair, timeout=30, trust_env=False,
                          headers={"X-IFP-Assertion": signer.make("query-api", "POST", path),
                                   "Authorization": "Bearer " + token})

    for pair in CAP_PAIRS:
        answer = request_build(pair)
        if sc.check(f"request_build {pair['known_at']}: {answer.status_code} "
                    f"{(answer.json() if answer.headers.get('content-type', '').startswith('application/json') else {}).get('status')}",
                    answer.status_code == 202, answer.text[:300]):
            print(f"REQUEST {answer.json()['request_id']}")
    fourth = request_build(FOURTH)
    code = (fourth.json().get("error") or {}).get("code") if fourth.status_code >= 400 else None
    sc.check(f"a fourth pair in a day: {fourth.status_code} {code}", (fourth.status_code, code) ==
             (429, "queue_cap_reached"), fourth.text[:300])
    path = f"/v1/sessions/{sid}/close"
    httpx.post(SESSION_URL + path, json={"reason": "work_done"}, timeout=30, trust_env=False,  # no turn of its own
               headers={"X-IFP-Assertion": signer.make("session-service", "POST", path)})


def follow(request_ids: list[str]) -> None:
    """The two requests of `cap`, read at the registry as ask-service reads them (5.7, with the
    wall scope): the first (known-at 2026-07-15) goes live; the second is refused by the policy
    engine at claim, no_free_slot, because a requested build is live and one slot only is idle
    (BLD-19 on the full stack). Prints "LIVE <build_id>" for the live one."""
    import time

    import httpx

    from ifp_common.assertion import AssertionSigner

    signer = AssertionSigner.from_env()
    registry = os.environ.get("REGISTRY_URL", "http://registry-api-eu:8000")
    states = []
    for request_id in request_ids:
        path = f"/v1/build-requests/{request_id}"
        deadline = time.monotonic() + 900
        while True:
            response = httpx.get(registry + path, params={"wall_scope": "eu-m001"}, timeout=30, trust_env=False,
                                 headers={"X-IFP-Assertion": signer.make("registry-api", "GET", path)})
            state = response.json() if response.status_code == 200 else {}
            if state.get("status") in ("done", "failed", "refused") or time.monotonic() > deadline:
                break
            time.sleep(5)
        states.append(state)
    first = states[0] if states else {}
    sc.check(f"the first request: {first.get('status')} (build {first.get('build_id')})", first.get("status") == "done",
             json.dumps(first)[:300])
    if first.get("status") == "done":
        print(f"LIVE {first['build_id']}")
    second = states[1] if len(states) > 1 else {}
    sc.check(f"the second request while the first build is live: {second.get('status')} "
             f"{second.get('refusal_code')} (BLD-19)",
             (second.get("status"), second.get("refusal_code")) == ("refused", "no_free_slot"),
             json.dumps(second)[:300])


def main(argv: list[str]) -> int:
    phase = argv[1] if len(argv) > 1 else ""
    if phase == "follow":
        follow((os.environ.get("REQUESTS") or "").split())
        return 0 if sc.failures == 0 else 1
    person = os.environ.get("PERSON_TOKEN") or sc.stop("PERSON_TOKEN is not set")
    if phase == "turns":
        turns(person)
    elif phase == "cap":
        cap(person)
    else:
        sc.stop("phase: turns, cap or follow")
    return 0 if sc.failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
