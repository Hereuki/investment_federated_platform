"""After the platform's own ingest-batch-eu ran once on record-db-eu with the landing files of the
platform's generators (step "main" of checks/l2.sh): ING-01, ING-03, ING-04, ING-09, ING-10,
ING-11, ING-14, ING-16, ING-20, DPR-16 and the slice check of branch 12."""

import datetime
import json
import os

import psycopg
import pytest

import rec
from conftest import save

pytestmark = pytest.mark.main

# demo-world.md, section 6: record rows per cell after the first load ("Rows").
GRAPH_ROWS = {
    "reference.issuers": 60, "reference.security_master": 274, "reference.sector_classification": 141,
    "reference.funds": 38, "reference.fund_holdings": 186, "reference.officers": 150, "reference.risk_factors": 8,
    "reference.regional_funds": 15, "alternative.esg_scores": 120, "alternative.supply_chain": 220,
    "alternative.macro_linkages": 68, "internal.clients": 6, "internal.mandates": 22, "internal.holdings": 120,
    "internal.engagements": 39, "internal.deal_events": 4, "derived.factor_exposures": 96,
}
SERIES_POINTS = {"market.eod_prices": 2700, "market.factor_returns": 240, "market.macro_series": 96}
BATCH_PRODUCTS = sorted(list(GRAPH_ROWS) + list(SERIES_POINTS))


def rows_by_source() -> dict:
    counts: dict[str, int] = {}
    for table in rec.rec_tables():
        for row in rec.sql(f"SELECT source, count(*) AS n FROM {table} GROUP BY source"):
            counts[row["source"]] = counts.get(row["source"], 0) + row["n"]
    return counts


def landing_files() -> list[tuple]:
    out = []
    for product in BATCH_PRODUCTS:
        for item in rec.manifest(product)["files"]:
            out.append((product, item["name"], item["rows"], item["sha256"]))
    return out


def test_the_first_run_ended_with_code_0_and_state_is_saved():
    """checks/l2.sh checked the exit code; here the state the later steps compare with."""
    save("main", {"by_source": rows_by_source(),
                  "series": rec.one("SELECT count(*) FROM ts.series_value"),
                  "batches": rec.one("SELECT count(*) FROM ctl.ingest_batch"),
                  "quarantine": rec.one("SELECT count(*) FROM quarantine.rejected_record"),
                  "max_recorded": rec.one("SELECT max(recorded_at) FROM rec.holding")})


def test_ing01_one_done_batch_per_landing_file_with_the_manifest_counts():
    """ING-01: row counts per file equal the generators' manifests; every file one done batch."""
    batches = {(b["product_id"], b["landing_file"]): b for b in rec.sql("SELECT * FROM ctl.ingest_batch")}
    expected = landing_files()
    assert len(batches) == len(expected) == rec.one("SELECT count(*) FROM ctl.ingest_batch")
    for product, name, rows, sha in expected:
        batch = batches[(product, name)]
        assert batch["status"] == "done" and batch["file_sha256"] == sha, (product, name)
        assert batch["rows_read"] == rows, (product, name)
        assert batch["rows_accepted"] + batch["rows_rejected"] == rows, (product, name)


def test_ing01_record_rows_per_product_are_the_budget_of_demo_world():
    """ING-01: demo-world.md section 6: 1,567 graph rows and 3,036 series points per cell."""
    by_source = rows_by_source()
    assert by_source == GRAPH_ROWS
    assert sum(by_source.values()) == 1567
    series = {row["source"]: row["n"] for row in rec.sql("SELECT source, count(*) AS n FROM ts.series_value GROUP BY source")}
    assert series == SERIES_POINTS and sum(series.values()) == 3036


def test_ing01_every_row_has_all_seven_tags():
    for table in rec.rec_tables():
        bad = rec.one(f"SELECT count(*) FROM {table} WHERE walls IS NULL OR residency IS NULL OR valid_from IS NULL"
                      f" OR known_at IS NULL OR recorded_at IS NULL OR source IS NULL OR batch_id IS NULL"
                      f" OR residency NOT IN ('GLOBAL', 'EU') OR retracted")
        assert bad == 0, table
        orphan = rec.one(f"SELECT count(*) FROM {table} t WHERE NOT EXISTS (SELECT 1 FROM ctl.ingest_batch b"
                         f" WHERE b.batch_id = t.batch_id AND b.product_id = t.source AND b.status = 'done')")
        assert orphan == 0, table
    assert rec.one("SELECT count(*) FROM ts.series_value WHERE walls <> '{}' OR residency <> 'GLOBAL'") == 0


def test_the_five_planted_rejects_and_nothing_else():
    """demo-world.md 7.5: one row per reason; 4 for internal.holdings, 1 for internal.clients."""
    rows = rec.sql("SELECT product_id, target_table, source_row, reason_code, reason_detail, payload"
                   " FROM quarantine.rejected_record ORDER BY reason_code")
    assert sorted(r["reason_code"] for r in rows) == sorted(
        ["missing_wall_tag", "unknown_wall", "wrong_residency", "shape_violation", "unresolved_entity"])
    by_reason = {r["reason_code"]: r for r in rows}
    assert by_reason["missing_wall_tag"]["payload"]["holding_id"] == "HLD-PRT-EU-M001-INS-GL-0050"
    assert by_reason["unknown_wall"]["payload"]["holding_id"] == "HLD-PRT-EU-M999-INS-GL-0051"
    assert by_reason["wrong_residency"]["payload"]["client_id"] == "CLI-EU-0099"
    assert by_reason["shape_violation"]["payload"]["holding_id"] == "HLD-PRT-EU-M001-INS-GL-0053"
    assert by_reason["shape_violation"]["reason_detail"] == "holdings.weight_pct.range"
    assert by_reason["unresolved_entity"]["payload"]["holding_id"] == "HLD-PRT-EU-M002-INS-GL-9999"
    assert by_reason["unresolved_entity"]["reason_detail"] == "rec.instrument"
    assert by_reason["wrong_residency"]["target_table"] == "rec.client"
    assert {r["target_table"] for r in rows if r["product_id"] == "internal.holdings"} == {"rec.holding"}
    rejected = {r["product_id"]: r["n"] for r in rec.sql(
        "SELECT product_id, sum(rows_rejected) AS n FROM ctl.ingest_batch GROUP BY product_id HAVING sum(rows_rejected) > 0")}
    assert rejected == {"internal.holdings": 4, "internal.clients": 1}


def test_ing03_ing09_refused_rows_are_in_no_record_table():
    """ING-03 (unknown wall), ING-09 (a broken shape check) and the other three: absent everywhere."""
    for holding in ("HLD-PRT-EU-M001-INS-GL-0050", "HLD-PRT-EU-M999-INS-GL-0051", "HLD-PRT-EU-M001-INS-GL-0053",
                    "HLD-PRT-EU-M002-INS-GL-9999"):
        assert rec.one("SELECT count(*) FROM rec.holding WHERE id = %s", (holding,)) == 0
        for table in ("rec.rel_held_in", "rec.rel_holds_instrument"):
            assert rec.one(f"SELECT count(*) FROM {table} WHERE src_id = %s", (holding,)) == 0
    assert rec.one("SELECT count(*) FROM rec.holding WHERE 'M-EU-999' = ANY(walls)") == 0


def test_ing09_the_closed_event_counts_the_refused_rows():
    closed = [e for e in rec.audit_events("ingest.batch.closed") if e["fields"]["rows_rejected"]]
    holdings = [e for e in closed if e["fields"]["rejects_by_reason"].get("shape_violation")]
    assert len(holdings) == 1
    assert holdings[0]["fields"]["rejects_by_reason"] == {"missing_wall_tag": 1, "unknown_wall": 1,
                                                          "shape_violation": 1, "unresolved_entity": 1}


def test_ing04_the_us_resident_row_is_refused_by_ingestion_and_by_the_database():
    """ING-04: CLI-EU-0099 is quarantined, not stored; written directly as ingest_writer, the
    database refuses it (ifp:wrong_residency)."""
    assert rec.one("SELECT count(*) FROM rec.client WHERE id = 'CLI-EU-0099'") == 0
    assert rec.one("SELECT count(*) FROM rec.client WHERE residency = 'US'") == 0
    with rec.connect("ingest_writer") as connection, pytest.raises(psycopg.errors.CheckViolation) as refused:
        connection.execute(
            "INSERT INTO rec.client (id, name, walls, residency, valid_from, known_at, source, batch_id)"
            " VALUES ('CLI-EU-0099', 'x', '{M-EU-001}', 'US', '2025-07-01', now(), 'internal.clients', 'bat_x')")
    assert refused.value.diag.message_primary == "ifp:wrong_residency"


def test_ing10_the_restated_holding_has_three_rows():
    """ING-10 on the demo data (case P1): 4.0, then 4.2 with a later known_at, then 4.5."""
    rows = rec.sql("SELECT weight_pct, valid_from, known_at FROM rec.holding WHERE id = 'HLD-PRT-FND-GL-0001-INS-GL-0003'"
                   " ORDER BY known_at")
    assert [str(r["weight_pct"]) for r in rows] == ["4.0", "4.2", "4.5"]


def test_dbr15_point_in_time_selection_on_the_restatement():
    """DBR-15 and demo-world.md 7.2: the selection rule of data-model.md 2.8, as builder_reader."""
    rule = ("WITH known AS (SELECT DISTINCT ON (id, valid_from) * FROM rec.holding"
            " WHERE known_at <= %(k)s AND recorded_at <= now() AND source = ANY(%(s)s)"
            " ORDER BY id, valid_from, known_at DESC, recorded_at DESC, row_id DESC)"
            " SELECT DISTINCT ON (id) weight_pct FROM known WHERE NOT retracted AND valid_from <= %(a)s"
            " AND (valid_to IS NULL OR valid_to > %(a)s) AND id = 'HLD-PRT-FND-GL-0001-INS-GL-0003'"
            " ORDER BY id, valid_from DESC")
    sources = ["reference.fund_holdings"]
    with rec.connect("builder_reader") as connection:
        def weight(as_of, known_at):
            with connection.transaction():
                connection.execute("SET LOCAL ifp.walls = '{}'")
                row = connection.execute(rule, {"k": known_at, "a": as_of, "s": sources}).fetchone()
            return None if row is None else str(row["weight_pct"])
        assert weight("2026-06-30", "2026-06-30T23:59:59Z") == "4.0"
        assert weight("2026-06-30", "2026-07-15T23:59:59Z") == "4.2"
        assert weight("2026-09-29", "2026-12-18T23:59:59Z") == "4.2"
        assert weight("2026-12-18", "2026-12-18T23:59:59Z") == "4.5"
        assert weight("2026-06-29", "2026-12-18T23:59:59Z") is None


def test_ing11_update_and_delete_as_ingest_writer_are_refused():
    """ING-11 (and DBR-09 for ingest_writer): the trigger refuses, whatever the right."""
    with rec.connect("ingest_writer") as connection:
        for statement in ("UPDATE rec.holding SET weight_pct = 0 WHERE id = 'HLD-PRT-EU-M001-INS-GL-0001'",
                          "DELETE FROM rec.holding WHERE id = 'HLD-PRT-EU-M001-INS-GL-0001'",
                          "TRUNCATE rec.holding"):
            with pytest.raises(psycopg.Error) as refused:
                connection.execute(statement)
            assert refused.value.sqlstate in ("23001", "42501"), statement
    # even the owner, who holds every right: row-level security gives it no row to change, and
    # the statement trigger refuses TRUNCATE
    with rec.connect("record_owner") as connection:
        assert connection.execute("UPDATE rec.holding SET weight_pct = 0").rowcount == 0
        assert connection.execute("DELETE FROM rec.holding").rowcount == 0
        with pytest.raises(psycopg.Error) as refused:
            connection.execute("TRUNCATE rec.holding")
        assert refused.value.diag.message_primary == "ifp:append_only"
    assert rec.one("SELECT count(*) FROM rec.holding WHERE weight_pct = 0") == 0


def test_ing14_the_quarantine_is_all_walls_data():
    """ING-14: builder_reader and steward_ro cannot read it; steward_allwalls reads it through
    stw.rejected_record only."""
    for role in ("builder_reader", "steward_ro", "ingest_writer", "tick_writer"):
        with rec.connect(role) as connection, pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute("SELECT count(*) FROM quarantine.rejected_record")
    for role in ("builder_reader", "steward_ro"):
        with rec.connect(role) as connection, pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute("SELECT count(*) FROM stw.rejected_record")
    assert rec.one("SELECT count(*) FROM stw.rejected_record", role="steward_allwalls") == 5
    with rec.connect("steward_allwalls") as connection, pytest.raises(psycopg.errors.InsufficientPrivilege):
        connection.execute("SELECT count(*) FROM quarantine.rejected_record")


def test_ing16_the_catalog_holds_every_product_lineage_quality_and_freshness():
    """ING-16: one START and one COMPLETE per batch (product run), with the declared inputs;
    quality and freshness of every loaded product."""
    products = {r["product_id"]: r for r in rec.catalog_sql("SELECT * FROM cat.data_product")}
    assert len(products) == 21 and all(p["synthetic"] for p in products.values())
    batches = rec.sql("SELECT batch_id, product_id, landing_file FROM ctl.ingest_batch WHERE status = 'done'")
    events = rec.catalog_sql("SELECT run_id, event_type, job_name, inputs, outputs FROM cat.lineage_event")
    by_run = {}
    for event in events:
        by_run.setdefault(event["run_id"], []).append(event)
    from app.catalog import run_id
    for batch in batches:
        mine = by_run[run_id(batch["batch_id"])]
        assert sorted(e["event_type"] for e in mine) == ["COMPLETE", "START"]
        for event in mine:
            assert event["job_name"] == f"ingest.{batch['product_id']}"
            # the catalog keeps the dataset names (namespace ifp.eu checked on the way in)
            assert event["inputs"][0] == f"landing:{batch['product_id']}/{batch['landing_file']}"
            assert event["outputs"] == [f"product:{batch['product_id']}"]
    exposures = [e for e in events if e["job_name"] == "ingest.derived.factor_exposures"]
    assert set(exposures[0]["inputs"]) >= {"product:internal.holdings", "product:internal.mandates",
                                                           "product:market.factor_returns",
                                                           "product:reference.security_master"}
    scores = {r["product_id"]: r for r in rec.catalog_sql("SELECT * FROM cat.quality_score")}
    assert sorted(scores) == BATCH_PRODUCTS
    assert str(scores["alternative.esg_scores"]["score"]) == "0.950"
    assert str(scores["alternative.esg_scores"]["target"]) == "0.980"
    assert (scores["alternative.esg_scores"]["checks_passed"], scores["alternative.esg_scores"]["checks_failed"]) == (57, 3)
    below = [p for p, s in scores.items() if s["score"] < s["target"]]
    assert below == ["alternative.esg_scores"], "the only product below its target (demo-world.md 7.6)"
    fresh = {r["product_id"]: r for r in rec.catalog_sql("SELECT * FROM cat.freshness WHERE last_loaded_at IS NOT NULL")}
    assert sorted(fresh) == BATCH_PRODUCTS
    assert fresh["internal.holdings"]["last_known_at"] == datetime.datetime(2026, 9, 30, 18, tzinfo=datetime.timezone.utc)


def test_the_audit_trail_has_release_loaded_and_one_pair_per_batch():
    assert len(rec.audit_events("release.loaded")) >= 1
    opened = rec.audit_events("ingest.batch.opened")
    closed = rec.audit_events("ingest.batch.closed")
    batches = {b["batch_id"] for b in rec.sql("SELECT batch_id FROM ctl.ingest_batch")}
    assert {e["fields"]["batch_id"] for e in opened} == batches == {e["fields"]["batch_id"] for e in closed}
    by_id = {e["event_id"]: e for e in opened}
    for event in closed:
        assert by_id[event["pair_of"]]["fields"]["batch_id"] == event["fields"]["batch_id"]
        assert event["outcome"] == "ok" and event["fields"]["status"] == "done"
    assert set(opened[0]["fields"]) == {"batch_id", "product_id", "landing_file", "file_sha256", "contract_version"}
    assert set(closed[0]["fields"]) == {"batch_id", "status", "rows_read", "rows_accepted", "rows_rejected",
                                       "rejects_by_reason", "quality_score"}


def test_contract_case_25_no_row_content_in_the_audit_fields():
    text = json.dumps(rec.audit_events(None))
    for value in ("HLD-PRT-EU-M001-INS-GL-0001", "Lindqvist", "WALLMARK", "RESMARK", "CLI-EU-0099"):
        assert value not in text


def test_ing20_every_wall_is_registered_and_the_empty_set_only_where_allowed():
    """ING-20: every member of every walls value is a registered wall; {} only on products whose
    rule allows it (none, or rows)."""
    registered = {r["wall_id"] for r in rec.sql("SELECT wall_id FROM ctl.wall")}
    assert registered == {"M-EU-001", "M-EU-002", "RL-EU-01"}
    allows_empty = {pid for pid, plan in _plans().items() if plan["walls"]["kind"] in ("none", "rows")}
    for table in rec.rec_tables() + ["ts.series_value"]:
        for row in rec.sql(f"SELECT DISTINCT source, walls FROM {table}"):
            assert set(row["walls"]) <= registered, (table, row)
            if row["walls"] == []:
                assert row["source"] in allows_empty, (table, row["source"])


def _plans() -> dict:
    out = {}
    folder = os.path.join(rec.GENERATED, "ingest")
    for name in os.listdir(folder):
        with open(os.path.join(folder, name), encoding="utf-8") as handle:
            data = json.load(handle)
        out[data["product"]] = data
    return out


def test_slice_check_m_eu_001_holdings_and_exposures_behind_their_wall():
    """Branch 12's slice check: the holdings and factor exposures of M-EU-001 are in record-db
    with walls {M-EU-001}; the US-resident row was refused."""
    holdings = [r for r in rec.landing_file("internal.holdings", "holdings.jsonl") if r["mandate_id"] == "M-EU-001"
                and r["holding_id"] != "HLD-PRT-EU-M001-INS-GL-0053"]
    exposures = [r for r in rec.landing_file("derived.factor_exposures", "exposures.jsonl") if r["mandate_id"] == "M-EU-001"]
    assert rec.one("SELECT count(*) FROM rec.holding WHERE walls = '{M-EU-001}'") == len(holdings) == 20
    assert rec.one("SELECT count(*) FROM rec.factor_exposure WHERE walls = '{M-EU-001}'") == len(exposures) == 16
    assert rec.one("SELECT count(*) FROM rec.rel_held_in WHERE walls = '{M-EU-001}' AND dst_id = 'PRT-EU-M001'") == 20
    assert rec.one("SELECT count(*) FROM rec.rel_exposure_of WHERE walls = '{M-EU-001}' AND dst_id = 'PRT-EU-M001'") == 16
    assert rec.one("SELECT count(*) FROM rec.holding WHERE walls = '{M-EU-002}'") == 20
    assert rec.one("SELECT count(*) FROM rec.holding WHERE walls && '{M-EU-001}' AND walls <> '{M-EU-001}'") == 0
    assert rec.one("SELECT count(*) FROM quarantine.rejected_record WHERE reason_code = 'wrong_residency'"
                   " AND payload->>'client_id' = 'CLI-EU-0099'") == 1


def test_dpr16_every_product_is_registered_synthetic_and_each_build_sees_all_synthetic():
    """DPR-16: every product registered; "all synthetic?" for each demo build's sources: yes."""
    folder = "/app/fixtures/builder"
    plans = [name for name in sorted(os.listdir(folder)) if name.endswith(".plan.json")]
    assert len(plans) == 5
    for name in plans:
        with open(os.path.join(folder, name), encoding="utf-8") as handle:
            sources = json.load(handle)["sources"]
        answer = rec.catalog_get("projection-builder", "/v1/source-stamps", {"products": ",".join(sources)})
        assert answer.status_code == 200, (name, answer.text)
        items = answer.json()["items"]
        assert sorted(i["data_product"] for i in items) == sorted(sources)
        assert all(i["synthetic"] is True for i in items), name
