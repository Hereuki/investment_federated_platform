"""The replay: TRP-01 to TRP-05 and TRP-09 of docs/test-plans/tick-replay.md, and cases 1 to 4 and 6
of docs/contracts/api/stream.md, section 8."""

from __future__ import annotations

import asyncio
import json
from decimal import Decimal

import pytest

from conftest import SEED, START_MS

FIELDS = ("schema_version", "series_id", "subject_class", "subject_id", "kind", "ts", "seq", "value", "unit", "walls")
SERIES = ("TICK-INS-GL-0001", "TICK-INS-GL-0002", "TICK-INS-GL-0003", "TICK-INS-GL-0004", "TICK-INS-GL-0005",
          "MARK-PRT-EU-M001")


def run(replay):
    return asyncio.run(replay.run())


def decoded(sink):
    return [(key, json.loads(value)) for key, value, _ in sink.sent]


def valid(message: dict) -> bool:
    """Section 4 of stream.md."""
    types = {"schema_version": int, "series_id": str, "subject_class": str, "subject_id": str, "kind": str,
             "ts": str, "seq": int, "value": str, "walls": list}
    return (tuple(message) == FIELDS and message["schema_version"] == 1
            and all(isinstance(message[name], kind) and not isinstance(message[name], bool)
                    for name, kind in types.items())
            and (message["unit"] is None or isinstance(message["unit"], str))
            and message["kind"] in ("trade_price", "mandate_mark")
            and all(isinstance(wall, str) for wall in message["walls"]))


def test_trp01_1000_ticks_in_non_decreasing_event_time_each_matching_the_schema(replay_of):
    replay, sink = replay_of(rate=5, limit=1000)
    report = run(replay)
    messages = [m for _, m in decoded(sink)]
    assert len(messages) == 1000 and report.walk == 1000 and report.sent == 1000
    assert all(valid(m) for m in messages)
    times = [m["ts"] for m in messages]
    assert times == sorted(times)


def test_case_1_60_ticks_at_rate_5_six_series_round_robin_in_12_seconds_within_bounds(replay_of, clock):
    from app.source import series

    replay, sink = replay_of(rate=5, limit=60)
    run(replay)
    messages = [m for _, m in decoded(sink)]
    assert [m["series_id"] for m in messages] == list(SERIES) * 10
    assert clock.t == pytest.approx(11.8, abs=0.01)          # 60 ticks, one every 0.2 s: about 12 seconds
    bounds = {s["series_id"]: s for s in series("eu", "EU", SEED)}
    for m in messages:
        if m["value"] == "-1":
            continue
        s = bounds[m["series_id"]]
        assert abs(Decimal(m["value"]) - s["middle"]) <= s["middle"] * s["band"]
        assert m["walls"] == (["M-EU-001"] if m["series_id"].startswith("MARK-") else [])


def test_trp02_speed_x10_a_60_second_span_takes_about_6_seconds(replay_of, clock):
    replay, sink = replay_of(rate=50, limit=300)            # 300 ticks are 60 seconds at the usual rate 5
    run(replay)
    assert len(sink.sent) == 300
    assert clock.t == pytest.approx(6.0, abs=0.1)


def test_rate_0_publishes_nothing(replay_of, clock):
    replay, sink = replay_of(rate=0, limit=10)
    run(replay)
    assert sink.sent == []


def test_trp03_two_runs_with_the_same_seed_are_identical(replay_of, clock):
    first, sink_a = replay_of(rate=5, limit=120)
    run(first)
    clock.t = 0.0
    second, sink_b = replay_of(rate=5, limit=120)
    run(second)
    assert [v for _, v, _ in sink_a.sent] == [v for _, v, _ in sink_b.sent]


def test_case_2_the_50th_tick_is_the_planted_bad_tick_on_series_2(replay_of):
    replay, sink = replay_of(rate=5, limit=60)
    report = run(replay)
    messages = [m for _, m in decoded(sink)]
    assert messages[49]["value"] == "-1" and messages[49]["series_id"] == "TICK-INS-GL-0002"
    assert [m["value"] for m in messages].count("-1") == 1 and report.planted_bad == 1


def test_case_3_after_a_restart_every_series_has_a_greater_seq(replay_of, clock):
    first, sink_a = replay_of(rate=5, limit=60)
    run(first)
    before = {}
    for _, m in decoded(sink_a):
        before[m["series_id"]] = max(before.get(m["series_id"], 0), m["seq"])
    second, sink_b = replay_of(rate=5, limit=60, start_ms=START_MS + int(clock.t * 1000) + 5000)
    run(second)
    for _, m in decoded(sink_b):
        assert m["seq"] > before[m["series_id"]]


def test_seq_grows_by_one_per_series_from_the_start_time(replay_of):
    replay, sink = replay_of(rate=5, limit=18)
    run(replay)
    per = {}
    for _, m in decoded(sink):
        per.setdefault(m["series_id"], []).append(m["seq"])
    assert all(seqs == [START_MS + 1, START_MS + 2, START_MS + 3] for seqs in per.values())


def test_case_4_the_key_is_the_series_id(replay_of):
    replay, sink = replay_of(rate=5, limit=30)
    run(replay)
    assert all(key == m["series_id"].encode() for key, m in decoded(sink))


def test_trp09_the_replay_sets_no_tag_of_tick_ingest(replay_of):
    """Residency, source, receipt time, window id: set by tick-ingest (stream.md 4, 6.3). The
    walls are the producer's statement of section 4, checked by tick-ingest against ctl.wall."""
    replay, sink = replay_of(rate=5, limit=60)
    run(replay)
    for _, m in decoded(sink):
        assert not {"residency", "source", "known_at", "recorded_at", "batch_id"} & set(m)


def test_trp04_the_awkward_cases_are_sent_once_each_and_reported(replay_of):
    replay, sink = replay_of(rate=5, limit=60, awkward=True)
    report = run(replay)
    assert report.awkward == {"repeated": 1, "late": 1, "unknown_instrument": 1, "malformed": 1}
    assert report.walk == 60 and report.sent == 64
    values = [v for _, v, _ in sink.sent]
    assert values[10] == values[9]                                     # repeated: the 10th again
    late = json.loads(values[21])                                      # after the 20th (and the repeat)
    twentieth = json.loads(values[20])
    assert late["series_id"] == twentieth["series_id"] and late["ts"] < twentieth["ts"] and late["seq"] < twentieth["seq"]
    unknown = json.loads(values[32])
    assert unknown["subject_id"] == "INS-GL-9999" and unknown["series_id"] == "TICK-INS-GL-9999"
    with pytest.raises(json.JSONDecodeError):
        json.loads(values[43])                                         # malformed


def test_the_awkward_cases_are_off_by_default(replay_of):
    replay, sink = replay_of(rate=5, limit=60)
    report = run(replay)
    assert sum(report.awkward.values()) == 0 and len(sink.sent) == 60


def test_trp05_case_6_broker_down_for_5_seconds_then_up_no_tick_lost(replay_of, clock):
    replay, sink = replay_of(rate=5, limit=60, down_until=5.0)
    report = run(replay)
    assert [ok for _, ok in sink.health_seen][:1] == [False]          # not ready while down ...
    assert sink.health_seen[-1][1] is True and sink.healthy           # ... ready again after
    assert report.retries >= 3 and report.walk == 60
    per = {}
    for _, m in decoded(sink):
        per.setdefault(m["series_id"], []).append(m["seq"])
    for seqs in per.values():                                          # no gap: nothing was dropped
        assert seqs == list(range(START_MS + 1, START_MS + 1 + len(seqs)))
    assert sum(len(s) for s in per.values()) == 60


def test_the_retry_pause_doubles_to_10_seconds(replay_of, clock):
    replay, sink = replay_of(rate=5, limit=1, down_until=40.0)
    pauses = []

    async def sleep(seconds):
        pauses.append(seconds)
        clock.t += seconds

    replay._sleep = sleep
    run(replay)
    assert pauses[:6] == [1.0, 2.0, 4.0, 8.0, 10.0, 10.0]


def test_the_report_holds_counts_only(replay_of, capsys):
    replay, sink = replay_of(rate=5, limit=60, awkward=True)
    run(replay)
    out = capsys.readouterr().out
    final = [json.loads(line) for line in out.splitlines() if '"tick_replay.report"' in line][-1]
    assert final["detail"]["sent"] == 64 and final["detail"]["final"] is True
    assert "48." not in out and "710" not in out and "TICK-INS" not in out
