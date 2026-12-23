"""The stream loop with stand-ins (stream.md 6.2 and 6.5): contract cases 7, 8, 12 to 16 and 21 at
level L1; TIN-01 to TIN-04, TIN-07 to TIN-09 in part. The same cases against a real broker and
two real PostgreSQL servers are in l2/tests (checks/l2.sh)."""

from __future__ import annotations

import asyncio
import datetime
import json

from conftest import NOW, SERIES, good_window, message, tick


def run(coro):
    return asyncio.run(coro)


def test_case_7_happy_path_25_good_ticks(make_stream, parts):
    window = good_window(25)
    stream, pauses, _ = make_stream([window])
    result = run(stream.one_window())
    record, live, audit, source = parts["record"], parts["live"], parts["audit"], parts["source"]
    assert result.stored == 25 and result.rejected == 0 and result.duplicate == 0
    assert len(record.ticks) == 25 and record.commits == 1
    for t in record.ticks.values():
        assert t.residency == "EU" and t.source == "market.ticks" and t.batch_id == result.window_id
        assert t.known_at == window[0].received_at
    assert sorted(live.rows) == sorted(SERIES)
    assert len(audit.events) == 1
    fields = audit.events[0]["fields"]
    assert fields == {
        "window_id": result.window_id, "topic": "ifp.eu.ticks.v1", "partition": 0, "first_offset": 1200,
        "last_offset": 1224, "ticks_read": 25, "ticks_stored": 25, "ticks_duplicate": 0, "ticks_rejected": 0,
        "window_start": window[0].received_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window_end": window[-1].received_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    assert source.committed == [list(range(1200, 1225))]
    assert pauses == []


def test_tin01_the_latest_values_are_the_last_tick_per_series_by_event_time(make_stream, parts):
    window = good_window(60)
    stream, _, _ = make_stream([window])
    run(stream.one_window())
    for series in SERIES:
        mine = [t for t in parts["record"].ticks.values() if t.series_id == series]
        newest = max(mine, key=lambda t: (t.ts, t.seq))
        assert parts["live"].rows[series].seq == newest.seq


def test_an_empty_window_writes_no_event(make_stream, parts):
    stream, _, _ = make_stream([])
    assert run(stream.one_window()) is None
    assert parts["audit"].events == [] and parts["record"].commits == 0 and parts["source"].committed == []


def test_case_8_the_planted_bad_tick_is_quarantined_and_changes_nothing(make_stream, parts):
    bad = message(7, tick(50, "TICK-INS-GL-0002", value="-1", ts="2026-12-21T09:15:20Z", seq=1798103799999))
    stream, _, _ = make_stream([[bad]])
    result = run(stream.one_window())
    record = parts["record"]
    assert result.stored == 0 and result.rejected == 1 and result.reasons == {"shape_violation": 1}
    assert record.ticks == {} and parts["live"].rows == {}
    window_id, reject = record.quarantine[0]
    assert window_id == result.window_id and reject.reason == "shape_violation"
    assert reject.detail == "tick.value.positive@0:7"
    assert parts["audit"].events[0]["fields"]["ticks_rejected"] == 1
    assert parts["source"].committed == [[7]]


def test_tin04_a_malformed_tick_and_an_unknown_instrument_are_counted_as_rejected(make_stream, parts):
    unknown = tick(2, series_id="TICK-INS-GL-9999", subject_id="INS-GL-9999")
    stream, _, _ = make_stream([[message(1, b"{not json"), message(2, unknown), message(3, tick(3))]])
    result = run(stream.one_window())
    assert result.reasons == {"shape_violation": 1, "unresolved_entity": 1} and result.stored == 1
    fields = parts["audit"].events[0]["fields"]
    assert (fields["ticks_read"], fields["ticks_stored"], fields["ticks_rejected"]) == (3, 1, 2)


def test_case_12_the_same_messages_twice_store_nothing_the_second_time(make_stream, parts):
    window = good_window(12)
    stream, _, _ = make_stream([window, window])
    run(stream.one_window())
    before = dict(parts["record"].ticks)
    second = run(stream.one_window())
    assert parts["record"].ticks == before
    assert second.stored == 0 and second.duplicate == 12
    assert parts["audit"].events[1]["fields"]["ticks_duplicate"] == 12


def test_tin02_the_same_tick_twice_in_one_window_is_one_row(make_stream, parts):
    stream, _, _ = make_stream([[message(1, tick(1)), message(2, tick(1))]])
    result = run(stream.one_window())
    assert len(parts["record"].ticks) == 1 and result.duplicate == 1


def test_case_13_tin03_an_older_tick_after_a_newer_one(make_stream, parts):
    newer = message(1, tick(1, ts="2026-12-21T09:15:10Z", seq=20))
    older = message(2, tick(2, ts="2026-12-21T09:15:05Z", seq=10))
    stream, _, _ = make_stream([[newer], [older]])
    run(stream.one_window())
    run(stream.one_window())
    assert len(parts["record"].ticks) == 2
    assert parts["live"].rows["TICK-INS-GL-0001"].seq == 20


def test_case_14_tin09_audit_down_nothing_committed_then_stored_once(make_stream, parts):
    parts["audit"].refuse = 3
    window = good_window(6)
    stream, pauses, _ = make_stream([window, good_window(6, first_offset=2000, first_seq=100)])
    result = run(stream.one_window())
    record, audit, source = parts["record"], parts["audit"], parts["source"]
    assert pauses == [1.0, 2.0, 4.0]                      # 1 s, doubling to 10 s
    assert record.rollbacks == 3 and record.commits == 1
    assert source.reads == 1                              # nothing new was read meanwhile
    assert len(record.ticks) == 6 and len(audit.events) == 1
    assert set(audit.keys) == {result.window_id[4:]}      # one idempotency key: one event in the trail
    assert source.committed == [list(range(1200, 1206))]


def test_the_audit_pause_stops_growing_at_10_seconds(make_stream, parts):
    parts["audit"].refuse = 6
    stream, pauses, _ = make_stream([good_window(1)])
    run(stream.one_window())
    assert pauses == [1.0, 2.0, 4.0, 8.0, 10.0, 10.0]


def test_offsets_are_not_committed_while_audit_refuses(make_stream, parts, settings):
    """Seen from outside while the window waits: no row and no offset."""
    stream, _, _ = make_stream([good_window(3)])
    parts["audit"].refuse = 1
    seen = {}

    async def sleep(seconds):
        seen["rows"] = len(parts["record"].ticks)
        seen["offsets"] = list(parts["source"].committed)

    stream._sleep = sleep
    run(stream.one_window())
    assert seen == {"rows": 0, "offsets": []}


def test_record_db_down_the_window_is_tried_again(make_stream, parts):
    stream, pauses, _ = make_stream([good_window(4)])
    parts["record"].down = 2
    result = run(stream.one_window())
    assert pauses == [1.0, 2.0] and result.stored == 4 and parts["source"].committed == [[1200, 1201, 1202, 1203]]


def test_case_16_live_db_down_history_committed_offsets_wait(make_stream, parts):
    parts["live"].down = 2
    stream, pauses, _ = make_stream([good_window(6)])
    seen = []

    async def sleep(seconds):
        pauses.append(seconds)
        seen.append((len(parts["record"].ticks), list(parts["source"].committed)))

    stream._sleep = sleep
    run(stream.one_window())
    assert seen == [(6, []), (6, [])]                    # history committed; offsets not yet
    assert parts["source"].committed == [list(range(1200, 1206))] and len(parts["live"].rows) == 6
    assert stream.health.live_db is True


def test_case_15_tin07_a_crash_before_the_offset_commit_reads_the_window_again(make_stream, parts):
    """After the record commit the process stops; the broker hands the same window out again."""
    window = good_window(6)
    stream, _, _ = make_stream([window])
    parts["source"].refuse_commits = 1

    class Crash(Exception):
        pass

    async def crash(seconds):
        raise Crash("stopped before the offset commit")

    stream._sleep = crash
    try:
        run(stream.one_window())
    except Crash:
        pass
    assert len(parts["record"].ticks) == 6 and parts["source"].committed == []
    stream2, _, _ = make_stream([window])
    again = run(stream2.one_window())
    assert again.stored == 0 and again.duplicate == 6 and len(parts["record"].ticks) == 6
    assert len(parts["live"].rows) == 6 and parts["source"].committed == [list(range(1200, 1206))]


def test_a_tick_the_database_refuses_goes_to_the_quarantine_and_not_to_live(make_stream, parts):
    parts["record"].refuse_residency = True
    stream, _, _ = make_stream([[message(1, tick(1))]])
    stream.settings = stream.settings.model_copy(update={"ifp_region": "US"})
    result = run(stream.one_window())
    assert result.reasons == {"wrong_residency": 1} and parts["live"].rows == {}


def test_tin08_one_window_of_500_is_exactly_one_event(make_stream, parts):
    window = [message(n, tick(n, SERIES[n % 6], seq=1798103702000 + n,
                               ts=(NOW - datetime.timedelta(seconds=600 - n)).strftime("%Y-%m-%dT%H:%M:%SZ")))
              for n in range(500)]
    stream, _, _ = make_stream([window])
    run(stream.one_window())
    assert len(parts["audit"].events) == 1
    fields = parts["audit"].events[0]["fields"]
    assert fields["ticks_read"] == 500 and fields["ticks_stored"] + fields["ticks_rejected"] + fields["ticks_duplicate"] == 500


def test_freshness_is_sent_every_period_when_ticks_were_stored(make_stream, parts):
    stream, _, clock = make_stream([good_window(3), [], good_window(3, first_offset=3000, first_seq=50)])
    run(stream.one_window())
    assert parts["catalog"].calls == []                   # not 30 seconds yet
    clock.t += 31
    run(stream.one_window())                              # an empty window still reports the stored ticks
    assert len(parts["catalog"].calls) == 1
    loaded, known = parts["catalog"].calls[0]
    assert loaded == NOW.strftime("%Y-%m-%dT%H:%M:%SZ") and known <= loaded


def test_a_failed_freshness_call_does_not_stop_the_stream(make_stream, parts):
    parts["catalog"].ok = False
    stream, _, clock = make_stream([good_window(3), good_window(3, first_offset=3000, first_seq=50)])
    run(stream.one_window())
    clock.t += 31
    assert run(stream.one_window()).stored == 3
    clock.t += 31
    run(stream.one_window())
    assert len(parts["catalog"].calls) == 2               # tried again in the next period


def test_ctl_wall_is_read_again_every_60_seconds(make_stream, parts):
    stream, _, clock = make_stream([])
    parts["record"]._walls = frozenset({"M-EU-001"})
    run(stream.one_window())
    assert "M-EU-002" in stream.walls
    clock.t += 61
    run(stream.one_window())
    assert stream.walls == {"M-EU-001"}


def test_case_21_logs_and_audit_fields_hold_no_tick_value(make_stream, parts, capsys):
    window = good_window(12) + [message(99, tick(50, "TICK-INS-GL-0002", value="-1"))]
    stream, _, _ = make_stream([window])
    run(stream.one_window())
    logs = capsys.readouterr().out
    trail = json.dumps(parts["audit"].events)
    for text in (logs, trail):
        assert "48.37" not in text and "710412.56" not in text and "-1\"" not in text
        assert "TICK-INS-GL" not in text and "MARK-PRT" not in text
