"""Fills one small Risk build schema for the L2 case of translated_sql: the tables of the builder's
plan (as translate.schema_ddl makes them, under the build's own name), a few rows, the build's
identity row and the build's reader r_<hex> with its search_path, as data-model.md 3.1 says."""

from __future__ import annotations

import json
import os

import psycopg

import sys

sys.path.insert(0, "/app")
import translate  # noqa: E402

BUILD = "b_0123456789abcdef0123456789abcdef"
READER = "r_" + BUILD[2:]
TAGS = ("walls", "residency", "valid_from", "valid_to", "known_at", "source")


def tags(valid_to=None):
    return (["M-EU-001"], "EU", "2026-12-01", valid_to, "2026-12-18T06:00:00Z", "internal.holdings")


ROWS = {
    "n_fund": [("FND-T-1", {"currency": "EUR", "name": "Test Fund One", "registration_number": "R1"}),
               ("FND-T-2", {"currency": "EUR", "name": "Test Fund Two", "registration_number": None})],
    "n_portfolio": [("PRT-T-1", {"currency": "EUR", "name": "Portfolio One", "nav_amount": "100.00"}),
                    ("PRT-T-2", {"currency": "EUR", "name": "Portfolio Two", "nav_amount": "50.00"})],
    "n_instrument": [("INS-T-1", {"currency": "EUR", "instrument_type": "equity", "name": "Cobalt Test AG"})],
    "n_mandate": [("MND-T-1", {"name": "Mandate One"})],
    "n_benchmark": [("BMK-T-1", {"currency": "EUR", "name": "Test Index"})],
    # an id with characters an address must encode, and a holding with an end date
    "n_holding": [("HLD-1", {"quantity": "100", "weight_pct": "4.5"}),
                  ("HLD 2/x#y", {"quantity": "7", "weight_pct": "3.25"}),
                  ("HLD-3", {"quantity": "1", "weight_pct": "1.0"})],
}
EDGES = {
    "e_has_portfolio": [("FND-T-1", "PRT-T-1"), ("FND-T-2", "PRT-T-2")],
    "e_has_mandate_portfolio": [("MND-T-1", "PRT-T-1")],
    "e_benchmarked_against": [("PRT-T-1", "BMK-T-1")],
    "e_held_in": [("HLD-1", "PRT-T-1"), ("HLD 2/x#y", "PRT-T-1"), ("HLD-3", "PRT-T-2")],
    "e_holds_instrument": [("HLD-1", "INS-T-1"), ("HLD 2/x#y", "INS-T-1"), ("HLD-3", "INS-T-1")],
}


def main() -> None:
    plan = json.load(open("/app/generated/builder/risk.plan.json", encoding="utf-8"))
    columns = {n["build_table"]: [c["name"] for c in n["columns"]] for n in plan["nodes"]}
    with psycopg.connect(host=os.environ["DB_HOST"], dbname="postgres", user="postgres",
                         password=os.environ["DB_PASSWORD"], autocommit=True) as db:
        for statement in translate.schema_ddl(plan):
            db.execute(statement.replace(f'"{translate.SCHEMA}"', f'"{BUILD}"'))
        for table, rows in ROWS.items():
            names = columns[table]
            for row_id, values in rows:
                valid_to = "2026-12-31" if row_id.startswith("HLD 2") else None
                cols = ["id"] + names + list(TAGS)
                vals = [row_id] + [values.get(n) for n in names] + list(tags(valid_to))
                db.execute(f'INSERT INTO "{BUILD}"."{table}" ({", ".join(chr(34) + c + chr(34) for c in cols)}) '
                           f'VALUES ({", ".join(["%s"] * len(vals))})', vals)
        for table, pairs in EDGES.items():
            for src, dst in pairs:
                db.execute(f'INSERT INTO "{BUILD}"."{table}" (src_id, dst_id, walls, residency, valid_from, valid_to, '
                           f"known_at, source) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)", (src, dst) + tags())
        db.execute(f'INSERT INTO "{BUILD}".build_identity (build_id, projection, wall_scope, region, as_of, known_at, '
                   "cutoff, synthetic, resident, manifest_sha256) VALUES (%s, 'risk', 'eu-m001', 'EU', '2026-12-18', "
                   "'2026-12-18T18:00:00Z', '2026-12-18T18:00:00Z', true, false, %s)", (BUILD, "0" * 64))
        db.execute(f"CREATE ROLE {READER} LOGIN PASSWORD %s".replace("%s", "'" + os.environ["READER_PASSWORD"] + "'"))
        db.execute(f'GRANT USAGE ON SCHEMA "{BUILD}" TO {READER}')
        db.execute(f'GRANT SELECT ON ALL TABLES IN SCHEMA "{BUILD}" TO {READER}')
        db.execute(f'ALTER ROLE {READER} SET search_path = "{BUILD}"')
        db.execute(f"ALTER ROLE {READER} SET default_transaction_read_only = on")
    print("fixture: build", BUILD, "filled")


if __name__ == "__main__":
    main()
