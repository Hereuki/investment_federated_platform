"""The hand-made fixture of the L2 tests (test plan "Test data"): run once by the service
`fixture` of compose.test.yaml before the Ontop containers start.

serving-db (the real ifp/postgres, role "serving"): build schemas made as the builder makes them
(signed in as `builder`, the layout of data-model.md 3.3 from the builder's plan, then
`ctl.lock_build` gives the schema to build_owner and makes the reader r_<hex>):
  - build A: Risk, eu-m001, the slice build, with hand-made rows;
  - build B: Risk, eu-m002, other rows and a marker;
  - one build with no business rows per other contract (CMP-16).

record-db (the real ifp/postgres, role "record"): the generated record migrations, applied as
ingest-batch applies them, and a few rows behind no wall and behind a wall (ONT-18).
"""

from __future__ import annotations

import json
import os
import sys

from psycopg import sql

from ifp_common.migrate import apply_migrations

import l2lib as L

TYPES = {"text": "text", "numeric": "numeric", "bigint": "bigint", "date": "date"}
TAGS = "walls text[] NOT NULL, residency text NOT NULL, valid_from date NOT NULL, valid_to date, known_at timestamptz NOT NULL, source text NOT NULL"


def plan(projection: str) -> dict:
    return json.loads((L.GENERATED / "builder" / f"{projection}.plan.json").read_text(encoding="utf-8"))


def ddl(build_id: str, projection: str, walls: list[str]) -> list[sql.Composed]:
    """The node and edge tables of the projection and build_identity (data-model.md, 3.3)."""
    schema = sql.Identifier(build_id)
    check = sql.SQL("CONSTRAINT walls_in_scope CHECK (walls <@ ARRAY[{}]::text[])").format(
        sql.SQL(", ").join(sql.Literal(w) for w in walls))
    out = [sql.SQL("CREATE SCHEMA {}").format(schema)]
    spec = plan(projection)
    for node in spec["nodes"]:
        columns = sql.SQL("").join(sql.SQL(", {} {}").format(sql.Identifier(c["name"]), sql.SQL(TYPES[c["type"]]))
                                   for c in node["columns"])
        out.append(sql.SQL("CREATE TABLE {}.{} (id text PRIMARY KEY{}, {}, {})").format(
            schema, sql.Identifier(node["build_table"]), columns, sql.SQL(TAGS), check))
    for edge in spec["edges"]:
        columns = sql.SQL("").join(sql.SQL(", {} {}").format(sql.Identifier(a["name"]), sql.SQL(TYPES[a["type"]]))
                                   for a in edge.get("attributes", []))
        out.append(sql.SQL(
            "CREATE TABLE {s}.{t} (src_id text NOT NULL REFERENCES {s}.{f}, dst_id text NOT NULL REFERENCES {s}.{to}"
            "{cols}, weight double precision NOT NULL DEFAULT 1, {tags}, {check}, PRIMARY KEY (src_id, dst_id))").format(
            s=schema, t=sql.Identifier(edge["build_table"]), f=sql.Identifier(edge["from"]),
            to=sql.Identifier(edge["to"]), cols=columns, tags=sql.SQL(TAGS), check=check))
    out.append(sql.SQL(
        "CREATE TABLE {}.build_identity (one_row boolean PRIMARY KEY DEFAULT true CHECK (one_row), "
        "build_id text NOT NULL, projection text NOT NULL, wall_scope text NOT NULL, region text NOT NULL, "
        "as_of date NOT NULL, known_at timestamptz NOT NULL, cutoff timestamptz NOT NULL, synthetic boolean NOT NULL, "
        "resident boolean NOT NULL, manifest_sha256 text NOT NULL)").format(schema))
    return out


def node(db, build_id, table, row: dict, walls):
    row = dict(row, walls=walls, residency="EU", valid_from=L.VALID_FROM, known_at=L.KNOWN, source="internal.l2")
    db.execute(sql.SQL("INSERT INTO {}.{} ({}) VALUES ({})").format(
        sql.Identifier(build_id), sql.Identifier(table), sql.SQL(", ").join(map(sql.Identifier, row)),
        sql.SQL(", ").join(sql.Placeholder() * len(row))), list(row.values()))


def edge(db, build_id, table, src, dst, walls, **attributes):
    node(db, build_id, table, dict(src_id=src, dst_id=dst, **attributes), walls)


def risk_rows(db, build_id, walls, portfolio, suffix, exposures, fund_name):
    node(db, build_id, "n_mandate", {"id": f"MAN-{suffix}", "name": f"Mandate {suffix}"}, walls)
    node(db, build_id, "n_portfolio", {"id": portfolio, "name": f"Portfolio {suffix}", "currency": "EUR",
                                       "nav_amount": "125000000.00"}, walls)
    edge(db, build_id, "e_has_mandate_portfolio", f"MAN-{suffix}", portfolio, walls)
    node(db, build_id, "n_benchmark", {"id": f"BMK-{suffix}", "name": f"Benchmark {suffix}", "currency": "EUR"}, walls)
    edge(db, build_id, "e_benchmarked_against", portfolio, f"BMK-{suffix}", walls)
    for code, name, value, previous in exposures:
        factor = f"RF-{code}"
        node(db, build_id, "n_risk_factor", {"id": factor, "code": code, "name": name}, walls)
        exposure = f"FEX-{suffix}-{code}"
        node(db, build_id, "n_factor_exposure", {"id": exposure, "exposure_value": value,
                                                 "previous_exposure_value": previous,
                                                 "weekly_change": f"{float(value) - float(previous):.2f}"}, walls)
        edge(db, build_id, "e_exposure_of", exposure, portfolio, walls)
        edge(db, build_id, "e_to_factor", exposure, factor, walls)
    fund, instrument, issuer = f"FND-{suffix}", f"INS-{suffix}-1", f"ISS-{suffix}-1"
    node(db, build_id, "n_fund", {"id": fund, "name": fund_name, "currency": "EUR"}, walls)
    edge(db, build_id, "e_has_portfolio", fund, portfolio, walls)
    node(db, build_id, "n_issuer", {"id": issuer, "name": f"Issuer {suffix}", "country_code": "DE"}, walls)
    node(db, build_id, "n_instrument", {"id": instrument, "name": f"Instrument {suffix} ordinary shares",
                                        "instrument_type": "equity", "currency": "EUR"}, walls)
    edge(db, build_id, "e_issued_by", instrument, issuer, walls)
    for number, weight in ((1, "4.5"), (2, "2.0")):
        holding = f"HLD-{suffix}-{number}"
        node(db, build_id, "n_holding", {"id": holding, "quantity": str(1000 * number), "weight_pct": weight}, walls)
        edge(db, build_id, "e_held_in", holding, portfolio, walls)
        edge(db, build_id, "e_holds_instrument", holding, instrument, walls, weight=float(weight) / 100)


def make_build(build_id: str, projection: str, wall_scope: str, walls: list[str], fill=None) -> None:
    with L.serving("builder") as db:
        exists = db.execute("SELECT 1 FROM pg_namespace WHERE nspname = %s", (build_id,)).fetchone()
        if exists:
            return  # a second run of the fixture keeps what is there
        with db.transaction():
            for statement in ddl(build_id, projection, walls):
                db.execute(statement)
            if fill:
                fill(db)
            db.execute(sql.SQL(
                "INSERT INTO {}.build_identity (build_id, projection, wall_scope, region, as_of, known_at, cutoff, "
                "synthetic, resident, manifest_sha256) VALUES (%s, %s, %s, %s, %s, %s, %s, true, true, %s)").format(
                sql.Identifier(build_id)),
                (build_id, projection, wall_scope, L.REGION, "2026-12-18", L.KNOWN, L.KNOWN, "sha256:" + "0" * 64))
        db.execute("SELECT ctl.lock_build(%s, %s)", (build_id, L.reader_password(build_id)))
    print(f"fixture: build {build_id} ({projection}, {wall_scope}) locked", flush=True)


def serving_builds() -> None:
    def fill_a(db):
        risk_rows(db, L.BUILD_A, ["M-EU-001"], L.PORTFOLIO_A, "EU-M001", [
            ("MOM", "Momentum", "0.42", "0.30"), ("VAL", "Value", "-0.10", "0.05"),
            ("SIZE", "Size", "0.20", "0.21"), ("QUAL", "Quality", "0.33", "0.10")], "Aurora Europe Equity Fund")
        for number in range(L.PAD_HOLDINGS):
            node(db, L.BUILD_A, "n_holding", {"id": f"HLD-PAD-{number:04d}", "quantity": "1", "weight_pct": "0.1"},
                 ["M-EU-001"])

    def fill_b(db):
        risk_rows(db, L.BUILD_B, ["M-EU-002"], L.PORTFOLIO_B, "EU-M002", [
            ("MOM", "Momentum", "0.05", "0.50"), ("CARRY", "Carry", "0.70", "0.20")], L.MARKER_B)

    make_build(L.BUILD_A, "risk", "eu-m001", ["M-EU-001"], fill_a)
    make_build(L.BUILD_B, "risk", "eu-m002", ["M-EU-002"], fill_b)
    for contract, projection, build_id in L.CMP16:
        if build_id != L.BUILD_A:
            make_build(build_id, projection, "eu-public", [])



def record_rows() -> None:
    folder = L.GENERATED / "db" / "record"
    applied = apply_migrations(host=L.RECORD, dbname="record", user="record_owner",
                               password=os.environ["IFP_PW_RECORD_OWNER"], folder=str(folder),
                               lock_key=7810, schema="ctl")
    print(f"fixture: record migrations applied: {applied}", flush=True)
    with L.record("record_owner") as db:
        db.execute("INSERT INTO ctl.wall VALUES ('M-EU-001', 'mandate', 'Mandate M-EU-001') ON CONFLICT DO NOTHING")
    with L.record("ingest_writer") as db:
        db.execute("INSERT INTO ctl.data_product VALUES ('internal.l2', 'internal', true, true, '1.0.0') "
                   "ON CONFLICT DO NOTHING")
        if db.execute("SELECT count(*) FROM rec.fund WHERE id LIKE 'FND-L2-%'").fetchone()[0]:
            return
        for ident, name, walls, residency in (("FND-L2-PUBLIC", "Public Fund L2", [], "GLOBAL"),
                                              ("FND-L2-WALLED", "Walled Fund L2", ["M-EU-001"], "EU")):
            db.execute("INSERT INTO rec.fund (id, name, currency, walls, residency, valid_from, known_at, source, batch_id) "
                       "VALUES (%s, %s, 'EUR', %s, %s, '2026-01-01', '2026-01-01T00:00:00Z', 'internal.l2', "
                       "'bat_' || repeat('0', 32))", (ident, name, walls, residency))
        db.execute("INSERT INTO quarantine.rejected_record (batch_id, product_id, target_table, source_row, reason_code, "
                   "reason_detail, payload) VALUES ('bat_' || repeat('0', 32), 'internal.l2', 'rec.fund', 7, "
                   "'unknown_wall', 'l2', '{\"id\": \"FND-L2-REJECTED\"}')")
    print("fixture: record rows written", flush=True)


def main() -> int:
    record_rows()
    serving_builds()
    return 0


if __name__ == "__main__":
    sys.exit(main())
