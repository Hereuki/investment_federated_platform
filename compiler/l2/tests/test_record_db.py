"""CMP-13 (fix C6): apply the generated migrations to an empty record database, then again.

Also tries the guarantees of data-model.md, 2.4 and 2.5 on the tables the migrations made: a row
without walls, an unknown wall, a wrong residency, walls out of order, a change of a row, and what
the builder's and the stewards' roles see.
"""

from __future__ import annotations

import datetime
import json
import os
import pathlib

import psycopg
import pytest

from ifp_common.migrate import apply_migrations

HOST = os.environ["RECORD_DB_HOST"]
FOLDER = pathlib.Path("/app/migrations")
MANIFEST = json.loads((FOLDER / "manifest.json").read_text(encoding="utf-8"))
KNOWN = datetime.datetime(2026, 9, 30, 18, tzinfo=datetime.timezone.utc)


def connect(role: str):
    return psycopg.connect(host=HOST, dbname="record", user=role, password=os.environ[f"IFP_PW_{role.upper()}"],
                           autocommit=True)


def apply() -> list[str]:
    return apply_migrations(host=HOST, dbname="record", user="record_owner",
                            password=os.environ["IFP_PW_RECORD_OWNER"], folder=str(FOLDER), lock_key=7810, schema="ctl")


@pytest.fixture(scope="module", autouse=True)
def migrated():
    first = apply()
    with connect("record_owner") as db:
        db.execute("INSERT INTO ctl.wall VALUES ('M-EU-001', 'mandate', 'Mandate M-EU-001') ON CONFLICT DO NOTHING")
        db.execute("INSERT INTO ctl.wall VALUES ('M-EU-002', 'mandate', 'Mandate M-EU-002') ON CONFLICT DO NOTHING")
    with connect("ingest_writer") as db:
        db.execute("INSERT INTO ctl.data_product VALUES ('internal.holdings', 'internal', true, true, '1.0.0') "
                   "ON CONFLICT DO NOTHING")
    return first


def test_cmp13_the_first_run_applies_every_file(migrated):
    assert migrated == [entry["file"] for entry in MANIFEST["migrations"]]


def test_cmp13_the_second_run_changes_nothing():
    with connect("record_owner") as db:
        before = db.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema IN "
                            "('ctl', 'rec', 'ts', 'quarantine', 'stw')").fetchone()[0]
    assert apply() == []
    with connect("record_owner") as db:
        after = db.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema IN "
                           "('ctl', 'rec', 'ts', 'quarantine', 'stw')").fetchone()[0]
    assert before == after


def test_cmp13_the_tables_exist():
    creates = MANIFEST["migrations"][1]["creates"]
    terms = [t for t in creates if "." not in t]
    with connect("record_owner") as db:
        rec = {r[0] for r in db.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'rec'")}
        stw = {r[0] for r in db.execute("SELECT table_name FROM information_schema.views WHERE table_schema = 'stw'")}
    assert len(rec) == len(terms)
    assert {"holding", "rel_held_in", "factor_exposure", "rel_supplies_to"} <= rec
    assert stw == rec | {"rejected_record"}


def _holding(db, walls, residency="EU", ident="HLD-T-1", valid_from="2026-09-30"):
    db.execute(
        "INSERT INTO rec.holding (id, quantity, weight_pct, walls, residency, valid_from, known_at, source, batch_id) "
        "VALUES (%s, 1, 3.1, %s, %s, %s, %s, 'internal.holdings', 'bat_' || repeat('0', 32))",
        (ident, walls, residency, valid_from, KNOWN))


@pytest.mark.parametrize(("walls", "residency", "message"), [
    (None, "EU", "null value"),
    (["M-XX-999"], "EU", "ifp:unknown_wall"),
    (["M-EU-002", "M-EU-001"], "EU", "ifp:walls_not_canonical"),
    (["M-EU-001"], "US", "ifp:wrong_residency"),
])
def test_ep1_refuses_a_bad_row(walls, residency, message):
    with connect("ingest_writer") as db, pytest.raises(psycopg.Error) as caught:
        _holding(db, walls, residency, ident=f"HLD-BAD-{message[-6:]}")
    assert message in str(caught.value)


def test_ep1_accepts_good_rows_and_forbids_changes():
    with connect("ingest_writer") as db:
        _holding(db, ["M-EU-001"], ident="HLD-T-1")
        _holding(db, [], residency="GLOBAL", ident="HLD-T-2")
        with pytest.raises(psycopg.Error):
            db.execute("UPDATE rec.holding SET quantity = 2 WHERE id = 'HLD-T-1'")
        with pytest.raises(psycopg.Error):
            db.execute("DELETE FROM rec.holding WHERE id = 'HLD-T-1'")


def test_rls_builder_sees_its_scope_only():
    with connect("builder_reader") as db:
        with db.transaction():
            db.execute("SET LOCAL ifp.walls = '{M-EU-001}'")
            seen = {r[0] for r in db.execute("SELECT id FROM rec.holding WHERE id LIKE 'HLD-T-%'")}
        assert seen == {"HLD-T-1", "HLD-T-2"}
        with db.transaction():
            db.execute("SET LOCAL ifp.walls = '{}'")
            seen = {r[0] for r in db.execute("SELECT id FROM rec.holding WHERE id LIKE 'HLD-T-%'")}
        assert seen == {"HLD-T-2"}
        outside = db.execute("SELECT ctl.count_outside_scope(ARRAY['rec.holding'], '{}'::text[], '2026-12-18', now(), now())")
        assert outside.fetchone()[0] >= 1


def test_rls_stewards():
    with connect("steward_ro") as db:
        seen = {r[0] for r in db.execute("SELECT id FROM stw.holding WHERE id LIKE 'HLD-T-%'")}
        assert seen == {"HLD-T-2"}
        with pytest.raises(psycopg.Error):
            db.execute("SELECT * FROM stw.rejected_record")
    with connect("steward_allwalls") as db:
        seen = {r[0] for r in db.execute("SELECT id FROM stw.holding WHERE id LIKE 'HLD-T-%'")}
        assert seen == {"HLD-T-1", "HLD-T-2"}
        db.execute("SELECT count(*) FROM stw.rejected_record")
