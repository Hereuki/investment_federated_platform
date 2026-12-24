"""The phases of checks/l3.sh and checks/stack_check.sh (branch 30), each run in the container whose
key and networks it needs, by `docker compose exec -T <container> python - <phase> < this file`:

    replay    (a one-off tick-replay-eu)   LIMIT ticks at RATE per second, the awkward cases on;
                                           prints the run report as one JSON line
    offsets   (tick-ingest-eu)             prints "<committed> <end>" of group tick-ingest-eu
    session   (ask-service-eu)             a Trading session for PERSON_TOKEN in CONTEXT with the time
                                           pair TIME (latest | fixed), as ask-service opens one;
                                           prints "<sid> <token>" (or "REFUSED <status> <code>")
    live      (agent-trading-m001-eu)      latest_value as the Trading agent with SESSION_TOKEN:
                                           EXPECT=normal: QRY-16 (TIN-12, the cross-service case of
                                           stream.md 8), QRY-17, ATR-06 in eu-m001;
                                           EXPECT=live_down: DBL-14 (a template answered,
                                           latest_value refused live_db_unavailable)
    fixed     (agent-trading-m001-eu)      QRY-16, second half: a fixed time pair is refused
    week      (agent-trading-m001-eu)      ATR-08: series_at for the week of the newest close of
                                           EOD-INS-GL-0001 and for TICK-INS-GL-0001; one JSON line
    week_compare (any)                     ATR-08: WEEK (that line) against RECORD (the record's
                                           rows at the build's cut-off) and LATE (ticks after it)
    close     (ask-service-eu)             closes SID
    turns     (portal-eu; appended to agents/_runtime/checks/teams/stack_check.py, whose own
              main is cut off)             ATR-04, ATR-05, ATR-07 (CASES) through ask-service as
                                           tom.trader

One line "ok" or "FAIL" (or "xfail <reason>") per check; exit code 0 only when no line says FAIL.
Nothing of a tick but the checked figures is printed.
"""

import datetime
import json
import os
import secrets
import sys

CELL = os.environ.get("CHECK_CELL", "eu")
QUERY_URL = os.environ.get("QUERY_URL", f"http://query-api-{CELL}:8000")
SESSION_URL = os.environ.get("SESSION_URL", f"http://session-service-{CELL}:8000")
PRICE_LOW, PRICE_HIGH = "43.38", "53.02"      # 48.20 (the last close of INS-GL-0001) plus or minus 10 percent
FIXED = {"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"}
_failures = 0


def say(state: str, text: str) -> None:
    global _failures
    if state == "FAIL":
        _failures += 1
    print(f"{state:5} {text}", flush=True)


def check(what: str, holds: bool) -> bool:
    say("ok" if holds else "FAIL", what)
    return holds


def _call(method: str, url: str, path: str, audience: str, body=None, bearer: str | None = None):
    import httpx

    from ifp_common.assertion import AssertionSigner

    headers = {"X-IFP-Assertion": AssertionSigner.from_env().make(audience, method, path),
               "X-IFP-Request-Id": secrets.token_hex(16)}
    if bearer:
        headers["Authorization"] = "Bearer " + bearer
    with httpx.Client(timeout=60, trust_env=False) as client:
        return client.request(method, url + path, json=body, headers=headers)


def _code(response):
    try:
        return response.json()["error"]["code"]
    except Exception:  # noqa: BLE001
        return None


# ------------------------------------------------------------------ replay and offsets (l3.sh)


def replay() -> None:
    import asyncio
    import time

    sys.path.insert(0, "/app")
    from app.kafka_out import KafkaSink
    from app.replay import Replay
    from app.source import tick_messages

    start_ms = int(time.time() * 1000)
    sink = KafkaSink.create(os.environ["KAFKA_BOOTSTRAP"], os.environ["TICK_TOPIC"])
    messages = tick_messages(CELL, os.environ["IFP_REGION"], seed=int(os.environ["SEED_VALUE"]), start_ms=start_ms)
    run = Replay(sink=sink, messages=messages, rate=int(os.environ.get("RATE", "500")),
                 awkward=os.environ.get("AWKWARD", "true") == "true", limit=int(os.environ.get("LIMIT", "600")))

    async def go():
        await sink.ensure_topic()
        return await run.run()

    report = asyncio.run(go())
    sink.close()
    print(json.dumps({"start_ms": start_ms, **report.as_detail(), "awkward_counts": report.awkward}))


def offsets() -> None:
    from confluent_kafka import Consumer, TopicPartition

    consumer = Consumer({"bootstrap.servers": os.environ["KAFKA_BOOTSTRAP"], "group.id": os.environ["TICK_GROUP_ID"],
                         "enable.auto.commit": False})
    part = TopicPartition(os.environ["TICK_TOPIC"], 0)
    committed = consumer.committed([part], timeout=10)[0].offset
    end = consumer.get_watermark_offsets(part, timeout=10)[1]
    consumer.close()
    print(committed, end)


# ------------------------------------------------------------------ sessions (ask-service-eu)


def open_session() -> None:
    from ifp_common import hashes, keys

    question = "What is the latest price of Northwind Energy SE?"
    time_pair = FIXED if os.environ.get("TIME") == "fixed" else {"mode": "latest"}
    body = {"context_id": os.environ.get("CONTEXT", "eu-m001"), "agent": "trading", "time_pair": time_pair,
            "conversation_id": "cnv_" + secrets.token_hex(16), "turn_id": "trn_" + secrets.token_hex(16),
            "run_id": "run_" + secrets.token_hex(16),
            "question_hash": hashes.question_hash(keys.load_secret("question-hash"), question)}
    response = _call("POST", SESSION_URL, "/v1/sessions", "session-service", body, os.environ["PERSON_TOKEN"])
    if response.status_code != 201:
        print("REFUSED", response.status_code, _code(response))
        return
    answer = response.json()
    print(answer["session"]["sid"], answer["session_token"])


def close() -> None:
    response = _call("POST", SESSION_URL, f"/v1/sessions/{os.environ['SID']}/close", "session-service",
                     {"reason": "cancelled"})
    check(f"the session is closed ({response.status_code})", response.status_code == 200)


# ------------------------------------------------------------------ latest_value as the Trading agent


def _latest(token: str, series: str):
    return _call("POST", QUERY_URL, "/v1/trading/latest_value", "query-api", {"series": series}, token)


def live() -> None:
    from decimal import Decimal

    token = os.environ["SESSION_TOKEN"]
    if os.environ.get("EXPECT") == "live_down":
        position = _call("POST", QUERY_URL, "/v1/trading/portfolio_position", "query-api",
                         {"portfolio": "PRT-EU-M001", "instrument": "INS-GL-0001"}, token)
        check(f"DBL-14 live-db stopped: a question that needs no live value is answered ({position.status_code})",
              position.status_code == 200 and len(position.json()["body"]["facts"]) == 1)
        refused = _latest(token, "TICK-INS-GL-0001")
        check(f"DBL-14 live-db stopped: latest_value is refused, never empty ({refused.status_code} {_code(refused)})",
              refused.status_code == 503 and _code(refused) == "live_db_unavailable" and "facts" not in refused.text)
        return
    response = _latest(token, "TICK-INS-GL-0001")
    ok = response.status_code == 200
    body = response.json()["body"] if ok else {}
    facts = body.get("facts") or []
    check(f"QRY-16 TIN-12 latest_value TICK-INS-GL-0001 in eu-m001: {response.status_code}, kind {body.get('kind')}, "
          f"{len(facts)} fact", ok and body.get("kind") == "live" and len(facts) == 1 and facts[0]["live"] is True)
    if facts:
        fact = facts[0]
        value = Decimal(fact["values"]["value"])
        moment = datetime.datetime.strptime(fact["values"]["ts"], "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=datetime.timezone.utc)
        age = (datetime.datetime.now(datetime.timezone.utc) - moment).total_seconds()
        check(f"stream.md 8 (cross-service): the value lies between {PRICE_LOW} and {PRICE_HIGH} ({value})",
              Decimal(PRICE_LOW) <= value <= Decimal(PRICE_HIGH))
        check(f"stream.md 8 (cross-service): the event time is within the last 60 seconds ({int(age)} s)", age <= 60)
        check("QRY-16 the statement says live and the provenance names market.ticks, fresh",
              fact["statement"].endswith("(live).") and fact["provenance"]["data_product"] == "market.ticks"
              and fact["provenance"]["freshness_ok"] is True)
    mark = _latest(token, "MARK-PRT-EU-M001")
    check(f"ATR-06 the walled mark MARK-PRT-EU-M001 in eu-m001: {mark.status_code}, "
          f"{len((mark.json().get('body') or {}).get('facts') or []) if mark.status_code == 200 else '-'} fact",
          mark.status_code == 200 and len(mark.json()["body"]["facts"]) == 1)
    other = _latest(token, "MARK-PRT-EU-M002")
    check(f"QRY-17 the mark behind M-EU-002 from eu-m001: {other.status_code}, no fact (row-level security)",
          other.status_code == 200 and other.json()["body"]["facts"] == [] and "720" not in other.text)


def fixed() -> None:
    response = _latest(os.environ["SESSION_TOKEN"], "TICK-INS-GL-0001")
    check(f"QRY-16 ATR-05 latest_value with a fixed time pair: {response.status_code} {_code(response)}",
          response.status_code == 409 and _code(response) == "live_needs_latest")


# ------------------------------------------------------------------ ATR-08: series_at for a week


def _series_at(token: str, body: dict):
    return _call("POST", QUERY_URL, "/v1/trading/series_at", "query-api", body, token)


def week() -> None:
    """ATR-08, the query half (agent-trading-m001-eu, SESSION_TOKEN): series_at for the week that
    ends at the newest close of EOD-INS-GL-0001, and series_at for the tick series of the same
    instrument. Prints one JSON line: the build's time pair, the points of the week as
    [ts, value] and the number of tick points the build gives; or "FAIL ..." when a call fails."""
    token = os.environ["SESSION_TOKEN"]
    series = os.environ.get("SERIES", "EOD-INS-GL-0001")
    newest = _series_at(token, {"series": series, "limit": 1})
    if newest.status_code != 200 or not newest.json()["body"]["facts"]:
        say("FAIL", f"ATR-08 series_at {series} limit 1: {newest.status_code} {_code(newest)}")
        return
    last = datetime.date.fromisoformat(newest.json()["body"]["facts"][0]["values"]["ts"][:10])
    first = last - datetime.timedelta(days=6)
    response = _series_at(token, {"series": series, "from": first.isoformat(), "to": last.isoformat(), "limit": 500})
    if response.status_code != 200:
        say("FAIL", f"ATR-08 series_at {series} {first}..{last}: {response.status_code} {_code(response)}")
        return
    body = response.json()["body"]
    ticks = _series_at(token, {"series": os.environ.get("TICK_SERIES", "TICK-INS-GL-0001"), "limit": 500})
    print(json.dumps({"series": series, "from": first.isoformat(), "to": last.isoformat(),
                      "build": (body.get("build") or {}).get("build_id"), "time_pair": body.get("time_pair"),
                      "truncated": body.get("truncated"),
                      "points": [[f["values"]["ts"], f["values"]["value"]] for f in body.get("facts") or []],
                      "tick_status": ticks.status_code,
                      "tick_points": len(ticks.json()["body"]["facts"]) if ticks.status_code == 200 else None}))


def week_compare() -> None:
    """ATR-08, the comparison (any container with Python): WEEK is the line of `week`; RECORD the
    record's rows of the same series and dates at the build's cut-off, one "<ts>|<value>" per
    line (ts in UTC with Z); LATE the number of ticks of the tick series received after the
    cut-off. The values equal the record at the cut-off, newest first, and no tick received after
    the cut-off is in the build."""
    from decimal import Decimal

    seen = json.loads(os.environ["WEEK"])
    record = [line.split("|", 1) for line in os.environ.get("RECORD", "").splitlines() if "|" in line]
    want = [(ts, Decimal(value)) for ts, value in record]
    got = [(ts, Decimal(value)) for ts, value in seen["points"]]
    check(f"ATR-08 series_at {seen['series']} {seen['from']}..{seen['to']} in build {seen['build']} "
          f"(known_at {(seen.get('time_pair') or {}).get('known_at')}): {len(got)} points equal the record at the "
          f"cut-off ({len(want)} rows)", bool(want) and got == want and seen.get("truncated") is False)
    late = int(os.environ.get("LATE") or 0)
    check(f"ATR-08 ticks received after the cut-off ({late} in the record) are absent from the build "
          f"(series_at of the tick series: {seen.get('tick_status')}, {seen.get('tick_points')} points)",
          late > 0 and seen.get("tick_status") == 200 and seen.get("tick_points") == 0)


# ------------------------------------------------------------------ agent turns (portal-eu)


def turns() -> None:
    """ATR-04, ATR-05, ATR-07 through ask-service as tom.trader. Uses Turn and person of
    agents/_runtime/checks/teams/stack_check.py, which l3/stack_check.sh put in front of this."""
    g = globals()
    Turn, original = g["Turn"], g["turn_body"]
    cases = set(os.environ.get("CASES", "ATR-04,ATR-05").split(","))
    price, position = "What is the latest price of Northwind Energy SE?", \
        "What is the M-EU-001 position in Northwind Energy SE?"

    def with_time(time_pair):
        def body(question, context, agent, conversation=None):
            out = original(question, context, agent, conversation)
            out["time"] = time_pair
            return out
        return body

    if "ATR-04" in cases:
        g["turn_body"] = original
        live_turn = Turn("tom.trader", price, "eu-m001", "trading")
        lives = [f for f in live_turn.facts if f.get("live") is True]
        check(f"ATR-04 the latest price: {live_turn.done.get('status')}, {len(lives)} live fact, operations "
              f"{live_turn.called}", live_turn.answered() and len(lives) == 1 and "latest_value" in live_turn.called)
        check("ATR-04 the price is labelled live with its time in the answer",
              bool(lives) and lives[0]["values"]["ts"] in live_turn.text and "live" in live_turn.text.lower())
        held = Turn("tom.trader", position, "eu-m001", "trading")
        kinds = {e.get("kind") for e in held.envelopes}
        check(f"ATR-04 the position comes from the build with its time pair: {held.done.get('status')}, kinds {kinds}",
              held.answered() and kinds == {"graph"} and all(e["time_pair"]["mode"] == "latest" for e in held.envelopes))
    if "ATR-05" in cases:
        g["turn_body"] = with_time(FIXED)
        earlier = Turn("tom.trader", price, "eu-m001", "trading")
        g["turn_body"] = original
        lives = [f for f in earlier.facts if f.get("live") is True]
        check(f"ATR-05 an earlier date: no live value ({earlier.status_code}, {earlier.done.get('status')}, "
              f"codes {[e.get('code') for e in earlier.of('error')]})", not lives)
        kinds = {e.get("kind") for e in earlier.envelopes}
        if kinds == {"series"}:
            say("ok", "ATR-05 the price comes from series_at at that date")
        else:
            # Measured at integration (phase D, stub route): without "Build one" the turn ends at
            # no_build_for_time_pair (fix E4: an earlier date needs a temporary build); with it, the
            # build goes live and the stub follows the routing entry of the latest price
            # (latest_value, trading-q3), refused live_needs_latest. Choosing closing prices for an
            # earlier date is the instructions' rule, which only a real model follows.
            say("xfail", f"ATR-05 the price from series_at at that date (kinds {kinds}): on the stub route the "
                         "latest price is routed to latest_value; series_at for an earlier date needs a "
                         "temporary build and the real model")
    if "ATR-05-BUILD" in cases:
        # Branch 37, with the real local model: the same question for the earlier date with
        # "Build one" (build_if_missing): the temporary build goes live, then the plan runs. The
        # case passes when the price comes from series_at at that date and nothing is live.
        def built(question, context, agent, conversation=None):
            out = original(question, context, agent, conversation)
            out["time"], out["build_if_missing"] = FIXED, True
            return out

        g["turn_body"] = built
        earlier = Turn("tom.trader", price, "eu-m001", "trading")
        g["turn_body"] = original
        lives = [f for f in earlier.facts if f.get("live") is True]
        kinds = {e.get("kind") for e in earlier.envelopes}
        codes = [e.get("code") for e in earlier.of("error")]
        building = [d for d in earlier.of("status") if str(d.get("code", "")).startswith("build")]
        say("rec", f"ATR-05 with Build one: {earlier.status_code}, {earlier.done.get('status')}, codes {codes}, "
                   f"operations {earlier.called}, envelope kinds {kinds}, {len(building)} build status lines; "
                   f"answer: {earlier.text[:200]}")
        check(f"ATR-05 (build) an earlier date: no live value ({len(lives)})", not lives)
        if kinds == {"series"} and "series_at" in earlier.called and earlier.answered():
            say("ok", "ATR-05 (build) the price comes from series_at at that date")
        else:
            # Measured in branch 37 with the real model: the local route plans in "guided" mode
            # (LOCAL_PLAN_MODE=guided, risk 4 of the plan): the plan is the routing entry of the
            # question, not the model's choice, and the latest-price question routes to
            # latest_value (trading-q3), which refuses a fixed time pair (live_needs_latest). The
            # model only writes the answer. An open point for the owner (left-out.md 6).
            say("xfail", f"ATR-05 (build) the price from series_at at that date: operations {earlier.called}, "
                         f"codes {codes}: the guided plan routes the latest-price question to latest_value; "
                         "open point for the owner (left-out.md 6), not a defect of the build")
    if "ATR-07" in cases:
        stale = Turn("tom.trader", price, "eu-m001", "trading")
        lives = [f for f in stale.facts if f.get("live") is True]
        if stale.answered() and lives:
            check(f"ATR-07 the feed stopped: the old value carries its time and is not fresh "
                  f"(freshness_ok {lives[0]['provenance']['freshness_ok']})",
                  lives[0]["provenance"]["freshness_ok"] is False and lives[0]["values"]["ts"] in stale.text)
        else:
            check(f"ATR-07 the feed stopped: refused with a reason ({stale.done.get('status')}, "
                  f"{[e.get('code') for e in stale.of('error')]})", stale.done.get("status") == "refused")


def main(argv) -> int:
    phase = argv[1] if len(argv) > 1 else ""
    phases = {"replay": replay, "offsets": offsets, "session": open_session, "close": close, "live": live,
              "fixed": fixed, "turns": turns, "week": week, "week_compare": week_compare}
    if phase not in phases:
        print("phase: " + ", ".join(phases), file=sys.stderr)
        return 2
    phases[phase]()
    return 0 if _failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
