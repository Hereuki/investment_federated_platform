"""Anchoring (4.5), the verify command (section 8), health (5.7) and failure behaviour (7).

Tests with `h` run in both forms; tests with `unit` change the store in memory or the
stand-in for audit-anchor by hand, which the real containers do in tests/test_l2.py.
"""

import asyncio
import datetime
import os
import subprocess
import sys
import threading

import pytest

import support
from support import ALICE, new_id

WINDOW = {"window_id": "w-1", "ticks_read": 9}


def findings_of(found, code):
    return [finding for finding in found if finding["finding"] == code]


# ------------------------------------------------------------------ both forms


def test_aud_18_case_30_the_anchor_holds_the_chains_last_hash(h):
    stored = h.stored("tick-ingest", "tick.window", fields=WINDOW)
    h.anchor()
    head = h.head(ask_anchor=True)
    assert set(head) == {"seq", "hash", "anchor", "anchor_log_reachable", "anchor_log", "anchor_log_in_chain"}
    assert head["anchor_log_reachable"] is True and head["anchor_log_in_chain"] is True
    assert head["anchor_log"]["seq"] == head["anchor"]["seq"] >= stored["seq"]
    assert head["anchor_log"]["hash"] == head["anchor"]["hash"]  # audit-anchor and aud.anchor agree
    written = h.found(event_type="anchor.written")[-1]
    assert written["service"] == "audit-service"
    assert written["fields"]["anchored_seq"] == head["anchor"]["seq"]
    assert written["fields"]["anchored_hash"] == head["anchor"]["hash"]
    assert len(written["fields"]["ack_sha256"]) == 64
    if head["anchor"]["seq"] == stored["seq"]:
        assert h.seen(stored["event_id"])["hash"] == head["anchor"]["hash"]  # the chain's last hash
        assert h.seen(stored["event_id"])["anchored"] is True
    h.intact()


def test_aud_19_head_prints_position_hash_and_newest_anchor(h):
    stored = h.stored("tick-ingest", "tick.window", fields=WINDOW)
    head = h.head()
    assert set(head) == {"seq", "hash", "anchor"} and head["seq"] >= stored["seq"] and len(head["hash"]) == 64
    assert head["anchor"] is None or set(head["anchor"]) == {"seq", "hash", "anchored_at"}


def test_aud_12_case_33_opened_events_without_closed_are_findings(h):
    token, _ = h.creds.session()
    query = h.stored("query-api", "query.opened", session=token, ids={"operation": "risk/x"})
    model = h.stored("llm-gateway", "model.call.opened", session=token, fields={"step_no": 1})
    paired = h.stored("llm-gateway", "run.opened", session=token)
    h.stored("llm-gateway", "run.closed", pair_of=paired["event_id"])
    code, found, _ = h.verify(grace=0)
    unclosed = {finding["event_id"]: finding for finding in findings_of(found, "unclosed_opened")}
    assert code == 1 and query["event_id"] in unclosed and model["event_id"] in unclosed
    assert paired["event_id"] not in unclosed
    assert unclosed[query["event_id"]]["event_type"] == "query.opened" and unclosed[query["event_id"]]["seq"] == query["seq"]
    assert unclosed[model["event_id"]]["event_type"] == "model.call.opened"
    assert set(unclosed[query["event_id"]]) == {"finding", "seq", "event_id", "event_type", "age_seconds"}
    _, young, _ = h.verify()  # inside the grace period nothing is reported yet
    assert {query["event_id"], model["event_id"]}.isdisjoint(f.get("event_id") for f in young)


# ------------------------------------------------------------------ anchoring in detail (case 30, 31)


def test_case_30_anchor_after_n_events_and_no_anchor_for_anchor_written_alone(make_unit):
    unit = make_unit(audit_anchor_every_events=5, audit_anchor_every_seconds=3600)
    asyncio.run(unit.anchorer.step())  # the first round: reconcile, and anchor what the start wrote
    assert unit.anchorer.ok and len(unit.keeper.kept) == 1 and unit.keeper.kept[0]["seq"] == 1
    for _ in range(3):
        unit.stored("tick-ingest", "tick.window", fields=WINDOW)
    asyncio.run(unit.anchorer.step())
    assert len(unit.keeper.kept) == 1  # 3 events and anchor.written: fewer than 5 new events... 4 in all
    unit.stored("tick-ingest", "tick.window", fields=WINDOW)
    asyncio.run(unit.anchorer.step())
    assert len(unit.keeper.kept) == 2
    line = unit.keeper.kept[-1]
    row = unit.store.anchor_rows[line["seq"]]
    event = next(row for row in unit.rows() if row["seq"] == line["seq"])
    assert bytes(event["hash"]).hex() == line["hash"] == bytes(row["hash"]).hex()
    assert row["ack"] == f"{line['seq']} {line['hash']} {line['anchored_at']}"
    last = unit.rows()[-1]
    assert last["event_type"] == "anchor.written" and last["fields"]["anchored_seq"] == line["seq"]
    for _ in range(5):  # only anchor.written is new: nothing more is anchored, however long it takes
        asyncio.run(unit.anchorer.step())
    assert len(unit.keeper.kept) == 2 and unit.rows()[-1] is not None and len(unit.rows("anchor.written")) == 2
    unit.intact()


def test_case_30_anchor_after_n_seconds(make_unit):
    from ifp_common import clock

    unit = make_unit(audit_anchor_every_events=1000, audit_anchor_every_seconds=60)
    asyncio.run(unit.anchorer.step())
    unit.stored("tick-ingest", "tick.window", fields=WINDOW)
    asyncio.run(unit.anchorer.step())
    assert len(unit.keeper.kept) == 1  # not yet 60 seconds after the last anchor
    with clock.frozen(clock.now() + datetime.timedelta(seconds=61)):
        asyncio.run(unit.anchorer.step())
    assert len(unit.keeper.kept) == 2


def test_case_31_audit_anchor_down_events_are_accepted_and_readiness_says_so(unit):
    unit.keeper.down = True
    asyncio.run(unit.anchorer.step())
    stored = unit.stored("tick-ingest", "tick.window", fields=WINDOW)
    ready = unit.client.get("/readyz")
    assert ready.status_code == 503 and ready.json()["checks"] == {"audit_db": True, "anchor": False, "chain_tail": True}
    assert unit.client.get("/healthz").json() == {"status": "ok", "service": "audit-service", "cell": "eu"}
    code, found, _ = unit.verify()
    assert code == 1 and found == [{"finding": "anchor_lag", "anchor_reachable": False}]
    unit.keeper.down = False
    unit.anchorer._retry_at = 0  # the 10 seconds have passed
    asyncio.run(unit.anchorer.step())
    assert unit.keeper.kept[-1]["seq"] == stored["seq"]
    assert unit.client.get("/readyz").status_code == 200
    unit.intact()


def test_anchor_retry_waits_ten_seconds(unit):
    now = [1000.0]
    unit.anchorer._monotonic = lambda: now[0]
    unit.keeper.down = True
    asyncio.run(unit.anchorer.step())
    unit.keeper.down = False
    now[0] += 9
    asyncio.run(unit.anchorer.step())
    assert unit.anchorer.ok is False and unit.keeper.kept == []
    now[0] += 2
    asyncio.run(unit.anchorer.step())
    assert unit.anchorer.ok is True and len(unit.keeper.kept) == 1


def test_anchor_lag_is_reported_when_events_wait_too_long(unit):
    from ifp_common import clock

    unit.anchor()
    unit.stored("tick-ingest", "tick.window", fields=WINDOW)
    assert unit.verify()[0] == 0
    with clock.frozen(clock.now() + datetime.timedelta(seconds=200)):
        code, found, _ = unit.verify()
    assert code == 1 and [finding["finding"] for finding in found] == ["anchor_lag"]
    assert found[0]["anchor_reachable"] is True and found[0]["events_behind"] == 2


def test_m1_a_burst_of_events_is_not_an_anchor_lag_until_it_has_waited(make_unit):
    """Review finding m1: many events behind the newest anchor, all written a moment ago."""
    from ifp_common import clock

    unit = make_unit(audit_anchor_every_events=2, audit_anchor_every_seconds=3600)
    unit.anchor()
    for _ in range(20):  # far more than twice the event count plus 10; no anchoring round runs
        unit.stored("tick-ingest", "tick.window", fields=WINDOW)
    code, found, summary = unit.verify()
    assert (code, found, summary["result"]) == (0, [], "intact")
    with clock.frozen(clock.now() + datetime.timedelta(seconds=31)):  # now they have waited
        code, found, _ = unit.verify()
    assert code == 1 and [finding["finding"] for finding in found] == ["anchor_lag"]
    assert found[0]["events_behind"] >= 20 and found[0]["age_seconds"] >= 30


# ------------------------------------------------------------------ crash between audit-anchor and the commit


def test_crash_after_the_anchor_line_and_before_the_commit_is_reported_then_repaired(unit):
    from ifp_common import clock

    stored = unit.stored("tick-ingest", "tick.window", fields=WINDOW)
    unit.keeper.fail_after_append = True  # the line is kept, the answer never arrives: as if the process died
    asyncio.run(unit.anchorer.step())
    unit.keeper.fail_after_append = False
    assert unit.anchorer.ok is False and len(unit.keeper.kept) == 1 and unit.store.anchor_rows == {}
    unit.intact()  # a line this new counts as "being written": no finding yet
    with clock.frozen(clock.now() + datetime.timedelta(seconds=31)):  # nobody repaired it
        code, found, summary = unit.verify()
    assert code == 1 and summary["result"] == "broken"
    assert found == [{"finding": "anchor_missing", "seq": stored["seq"], "missing_in": "anchor_table"}]
    unit.anchorer._retry_at = 0  # the next round (also the first round after a restart) repairs it
    asyncio.run(unit.anchorer.step())
    assert unit.anchorer.ok and list(unit.store.anchor_rows) == [stored["seq"]]
    assert unit.rows()[-1]["fields"]["anchored_seq"] == stored["seq"]
    unit.intact()


def test_crash_after_the_commit_of_an_event_and_before_its_anchor_is_anchored_by_the_next_start(unit, tmp_path):
    from app import service

    stored = unit.stored("tick-ingest", "tick.window", fields=WINDOW)  # committed, never anchored
    unit.intact()  # verify has nothing to report: the event is in the chain, its anchor is not due yet
    again = service.build_app(unit.settings, unit.keys, unit.store, unit.keeper, run_anchoring=False,
                              release_path=str(tmp_path / "none.json"))
    from fastapi.testclient import TestClient

    with TestClient(again):
        asyncio.run(again.state.anchorer.step())
    assert unit.keeper.kept[-1]["seq"] > stored["seq"]  # the head at the new start covers the event
    assert len(unit.rows("release.loaded")) == 2  # case 35: one per start
    unit.intact()


def test_two_instances_that_anchor_the_same_head_write_one_row(unit):
    from app.anchoring import Anchorer

    unit.stored("tick-ingest", "tick.window", fields=WINDOW)
    twin = Anchorer(unit.trail, unit.keeper, unit.settings)
    state = unit.trail.anchor_state()
    line = asyncio.run(unit.keeper.append(state["head_seq"], state["head_hash"], "2026-12-21T09:16:00Z"))[1]
    asyncio.run(twin.step())  # finds the line of the other instance and records it
    asyncio.run(unit.anchorer.step())
    assert list(unit.store.anchor_rows) == [line["seq"]] and len(unit.rows("anchor.written")) == 1
    unit.intact()


# ------------------------------------------------------------------ tampering (case 4, 5; AUD-02, AUD-03)


def test_case_04_aud_02_changed_event_row_is_chain_broken_at_that_seq(unit):
    for _ in range(5):
        unit.stored("tick-ingest", "tick.window", fields=WINDOW)
    unit.anchor()
    unit.store.events[2]["fields"] = {"window_id": "w-other"}  # as a superuser would
    code, found, summary = unit.verify()
    assert code == 1 and summary["findings"] == 1 and summary["result"] == "broken"
    assert found == [{"finding": "chain_broken", "seq": 3, "event_id": unit.store.events[2]["event_id"]}]
    unit.store.events[2]["fields"] = dict(WINDOW)
    unit.intact()
    for column, value in (("outcome", "error"), ("actor", ALICE), ("event_time", datetime.datetime(
            2020, 1, 1, tzinfo=datetime.timezone.utc)), ("service", "ask-service"), ("pair_of", new_id("evt"))):
        original = unit.store.events[3][column]
        unit.store.events[3][column] = value
        assert [f["finding"] for f in unit.verify()[1] if f.get("seq") == 4] == ["chain_broken"], column
        unit.store.events[3][column] = original
    unit.store.events[3]["hash"] = bytes(32)  # the stored hash itself
    assert [f["seq"] for f in findings_of(unit.verify()[1], "chain_broken")] == [4, 5]


def test_case_05_aud_02_deleted_event_row_is_seq_gap(unit):
    for _ in range(5):
        unit.stored("tick-ingest", "tick.window", fields=WINDOW)
    removed = unit.store.events.pop(3)
    code, found, _ = unit.verify()
    assert code == 1 and found == [{"finding": "seq_gap", "seq": removed["seq"], "next_seq": removed["seq"] + 1}]
    code, found, _ = unit.verify(f"--from-seq={removed['seq'] + 1}")
    assert code == 0 and found == []
    unit.store.events.pop()  # the newest event: nothing in the table shows it, the anchor does
    assert unit.verify()[1] == [{"finding": "seq_gap", "seq": removed["seq"], "next_seq": removed["seq"] + 1}]


def rewrite_chain(unit, from_index):
    """Recompute every hash from one row on, as somebody with the chain key could."""
    from ifp_common import hashes

    from app import verify

    rows = sorted(unit.store.events, key=lambda row: row["seq"])
    for index in range(from_index, len(rows)):
        rows[index]["prev_hash"] = bytes(rows[index - 1]["hash"]) if index else bytes(32)
        rows[index]["hash"] = bytes.fromhex(
            hashes.chain_hash(unit.keys.chain, rows[index]["prev_hash"], verify.chain_event(rows[index])))


def test_aud_03_a_consistent_but_different_chain_is_a_mismatch_with_the_anchor(unit):
    for _ in range(4):
        unit.stored("tick-ingest", "tick.window", fields=WINDOW)
    unit.anchor()
    anchored = max(unit.store.anchor_rows)
    unit.store.events[1]["fields"] = {"window_id": "w-forged"}
    rewrite_chain(unit, 1)
    code, found, _ = unit.verify()
    assert code == 1 and findings_of(found, "chain_broken") == []  # the chain itself is consistent
    assert findings_of(found, "anchor_mismatch") == [
        {"finding": "anchor_mismatch", "seq": anchored, "between": "anchor_table_and_events"}]
    # The table of anchors rewritten too: audit-anchor still holds the hash that was true.
    unit.store.anchor_rows[anchored]["hash"] = bytes(unit.store.events[anchored - 1]["hash"])
    code, found, _ = unit.verify()
    assert code == 1 and found == [
        {"finding": "anchor_mismatch", "seq": anchored, "between": "anchor_table_and_anchor_log"}]
    assert unit.seen(unit.store.events[1]["event_id"])["chain_verified"] is True  # only the anchor can tell
    late = unit.store.events[-1]
    assert late["seq"] > anchored


def test_tampered_or_truncated_anchor_file_is_reported(unit):
    from ifp_common import clock

    unit.stored("tick-ingest", "tick.window", fields=WINDOW)
    unit.anchor()
    unit.stored("tick-ingest", "tick.window", fields=WINDOW)
    unit.anchor()
    first, second = (dict(line) for line in unit.keeper.kept)
    unit.keeper.kept[0]["hash"] = "0" * 64  # a line changed in the file
    assert unit.verify()[1] == [{"finding": "anchor_mismatch", "seq": first["seq"],
                                 "between": "anchor_table_and_anchor_log"}]
    unit.keeper.kept[:] = [second]  # the first line cut out
    assert unit.verify()[1] == [{"finding": "anchor_missing", "seq": first["seq"], "missing_in": "anchor_log"}]
    unit.keeper.kept[:] = []  # the file emptied
    assert [f["finding"] for f in unit.verify()[1]] == ["anchor_missing", "anchor_missing"]
    unit.keeper.kept[:] = [first, second, {"seq": 999, "hash": "1" * 64, "anchored_at": "2001-01-01T00:00:00Z"}]
    assert unit.verify()[1] == [{"finding": "anchor_mismatch", "seq": 999, "between": "anchor_log_and_events"}]
    # A line the trail does not agree with: the next round says so, and no anchor is written
    # below a line audit-anchor already keeps.
    unit.stored("tick-ingest", "tick.window", fields=WINDOW)
    with clock.frozen(clock.now() + datetime.timedelta(seconds=61)):
        asyncio.run(unit.anchorer.step())
    assert unit.anchorer.ok is False and unit.client.get("/readyz").json()["checks"]["anchor"] is False
    assert 999 not in unit.store.anchor_rows


def test_m2_a_changed_time_stamp_a_repeated_line_and_lines_out_of_order_are_reported(unit):
    """Review finding m2: verify compared only the hash of each line."""
    for _ in range(2):
        unit.stored("tick-ingest", "tick.window", fields=WINDOW)
        unit.anchor()
    first, second = (dict(line) for line in unit.keeper.kept)
    unit.keeper.kept[0]["anchored_at"] = "2001-01-01T00:00:00Z"  # the hash is still the right one
    assert unit.verify()[1] == [{"finding": "anchor_mismatch", "seq": first["seq"],
                                 "between": "anchor_table_and_anchor_log"}]
    unit.keeper.kept[:] = [second, first]  # two lines swapped
    assert unit.verify()[1] == [{"finding": "anchor_mismatch", "seq": first["seq"], "between": "anchor_log_lines",
                                 "differs": "order"}]
    unit.keeper.kept[:] = [first, first, second]  # the first line twice
    assert unit.verify()[1] == [{"finding": "anchor_mismatch", "seq": first["seq"], "between": "anchor_log_lines",
                                 "differs": "repeated"}]
    unit.keeper.kept[:] = [first, second]
    unit.intact()


def test_m3_events_removed_after_their_anchor_are_reported_without_waiting(unit):
    """Review finding m3: a roll-back of a just-anchored event was invisible for 30 seconds."""
    from ifp_common import clock

    from app import verify

    unit.stored("tick-ingest", "tick.window", fields=WINDOW)
    unit.anchor()
    anchored = max(unit.store.anchor_rows)
    # The events from the anchored one on are removed. aud.anchor still holds the row.
    unit.store.events[:] = [row for row in unit.store.events if row["seq"] < anchored]
    code, found, _ = unit.verify()
    assert code == 1 and found == [{"finding": "anchor_mismatch", "seq": anchored, "between": "anchor_table_and_events"}]
    # The row removed too: only the line of audit-anchor is left, beyond the newest event.
    # A line that new could be an anchor written after the check began; a few seconds later it cannot.
    del unit.store.anchor_rows[anchored]
    with clock.frozen(clock.now() + datetime.timedelta(seconds=verify.AHEAD_GRACE_SECONDS + 1)):
        code, found, _ = unit.verify()
    assert code == 1 and found == [{"finding": "anchor_mismatch", "seq": anchored, "between": "anchor_log_and_events"}]
    assert verify.AHEAD_GRACE_SECONDS < verify.LAG_GRACE_SECONDS


def test_m3_a_new_line_is_still_compared_with_the_event_it_names(unit):
    stored = unit.stored("tick-ingest", "tick.window", fields=WINDOW)
    unit.keeper.fail_after_append = True  # the line is kept, the row is not written (as in the crash test)
    asyncio.run(unit.anchorer.step())
    unit.keeper.fail_after_append = False
    unit.intact()  # a line this new without its row: in flight
    unit.keeper.kept[-1]["hash"] = "0" * 64  # but the trail holds another event at that position
    assert unit.verify()[1] == [{"finding": "anchor_mismatch", "seq": stored["seq"], "between": "anchor_log_and_events"}]


def payload_ids_of(unit, subject):
    return sorted(row["payload_id"] for row in unit.store.share_rows if row["subject_id"] == subject)


def test_m2_a_key_that_is_gone_without_an_erasure_event_is_a_finding(unit):
    """Review finding M2: a key row deleted, or set to NULL by hand, made payloads unreadable
    and verify said "intact"."""
    person = unit.person()
    turn = unit.turn(sub=person, subjects=())
    unit.intact()
    affected = payload_ids_of(unit, person)
    assert len(affected) == 4  # question, parameters, envelope, answer
    key = dict(unit.store.key_rows[person])

    del unit.store.key_rows[person]  # 1: the row deleted
    code, found, summary = unit.verify()  # the plain check, not --deep
    assert code == 1 and summary["result"] == "broken"
    assert {(finding["finding"], finding["missing"]) for finding in found} == {("payload_missing", "subject_key")}
    assert sorted(finding["payload_id"] for finding in found) == affected
    assert set(found[0]) == {"finding", "seq", "event_id", "payload_id", "missing"}
    assert unit.code(unit.release(turn.answer_ref, turn.token)) == (410, "payload_erased")  # what the owner gets

    unit.store.key_rows[person] = {**key, "wrapped_key": None, "nonce": None, "destroyed_at": key["created_at"],
                                   "destroy_approval_id": new_id("apr")}  # 2: set to NULL, a made-up approval
    for flags in ((), ("--deep",)):
        code, found, _ = unit.verify(*flags)
        assert code == 1 and {(finding["finding"], finding["differs"]) for finding in found} \
            == {("payload_mismatch", "erasure_without_event")}
        assert sorted(finding["payload_id"] for finding in found) == affected

    unit.store.key_rows[person] = key
    unit.intact()
    share = next(row for row in unit.store.share_rows if row["subject_id"] == person)
    saved = share["wrapped_share"]
    share["wrapped_share"] = b""  # 3: a share emptied, as if the subject had been erased before
    assert [(finding["finding"], finding["differs"], finding["payload_id"]) for finding in unit.verify()[1]] \
        == [("payload_mismatch", "empty_share_of_a_kept_key", share["payload_id"])]
    share["wrapped_share"] = saved
    unit.intact()


def test_m2_an_erasure_event_must_be_matched_by_a_destroyed_key(unit):
    person = unit.person()
    unit.turn(sub=person, subjects=())
    affected = payload_ids_of(unit, person)
    key = dict(unit.store.key_rows[person])
    done = unit.erase(person).json()
    code, found, summary = unit.verify("--deep")  # a real erasure: the event and the key row agree
    assert (code, found, summary["result"]) == (0, [], "intact")
    destroyed = dict(unit.store.key_rows[person])
    event = {"finding": "payload_mismatch", "seq": unit.seen(done["audit_ref"])["seq"], "event_id": done["audit_ref"],
             "differs": "erasure_event_without_destroyed_key"}

    unit.store.key_rows[person] = key  # the key put back, as from a backup
    assert unit.verify()[1] == [event]

    unit.store.key_rows[person] = {**destroyed, "destroy_approval_id": new_id("apr")}  # another approval
    found = unit.verify()[1]
    assert event in found and len(found) == 1 + len(affected)
    assert {finding["differs"] for finding in found if finding != event} == {"erasure_without_event"}

    del unit.store.key_rows[person]  # the row gone
    found = unit.verify()[1]
    assert event in found and {finding.get("missing") for finding in found if finding != event} == {"subject_key"}

    unit.store.key_rows[person] = destroyed
    unit.intact()


def test_payload_rows_are_checked_and_deep_decrypts_them(unit):
    turn = unit.turn()
    answer = next(row for row in unit.store.payload_rows.values() if row["kind"] == "answer")
    saved = dict(answer)
    answer["ciphertext"] = bytes(len(answer["ciphertext"]))
    assert unit.verify()[0] == 0  # the row is there
    code, found, _ = unit.verify("--deep")
    assert code == 1 and [(f["finding"], f["payload_id"]) for f in found] == [("payload_mismatch", answer["payload_id"])]
    answer.update(saved)
    answer["content_hmac"] = "A" * 43
    assert [f["finding"] for f in unit.verify()[1]] == ["payload_mismatch"]
    del unit.store.payload_rows[answer["payload_id"]]
    found = unit.verify()[1]
    assert found == [{"finding": "payload_missing", "seq": turn.receipt["seq"], "event_id": turn.answer_ref,
                      "payload_id": answer["payload_id"], "missing": "payload"}]
    assert unit.release(turn.answer_ref, turn.token).status_code == 500  # and the answer is not released


def test_closed_without_opened_is_a_finding(unit):
    token, _ = unit.creds.session()
    opened = unit.stored("llm-gateway", "run.opened", session=token)
    closed = unit.stored("llm-gateway", "run.closed", pair_of=opened["event_id"])
    row = next(row for row in unit.store.events if row["event_id"] == closed["event_id"])
    row["pair_of"] = new_id("evt")
    assert {"finding": "closed_without_opened", "seq": closed["seq"], "event_id": closed["event_id"],
            "event_type": "run.closed"} in unit.verify()[1]


def test_range_and_summary_line(unit):
    for _ in range(4):
        unit.stored("tick-ingest", "tick.window", fields=WINDOW)
    code, found, summary = unit.verify("--from-seq=2", "--to-seq=4")
    assert (code, found) == (0, [])
    assert summary == {"summary": True, "from_seq": 2, "to_seq": 4, "events": 3, "anchors": 0, "findings": 0,
                       "result": "intact"}
    assert unit.verify("--to-seq=999")[2]["to_seq"] == 5


# ------------------------------------------------------------------ start-up and failure behaviour


def test_chain_tail_broken_at_start_is_shown_and_events_are_still_accepted(unit, tmp_path):
    from fastapi.testclient import TestClient

    from app import service

    unit.stored("tick-ingest", "tick.window", fields=WINDOW)
    unit.store.events[1]["outcome"] = "error"
    again = service.build_app(unit.settings, unit.keys, unit.store, unit.keeper, run_anchoring=False,
                              release_path=str(tmp_path / "none.json"))
    with TestClient(again) as client:
        ready = client.get("/readyz")
        assert ready.status_code == 503 and ready.json()["checks"]["chain_tail"] is False
        assert client.get("/healthz").status_code == 200
    assert len(unit.rows("release.loaded")) == 2  # it still appends


def test_case_32_audit_db_down_every_route_answers_audit_unavailable(unit):
    turn = unit.turn()
    writes = len(unit.store.events)
    unit.store.down = True
    steward = unit.carl()
    answers = [
        unit.event("tick-ingest", "tick.window", fields=WINDOW),
        unit.file(turn.token, unit.answer_body(turn.question_ref, [])),
        unit.release(turn.answer_ref, turn.token),
        unit.call("ask-service", "GET", f"/v1/receipts/{turn.answer_ref}", session=turn.token),
        unit.lookup(turn.answer_ref, steward), unit.search(steward), unit.erase(unit.person()),
    ]
    for response in answers:
        assert unit.code(response) == (503, "audit_unavailable")
    ready = unit.client.get("/readyz")
    assert ready.status_code == 503 and ready.json()["checks"]["audit_db"] is False
    refused = unit.event("tick-ingest", "tick.window", fields=WINDOW, assertion=None)  # cannot be audited either
    assert unit.code(refused) == (401, "assertion_missing") and refused.json()["error"]["audit_ref"] is None
    unit.store.down = False
    assert len(unit.store.events) == writes  # nothing was buffered and written later
    assert unit.event("tick-ingest", "tick.window", fields=WINDOW).status_code == 201


def test_failed_write_rolls_back_event_payloads_and_keys(unit, monkeypatch):
    before = (len(unit.store.events), len(unit.store.payload_rows), len(unit.store.share_rows), len(unit.store.key_rows))
    token = unit.creds.session(sub=unit.person())[0]

    def fail(self, row):
        from app.store import unavailable

        raise unavailable()

    monkeypatch.setattr(support.MemoryTx, "insert_event", fail)
    assert unit.code(unit.event("ask-service", "question.received", session=token,
                                payloads=[{"kind": "question", "text": "x"}])) == (503, "audit_unavailable")
    assert before == (len(unit.store.events), len(unit.store.payload_rows), len(unit.store.share_rows),
                      len(unit.store.key_rows))


def test_case_02_aud_20_fifty_events_at_once_no_gap_no_duplicate(unit):
    from app.validation import parse_event

    results, errors = [], []

    def write(number):
        try:
            event = parse_event({"event_type": "tick.window", "fields": {"n": number}})
            results.append(unit.trail.write_event("tick-ingest", event, None)["seq"])
        except Exception as error:  # noqa: BLE001
            errors.append(error)

    threads = [threading.Thread(target=write, args=(number,)) for number in range(50)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == [] and sorted(results) == list(range(2, 52))
    unit.intact()


def test_m6_migrations_do_not_wait_for_the_chain_lock():
    """Review finding m6: with one key for both, an instance that started while others wrote
    without pause waited 147 seconds for its migrations. The real locks: tests/test_l2.py."""
    from app import service, store

    assert service.MIGRATION_LOCK_KEY != store.CHAIN_LOCK_KEY == 7801


def test_missing_key_file_stops_the_start_with_a_plain_message(unit):
    os.chmod(os.path.join(unit.creds.root, "private", "audit-service"), 0o700)
    os.remove(os.path.join(unit.creds.root, "private", "audit-service", "chain.key"))
    done = subprocess.run([sys.executable, "-c", "import app.main"], cwd="/app", capture_output=True, text=True,
                          env=dict(os.environ), timeout=60)
    assert done.returncode == 1
    assert done.stderr.strip().splitlines()[-1].startswith("audit-service cannot start: The key file ")
    assert "chain.key is missing" in done.stderr and "Traceback" not in done.stderr
    cli = subprocess.run([sys.executable, "-m", "app.cli", "verify"], cwd="/app", capture_output=True, text=True,
                         env=dict(os.environ), timeout=60)
    assert cli.returncode == 2 and cli.stdout == "" and "cannot start" in cli.stderr


def test_command_line_without_settings_or_database_could_not_run(unit, monkeypatch):
    env = {name: value for name, value in os.environ.items() if name != "AUDIT_DB_HOST"}
    done = subprocess.run([sys.executable, "-m", "app.cli", "head"], cwd="/app", capture_output=True, text=True,
                          env=env, timeout=60)
    assert done.returncode == 2 and "AUDIT_DB_HOST" in done.stderr and done.stdout == ""
    env = dict(os.environ, AUDIT_DB_HOST="127.0.0.1", AUDIT_DB_PORT="9")
    done = subprocess.run([sys.executable, "-m", "app.cli", "verify"], cwd="/app", capture_output=True, text=True,
                          env=env, timeout=60)
    assert done.returncode == 2 and done.stdout == "" and "audit_unavailable" in done.stderr
    assert subprocess.run([sys.executable, "-m", "app.cli", "erase"], cwd="/app", capture_output=True,
                          env=env, timeout=60).returncode == 2


@pytest.mark.parametrize("name, value", [("IFP_SERVICE", "ask-service"), ("IFP_CELL", "global"),
                                         ("ANCHOR_URL", "ftp://x"), ("AUDIT_ANCHOR_EVERY_EVENTS", "0"),
                                         ("AUDIT_DB_PORT", "70000"), ("AUDIT_OPEN_GRACE_SECONDS", "-1")])
def test_wrong_settings_stop_the_start(unit, monkeypatch, name, value):
    from ifp_common.settings import SettingsError

    from app.config import load_settings

    monkeypatch.setenv(name, value)
    if name == "IFP_CELL":
        monkeypatch.setenv("IFP_REGION", "GLOBAL")
    with pytest.raises(SettingsError) as stop:
        load_settings()
    assert name in stop.value.message and "cannot start" in stop.value.message
