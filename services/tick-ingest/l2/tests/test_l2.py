"""The L2 cases of tick-ingest and of the live database server, against the real broker, record-db,
live-db and the stand-ins of audit-service and catalog-api.

docs/contracts/api/stream.md section 8: cases 7 to 18, 20; docs/test-plans/tick-ingest.md: TIN-01
to TIN-10, TIN-14; docs/test-plans/db-live.md: DBL-01, DBL-04 to DBL-11. DBL-02, DBL-03, case 21
and TIN-15 (logs) are steps of checks/l2.sh itself.
"""

from __future__ import annotations

import os
import time

import psycopg
import pytest

import lib
from lib import MARK, PUBLIC, SERIES

main = pytest.mark.main


# ------------------------------------------------------------------ start (case 20)


@main
def test_case20_release_loaded_and_the_migrations_applied_once():
    assert [e for e in lib.events("release.loaded") if e["service"] == "tick-ingest"]
    applied = lib.rows("live_owner", "SELECT version, name FROM live.schema_migration")
    assert applied == [{"version": "0001", "name": "0001_latest_value.sql"}]
    assert {r["wall_id"] for r in lib.rows("live_owner", "SELECT wall_id FROM live.wall")} == {
        "M-EU-001", "M-EU-002", "RL-EU-01"}
    assert lib.rows("live_owner", "SELECT region FROM live.cell") == [{"region": "EU"}]
    status, body = lib.readyz()
    assert status == 200 and body["checks"] == {"kafka": True, "record_db": True, "live_db": True, "audit": True}


# ------------------------------------------------------------------ the happy path (case 7, TIN-01, TIN-05)


@main
def test_case7_tin01_tin05_25_good_ticks_with_their_tags():
    base = lib.seq_base()
    messages = lib.round_robin(25, base)
    published_at = time.time()
    first, last = lib.publish_and_wait(messages)
    stored = lib.ticks_of(range(base, base + 25))
    assert len(stored) == 25
    windows = lib.windows_over(first, last)
    window_ids = {w["fields"]["window_id"] for w in windows}
    for row in stored:
        assert row["residency"] == "EU" and row["source"] == "market.ticks" and row["batch_id"] in window_ids
        assert abs(row["known_at"].timestamp() - published_at) < 30            # the receipt time
        assert row["walls"] == (["M-EU-001"] if row["series_id"] == MARK else [])   # TIN-05
    assert sum(w["fields"]["ticks_stored"] for w in windows) == 25
    assert sum(w["fields"]["ticks_read"] for w in windows) == 25
    for series in SERIES:                                                       # TIN-01: the last tick by event time
        mine = [m for m in messages if m["series_id"] == series]
        newest = max(mine, key=lambda m: (m["ts"], m["seq"]))
        row = lib.latest(series)
        assert row["seq"] == newest["seq"] and row["walls"] == newest["walls"] and row["residency"] == "EU"
    assert lib.committed() == last + 1


@main
def test_tin01_1000_valid_ticks():
    base = lib.seq_base()
    messages = lib.round_robin(1000, base)
    lib.publish_and_wait(messages)
    assert len(lib.ticks_of(range(base, base + 1000))) == 1000


# ------------------------------------------------------------------ barriers (cases 8 to 11, TIN-04)


def _refused(message_or_raw):
    first, last = lib.publish_and_wait([message_or_raw])
    windows = lib.windows_over(first, last)
    return lib.quarantined([w["fields"]["window_id"] for w in windows]), windows, first


@main
def test_case8_the_planted_bad_tick_is_quarantined_and_changes_nothing():
    before = lib.latest("TICK-INS-GL-0002")
    seq = lib.seq_base()
    found, windows, offset = _refused(lib.tick("TICK-INS-GL-0002", seq, "-1", at=lib.ts(0)))
    [row] = [r for r in found if r["reason_detail"].endswith(f"@0:{offset}")]
    assert row["reason_code"] == "shape_violation" and row["target_table"] == "ts.tick" and row["source_row"] is None
    assert row["reason_detail"] == f"tick.value.positive@0:{offset}" and row["payload"]["value"] == "-1"
    assert lib.ticks_of([seq]) == [] and lib.latest("TICK-INS-GL-0002") == before
    assert sum(w["fields"]["ticks_rejected"] for w in windows) >= 1


@main
def test_case9_a_message_without_walls_is_quarantined_not_stored_as_public():
    body = lib.tick("TICK-INS-GL-0003", lib.seq_base(), "43.2100")
    del body["walls"]
    found, _, offset = _refused(body)
    assert [r["reason_code"] for r in found if r["reason_detail"].endswith(f"@0:{offset}")] == ["missing_wall_tag"]
    assert lib.ticks_of([body["seq"]]) == []


@main
def test_case10_an_unregistered_wall_is_quarantined():
    body = lib.tick(MARK, lib.seq_base(), "710000.01", walls=["M-EU-999"])
    found, _, offset = _refused(body)
    assert [r["reason_code"] for r in found if r["reason_detail"].endswith(f"@0:{offset}")] == ["unknown_wall"]


@main
def test_case11_not_json_and_an_hour_ahead():
    found, _, offset = _refused(b"this is not json")
    [row] = [r for r in found if r["reason_detail"].endswith(f"@0:{offset}")]
    assert row["reason_code"] == "shape_violation" and row["payload"] == {"raw": "this is not json"}
    ahead = lib.tick("TICK-INS-GL-0004", lib.seq_base(), "44.0100", at=lib.ts(-3600))
    found, _, offset = _refused(ahead)
    assert [r["reason_code"] for r in found if r["reason_detail"].endswith(f"@0:{offset}")] == ["bad_time"]


@main
def test_tin04_an_unknown_instrument_is_counted_as_rejected():
    body = lib.tick("TICK-INS-GL-0001", lib.seq_base(), "45.0100", series_id="TICK-INS-GL-9999",
                    subject_id="INS-GL-9999")
    found, windows, offset = _refused(body)
    assert [r["reason_code"] for r in found if r["reason_detail"].endswith(f"@0:{offset}")] == ["unresolved_entity"]
    assert lib.ticks_of([body["seq"]]) == []


# ------------------------------------------------------------------ repeats and order (cases 12, 13; TIN-02, TIN-03)


@main
def test_case12_tin02_the_same_messages_twice_add_nothing():
    base = lib.seq_base()
    messages = lib.round_robin(12, base)
    lib.publish_and_wait(messages)
    before = lib.ticks_of(range(base, base + 12))
    first, last = lib.publish_and_wait(messages)
    assert lib.ticks_of(range(base, base + 12)) == before
    windows = lib.windows_over(first, last)
    assert sum(w["fields"]["ticks_duplicate"] for w in windows) == 12
    assert sum(w["fields"]["ticks_stored"] for w in windows) == 0


@main
def test_case13_tin03_a_late_tick_goes_to_history_only():
    base = lib.seq_base()
    newer = lib.tick("TICK-INS-GL-0005", base + 2, "46.2000", at=lib.ts(1))
    older = lib.tick("TICK-INS-GL-0005", base + 1, "46.1000", at=lib.ts(30))
    lib.publish_and_wait([newer])
    lib.publish_and_wait([older])
    assert [r["seq"] for r in lib.ticks_of([base + 1, base + 2])] == [base + 1, base + 2]
    assert lib.latest("TICK-INS-GL-0005")["seq"] == base + 2


# ------------------------------------------------------------------ TIN-08


@main
def test_tin08_one_window_of_500_ticks():
    """500 messages published at once: at most two windows cover them (a window may already have
    begun when publishing starts), one event each, and the counts add up."""
    base = lib.seq_base()
    first, last = lib.publish_and_wait(lib.round_robin(500, base))
    windows = lib.windows_over(first, last)
    assert 1 <= len(windows) <= 2 and all(w["fields"]["ticks_read"] <= 500 for w in windows)
    assert sum(w["fields"]["ticks_read"] for w in windows) == 500
    if len(windows) == 1:
        fields = windows[0]["fields"]
        assert fields["ticks_read"] == 500 == fields["ticks_stored"] + fields["ticks_rejected"] + fields["ticks_duplicate"]


# ------------------------------------------------------------------ the record database's barriers (TIN-06, TIN-10, case 18)


@main
def test_tin06_a_us_tick_in_the_eu_cell_is_refused_by_the_database():
    with lib.connect("tick_writer") as connection, pytest.raises(psycopg.errors.IntegrityError) as refused:
        connection.execute(
            "INSERT INTO ts.tick (series_id, subject_class, subject_id, kind, ts, seq, value, unit, walls, residency,"
            " known_at, source, batch_id) VALUES ('TICK-INS-GL-0001', 'Instrument', 'INS-GL-0001', 'trade_price',"
            " now(), 1, 1, 'EUR', '{}', 'US', now(), 'market.ticks', 'bat_test')")
    assert refused.value.diag.message_primary == "ifp:wrong_residency"


@main
@pytest.mark.parametrize("statement", [
    "UPDATE ts.tick SET value = 1",
    "DELETE FROM ts.tick",
    "TRUNCATE ts.tick",
    "SELECT count(*) FROM rec.holding",
    "SELECT count(*) FROM ts.series_value",
    "SELECT count(*) FROM quarantine.rejected_record",
])
def test_tin10_case18_tick_writer_cannot_change_history_or_read_build_sources(statement):
    with lib.connect("tick_writer") as connection, pytest.raises(psycopg.Error):
        connection.execute(statement)


# ------------------------------------------------------------------ the live database server (DBL)


@main
def test_dbl01_the_live_roles_and_no_role_of_another_server():
    with lib.connect("live_owner") as connection:
        roles = {r["rolname"] for r in connection.execute("SELECT rolname FROM pg_roles WHERE rolname !~ '^pg_'")}
        databases = {r["datname"] for r in connection.execute("SELECT datname FROM pg_database")}
    assert roles == {"postgres", "live_owner", "live_writer", "live_reader"}
    assert databases == {"postgres", "template0", "template1", "live"}


@main
def test_dbl04_the_superuser_cannot_sign_in_over_the_network():
    for password in (os.environ["LIVE_PG_PASSWORD"], "postgres", ""):
        with pytest.raises(psycopg.OperationalError):
            psycopg.connect(host=os.environ["LIVE_DB_HOST"], dbname="postgres", user="postgres", password=password,
                            connect_timeout=5)


@main
def test_dbl05_postgresql_18():
    with lib.connect("live_reader") as connection:
        version = connection.execute("SHOW server_version_num").fetchone()["server_version_num"]
    assert 180000 <= int(version) < 190000


@pytest.fixture
def walled_rows():
    """Test data of db-live.md: a row behind M-EU-002 (a private quote of the other mandate)."""
    with lib.connect("live_writer") as connection:
        connection.execute(
            "INSERT INTO live.latest_value (series_id, subject_class, subject_id, kind, value, unit, ts, seq, known_at,"
            " walls, residency, source) VALUES ('MARK-PRT-EU-M002', 'Portfolio', 'PRT-EU-M002', 'mandate_mark',"
            " 720002.22, 'EUR', now(), 1, now(), '{M-EU-002}', 'EU', 'market.ticks')"
            " ON CONFLICT (series_id) DO NOTHING")


@main
def test_dbl06_case17_no_wall_setting_no_row(walled_rows):
    assert lib.rows("live_reader", "SELECT series_id FROM live.latest_value") == []


@main
def test_dbl07_case17_the_public_scope_and_the_m001_scope(walled_rows):
    public = {r["series_id"] for r in lib.rows("live_reader", "SELECT series_id FROM live.latest_value", walls="{}")}
    assert set(PUBLIC) <= public and MARK not in public and "MARK-PRT-EU-M002" not in public
    m001 = {r["series_id"] for r in lib.rows("live_reader", "SELECT series_id FROM live.latest_value",
                                              walls="{M-EU-001}")}
    assert set(SERIES) <= m001


@main
def test_dbl08_the_other_mandates_row_is_hidden_from_m001(walled_rows):
    m001 = {r["series_id"] for r in lib.rows("live_reader", "SELECT series_id FROM live.latest_value",
                                              walls="{M-EU-001}")}
    assert "MARK-PRT-EU-M002" not in m001


@main
@pytest.mark.parametrize("statement", [
    "INSERT INTO live.latest_value (series_id, subject_class, subject_id, kind, value, ts, seq, known_at, walls,"
    " residency, source) VALUES ('X', 'Instrument', 'X', 'trade_price', 1, now(), 1, now(), '{}', 'EU', 'market.ticks')",
    "UPDATE live.latest_value SET value = 1",
    "DELETE FROM live.latest_value",
    "ALTER TABLE live.latest_value DISABLE ROW LEVEL SECURITY",
    "ALTER TABLE live.latest_value NO FORCE ROW LEVEL SECURITY",
    "INSERT INTO live.wall (wall_id) VALUES ('M-EU-999')",
])
def test_dbl09_case18_the_reader_cannot_write_or_switch_off_the_filter(statement):
    with lib.connect("live_reader") as connection, pytest.raises(psycopg.Error):
        connection.execute(statement)


@main
def test_dbl09_row_security_off_is_refused_to_the_reader():
    with lib.connect("live_reader") as connection, pytest.raises(psycopg.Error):
        connection.execute("SET row_security = off")
        connection.execute("SELECT * FROM live.latest_value")


@main
def test_dbl09_the_writer_cannot_change_the_wall_list_or_the_region():
    for statement in ("INSERT INTO live.wall (wall_id) VALUES ('M-EU-999')", "UPDATE live.cell SET region = 'US'",
                      "DELETE FROM live.latest_value"):
        with lib.connect("live_writer") as connection, pytest.raises(psycopg.Error):
            connection.execute(statement)


UPSERT = ("INSERT INTO live.latest_value (series_id, subject_class, subject_id, kind, value, unit, ts, seq, known_at,"
          " walls, residency, source) VALUES ('TICK-INS-GL-0060', 'Instrument', 'INS-GL-0060', 'trade_price', %s,"
          " 'EUR', %s, %s, now(), %s, %s, %s) ON CONFLICT (series_id) DO UPDATE SET value = EXCLUDED.value,"
          " ts = EXCLUDED.ts, seq = EXCLUDED.seq WHERE (EXCLUDED.ts, EXCLUDED.seq) > (live.latest_value.ts,"
          " live.latest_value.seq)")


@main
def test_dbl10_a_newer_value_stays_when_an_older_one_follows():
    with lib.connect("live_writer") as connection:
        connection.execute(UPSERT, ("60.10", "2026-12-21T09:15:10Z", 20, [], "EU", "market.ticks"))
        connection.execute(UPSERT, ("60.05", "2026-12-21T09:15:05Z", 10, [], "EU", "market.ticks"))
        connection.execute("UPDATE live.latest_value SET value = 1, ts = '2026-12-21T09:00:00Z', seq = 1"
                           " WHERE series_id = 'TICK-INS-GL-0060'")              # the database keeps the newest too
        row = connection.execute("SELECT value, seq FROM live.latest_value WHERE series_id = 'TICK-INS-GL-0060'").fetchone()
    assert (str(row["value"]), row["seq"]) == ("60.10000000", 20)


@main
@pytest.mark.parametrize("walls,residency,source,message", [
    (None, "EU", "market.ticks", "ifp:missing_wall_tag"),
    ([], "US", "market.ticks", "ifp:wrong_residency"),
    (["M-EU-999"], "EU", "market.ticks", "ifp:unknown_wall"),
    (["RL-EU-01", "M-EU-001"], "EU", "market.ticks", "ifp:walls_not_canonical"),
    ([], "EU", "market.eod_prices", "ifp:unknown_source"),
])
def test_dbl11_a_row_with_missing_or_foreign_tags_is_refused(walls, residency, source, message):
    with lib.connect("live_writer") as connection, pytest.raises(psycopg.errors.IntegrityError) as refused:
        connection.execute(UPSERT.replace("TICK-INS-GL-0060", "TICK-INS-GL-0059").replace("INS-GL-0060", "INS-GL-0059"),
                           ("59.10", "2026-12-21T09:15:10Z", 20, walls, residency, source))
    assert refused.value.diag.message_primary == message


@main
def test_freshness_is_reported_to_the_catalog():
    lib.wait_until(lambda: lib.freshness_calls(), 60, what="a freshness call")
    call = lib.freshness_calls()[-1]
    assert set(call) == {"last_loaded_at", "last_known_at"} and call["last_known_at"] <= call["last_loaded_at"]


# ------------------------------------------------------------------ audit-service down (case 14, TIN-09)


@pytest.mark.audit_down
def test_case14_tin09_audit_down_nothing_committed_not_ready():
    lib.wait_all_committed()
    lib.set_audit("unavailable")
    base = lib.seq_base()
    first = lib.end_offset()
    lib.publish(lib.round_robin(6, base))
    time.sleep(15)
    assert lib.ticks_of(range(base, base + 6)) == []
    assert lib.committed() <= first
    status, body = lib.readyz()
    assert status == 503 and body["checks"]["audit"] is False
    lib.save("audit_down", {"base": base, "first": first})


@pytest.mark.audit_back
def test_case14_after_audit_returns_the_window_is_stored_once():
    state = lib.load("audit_down")
    lib.set_audit("ok")
    end = lib.wait_all_committed(120)
    assert len(lib.ticks_of(range(state["base"], state["base"] + 6))) == 6
    windows = lib.windows_over(state["first"], end - 1)
    assert sum(w["fields"]["ticks_stored"] for w in windows) == 6
    assert len({w["idempotency_key"] for w in windows}) == len(windows)
    assert lib.readyz()[0] == 200


# ------------------------------------------------------------------ live-db down (case 16)


@pytest.mark.live_down
def test_case16_live_db_down_history_committed_offsets_wait():
    base = lib.seq_base()
    first = lib.end_offset()
    messages = lib.round_robin(6, base)
    lib.publish(messages)
    lib.wait_until(lambda: len(lib.ticks_of(range(base, base + 6))) == 6, 90, what="the history to be committed")
    time.sleep(5)
    assert lib.committed() <= first
    lib.save("live_down", {"base": base, "first": first, "messages": messages})


@pytest.mark.live_back
def test_case16_after_live_db_returns_the_latest_values_then_the_offsets():
    state = lib.load("live_down")
    lib.wait_all_committed(120)
    for series in SERIES:
        newest = max((m for m in state["messages"] if m["series_id"] == series), key=lambda m: (m["ts"], m["seq"]))
        assert lib.latest(series)["seq"] >= newest["seq"]


# ------------------------------------------------------------------ a crash after the record commit (case 15, TIN-07)


@pytest.mark.crash_publish
def test_case15_tin07_publish_while_live_db_is_down():
    base = lib.seq_base()
    first = lib.end_offset()
    messages = lib.round_robin(6, base)
    lib.publish(messages)
    lib.wait_until(lambda: len(lib.ticks_of(range(base, base + 6))) == 6, 90, what="the history to be committed")
    assert lib.committed() <= first
    lib.save("crash", {"base": base, "first": first, "messages": messages})


@pytest.mark.crash_check
def test_case15_tin07_after_the_restart_no_duplicate_and_the_latest_values_are_right():
    state = lib.load("crash")
    end = lib.wait_all_committed(180)
    stored = lib.ticks_of(range(state["base"], state["base"] + 6))
    assert len(stored) == 6 and len({(r["series_id"], r["ts"], r["seq"]) for r in stored}) == 6
    windows = lib.windows_over(state["first"], end - 1)
    assert sum(w["fields"]["ticks_duplicate"] for w in windows) >= 6        # read again, stored nothing twice
    for series in SERIES:
        newest = max((m for m in state["messages"] if m["series_id"] == series), key=lambda m: (m["ts"], m["seq"]))
        assert lib.latest(series)["seq"] >= newest["seq"]


# ------------------------------------------------------------------ the broker restarted (TIN-14)


@pytest.mark.broker_check
def test_tin14_after_a_broker_restart_the_consumer_goes_on_from_its_committed_offset():
    committed_before = lib.committed()
    base = lib.seq_base()
    first, last = lib.publish_and_wait(lib.round_robin(6, base))
    assert first >= committed_before
    windows = lib.windows_over(first, last)
    assert sum(w["fields"]["ticks_duplicate"] for w in windows) == 0
    assert min(w["fields"]["first_offset"] for w in windows) >= committed_before
    assert len(lib.ticks_of(range(base, base + 6))) == 6


# ------------------------------------------------------------------ restarts (case 20, DBL-02)


@pytest.mark.restart_check
def test_case20_dbl02_after_restarts_the_migrations_ran_once_and_the_data_stays():
    assert lib.rows("live_owner", "SELECT count(*) AS n FROM live.schema_migration") == [{"n": 1}]
    assert len([e for e in lib.events("release.loaded") if e["service"] == "tick-ingest"]) >= 2
    assert {r["series_id"] for r in lib.rows("live_writer", "SELECT series_id FROM live.latest_value")} >= set(SERIES)
    base = lib.seq_base()
    lib.publish_and_wait(lib.round_robin(6, base))
    assert len(lib.ticks_of(range(base, base + 6))) == 6
