"""The record database server (docs/test-plans/db-record.md): DBR-01, DBR-04 to DBR-14, DBR-16
and DBR-17 against record-db-eu after the first load. DBR-02 and DBR-03 are steps of
checks/l2.sh (restart; health before and after the first start); DBR-15 is in test_main.py."""

import psycopg
import pytest

import rec

pytestmark = pytest.mark.main

RECORD_ROLES = {"record_owner", "ingest_writer", "tick_writer", "builder_reader", "steward_ro", "steward_allwalls"}
OTHER_ROLES = {"audit_owner", "audit_writer", "catalog_owner", "catalog_app", "registry_owner", "builder",
               "live_owner", "portal_owner", "keycloak"}


def insert_holding(connection, *, walls="{M-EU-001}", residency="EU", hid="HLD-TEST-0001", source="internal.holdings",
                   valid_from="2026-12-01", known_at="2026-12-01T00:00:00Z"):
    connection.execute(
        "INSERT INTO rec.holding (id, quantity, weight_pct, walls, residency, valid_from, known_at, source, batch_id)"
        " VALUES (%s, 1, 1.0, %s, %s, %s, %s, %s, 'bat_test')", (hid, walls, residency, valid_from, known_at, source))


def test_dbr01_the_record_roles_and_database_and_no_other_server_roles():
    roles = {r["rolname"] for r in rec.sql("SELECT rolname FROM pg_roles WHERE rolname !~ '^pg_'")}
    assert RECORD_ROLES <= roles
    assert not roles & OTHER_ROLES
    assert roles - RECORD_ROLES == {"postgres"}
    databases = {r["datname"] for r in rec.sql("SELECT datname FROM pg_database")}
    assert databases == {"postgres", "template0", "template1", "record"}
    assert rec.one("SELECT current_setting('ifp.region')", role="ingest_writer") == "EU"
    for role in RECORD_ROLES:
        assert rec.one("SHOW statement_timeout", role=role) == "1min"


def test_dbr04_the_superuser_cannot_sign_in_over_the_network():
    import os

    with pytest.raises(psycopg.OperationalError):
        rec.connect("postgres", pw=os.environ["RECORD_PG_PASSWORD"], dbname="postgres")
    with pytest.raises(psycopg.OperationalError):
        rec.connect("ingest_writer", pw="a wrong password")
    with pytest.raises(psycopg.OperationalError):
        rec.connect("ingest_writer", dbname="postgres")  # no right to connect elsewhere


def test_dbr05_server_settings():
    version = rec.one("SHOW server_version_num")
    assert 180000 <= int(version) < 190000
    assert rec.one("SELECT count(*) FROM pg_available_extensions WHERE name = 'vector'") == 1


def test_dbr06_walls_or_residency_null_is_refused():
    with rec.connect("ingest_writer") as connection:
        with pytest.raises(psycopg.errors.NotNullViolation) as refused:
            insert_holding(connection, walls=None)
        assert refused.value.diag.column_name == "walls"
        # residency NULL: the tag trigger (BEFORE INSERT) refuses it before the NOT NULL check
        with pytest.raises(psycopg.errors.IntegrityError) as refused:
            insert_holding(connection, residency=None)
        assert refused.value.diag.message_primary == "ifp:wrong_residency" or refused.value.sqlstate == "23502"
        # no default: a row that does not name walls at all is refused too
        with pytest.raises(psycopg.errors.NotNullViolation):
            connection.execute("INSERT INTO rec.issuer (id, name, residency, valid_from, known_at, source, batch_id)"
                               " VALUES ('ISS-T', 'x', 'EU', '2026-01-01', now(), 'reference.issuers', 'bat_t')")


def test_dbr07_an_unregistered_wall_is_refused():
    with rec.connect("ingest_writer") as connection:
        for walls, message in (("{M-EU-999}", "ifp:unknown_wall"), ("{M-US-001}", "ifp:unknown_wall"),
                               ("{M-EU-002,M-EU-001}", "ifp:walls_not_canonical"),
                               ("{M-EU-001,M-EU-001}", "ifp:walls_not_canonical")):
            with pytest.raises(psycopg.errors.CheckViolation) as refused:
                insert_holding(connection, walls=walls)
            assert refused.value.diag.message_primary == message, walls


def test_contract_case_9a_ingest_writer_cannot_register_a_wall():
    with rec.connect("ingest_writer") as connection:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute("INSERT INTO ctl.wall (wall_id, kind, label) VALUES ('M-EU-999', 'mandate', 'x')")
        with pytest.raises(psycopg.errors.CheckViolation) as refused:
            insert_holding(connection, walls="{M-EU-999}")
        assert refused.value.diag.message_primary == "ifp:unknown_wall"


def test_dbr08_residency_us_in_the_eu_server_is_refused():
    for role in ("ingest_writer",):
        with rec.connect(role) as connection, pytest.raises(psycopg.errors.CheckViolation) as refused:
            insert_holding(connection, residency="US")
        assert refused.value.diag.message_primary == "ifp:wrong_residency"
    with rec.connect("tick_writer") as connection, pytest.raises(psycopg.errors.CheckViolation) as refused:
        connection.execute("INSERT INTO ts.tick (series_id, subject_class, subject_id, kind, ts, seq, value, walls,"
                           " residency, known_at, source, batch_id) VALUES ('TICK-X', 'Instrument', 'INS-GL-0001',"
                           " 'trade_price', now(), 1, 1, '{}', 'US', now(), 'market.ticks', 'win_x')")
    assert refused.value.diag.message_primary == "ifp:wrong_residency"


def test_dbr09_writers_cannot_update_delete_or_truncate():
    statements = {
        "ingest_writer": ["UPDATE rec.holding SET weight_pct = 0", "DELETE FROM rec.holding", "TRUNCATE rec.holding",
                          "UPDATE ts.series_value SET value = 0", "DELETE FROM ts.series_value"],
        "tick_writer": ["UPDATE ts.tick SET value = 0", "DELETE FROM ts.tick", "TRUNCATE ts.tick"],
    }
    before = rec.one("SELECT count(*) FROM rec.holding")
    for role, items in statements.items():
        with rec.connect(role) as connection:
            for statement in items:
                with pytest.raises(psycopg.Error) as refused:
                    connection.execute(statement)
                assert refused.value.sqlstate in ("42501", "23001"), (role, statement)
    assert rec.one("SELECT count(*) FROM rec.holding") == before


def test_dbr10_dbr11_builder_reader_sees_only_its_scope():
    with rec.connect("builder_reader") as connection:
        assert connection.execute("SELECT count(*) AS n FROM rec.holding").fetchone()["n"] == 0  # no scope: nothing
        with connection.transaction():
            connection.execute("SET LOCAL ifp.walls = '{M-EU-001}'")
            walls = {tuple(r["walls"]) for r in connection.execute("SELECT DISTINCT walls FROM rec.holding")}
            assert walls == {("M-EU-001",), ()}
        with connection.transaction():
            connection.execute("SET LOCAL ifp.walls = '{}'")
            assert {tuple(r["walls"]) for r in connection.execute("SELECT DISTINCT walls FROM rec.holding")} == {()}
    # DBR-11: a row behind both mandates is hidden from {M-EU-001} (written on the scratch server)
    rec.reset_scratch()
    landing = rec.make_landing([])
    assert rec.ingest(landing) == 0  # migrations, walls, products; nothing to load
    with rec.connect("ingest_writer", rec.SCRATCH) as connection:
        insert_holding(connection, walls="{M-EU-001,M-EU-002}", hid="HLD-BOTH")
        insert_holding(connection, walls="{M-EU-001}", hid="HLD-ONE")
    with rec.connect("builder_reader", rec.SCRATCH) as connection:
        for scope, seen in (("{M-EU-001}", ["HLD-ONE"]), ("{M-EU-001,M-EU-002}", ["HLD-BOTH", "HLD-ONE"])):
            with connection.transaction():
                connection.execute("SELECT set_config('ifp.walls', %s, true)", (scope,))
                assert [r["id"] for r in connection.execute("SELECT id FROM rec.holding ORDER BY id")] == seen


def test_dbr12_builder_reader_cannot_switch_off_row_level_security_or_change_role():
    with rec.connect("builder_reader") as connection:
        for statement in ("ALTER TABLE rec.holding DISABLE ROW LEVEL SECURITY", "SET row_security = off",
                          "SET ROLE record_owner", "SET ROLE steward_allwalls"):
            try:
                connection.execute(statement)
            except psycopg.Error:
                continue
            # SET row_security = off is allowed as a setting, but then a query that RLS would
            # filter fails instead of showing rows.
            with pytest.raises(psycopg.Error):
                connection.execute("SELECT count(*) FROM rec.holding")
            connection.execute("RESET row_security")


def test_dbr13_steward_ro_sees_no_walled_row_and_not_the_quarantine():
    assert rec.one("SELECT count(*) FROM rec.holding WHERE walls <> '{}'", role="steward_ro") == 0
    assert rec.one("SELECT count(*) FROM rec.holding", role="steward_ro") > 0
    assert rec.one("SELECT count(*) FROM stw.holding WHERE walls <> '{}'", role="steward_ro") == 0
    with rec.connect("steward_ro") as connection, pytest.raises(psycopg.errors.InsufficientPrivilege):
        connection.execute("SELECT 1 FROM stw.rejected_record")
    assert rec.one("SELECT count(*) FROM rec.holding WHERE walls <> '{}'", role="steward_allwalls") == 40


def test_dbr14_ingest_writer_rights_are_those_of_data_model_2_1():
    """DBR-14 says "SELECT on the record tables: refused, it may only insert". The contract
    (data-model.md 2.1) gives ingest_writer INSERT and SELECT on rec.* and ts.series_value: entity
    resolution and the duplicate check read them. The contract wins; what is checked is that it has
    no other right: not the quarantine, not the steward views, not the migration bookkeeping, not
    ts.tick, and no change of the walls."""
    assert rec.one("SELECT count(*) FROM rec.holding", role="ingest_writer") > 0
    with rec.connect("ingest_writer") as connection:
        for statement in ("SELECT 1 FROM quarantine.rejected_record", "SELECT 1 FROM stw.holding",
                          "SELECT 1 FROM ctl.schema_migration", "SELECT 1 FROM ts.tick",
                          "UPDATE ctl.wall SET label = 'x'", "DELETE FROM ctl.data_product",
                          "CREATE TABLE rec.mine (x int)"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                connection.execute(statement)


def test_dbr16_no_overlapping_periods_is_reported_as_a_data_check_failure():
    """DBR-16: the PostgreSQL 18 "no overlapping periods" key used as a data check on a
    per-entity slice (design 3.3): a slice with overlapping validity is refused (SQLSTATE 23P01).
    The slice is made from rec.rel_classified_as on the scratch server."""
    rec.reset_scratch()
    assert rec.ingest(rec.make_landing([])) == 0
    with rec.connect("ingest_writer", rec.SCRATCH) as connection:
        for valid_from, valid_to in (("2026-01-01", "2026-07-01"), ("2026-06-01", None)):
            connection.execute(
                "INSERT INTO rec.rel_classified_as (src_id, dst_id, walls, residency, valid_from, valid_to, known_at,"
                " source, batch_id) VALUES ('ISS-T', 'SEC-A1a', '{}', 'GLOBAL', %s, %s, now(),"
                " 'reference.sector_classification', 'bat_t')", (valid_from, valid_to))
    with rec.connect("record_owner", rec.SCRATCH) as connection:
        connection.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
        connection.execute("CREATE TEMP TABLE slice (src_id text, dst_id text, valid daterange,"
                           " PRIMARY KEY (src_id, valid WITHOUT OVERLAPS))")
        with pytest.raises(psycopg.errors.ExclusionViolation):
            connection.execute("INSERT INTO slice SELECT src_id, dst_id, daterange(valid_from, valid_to)"
                               " FROM rec.rel_classified_as WHERE src_id = 'ISS-T'")


def test_dbr17_a_tick_in_a_month_without_partition_lands_in_the_default_partition():
    with rec.connect("tick_writer") as connection:
        connection.execute("INSERT INTO ts.tick (series_id, subject_class, subject_id, kind, ts, seq, value, walls,"
                           " residency, known_at, source, batch_id) VALUES ('TICK-T', 'Instrument', 'INS-GL-0001',"
                           " 'trade_price', '2031-03-01T10:00:00Z', 1, 1, '{}', 'EU', now(), 'market.ticks', 'win_t')"
                           " ON CONFLICT DO NOTHING")
    assert rec.one("SELECT count(*) FROM ts.tick_default WHERE series_id = 'TICK-T'") == 1
