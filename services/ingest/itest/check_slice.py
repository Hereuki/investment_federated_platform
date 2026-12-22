"""Slice check of plan branch 12, run after ingest-batch ran twice (compose.test.yaml).

Prints what record-db holds for M-EU-001 and fails (exit 1) when an expectation is not met."""

import sys

import httpx
import psycopg

FAILED = []


def expect(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        FAILED.append(what)


def q(conn, text, args=()):
    return conn.execute(text, args).fetchall()


def main() -> int:
    owner = psycopg.connect(host="record-db", dbname="record", user="record_owner", password="test-record-owner",
                            autocommit=True)
    holdings = q(owner, "SELECT h.valid_from, count(*), array_agg(DISTINCT h.walls::text) FROM rec.holding h "
                        "JOIN rec.rel_held_in r ON r.src_id = h.id AND r.valid_from = h.valid_from "
                        "WHERE r.dst_id = 'PRT-EU-M001' GROUP BY 1 ORDER BY 1")
    print("holdings of PRT-EU-M001 by valid_from:", holdings)
    expect(holdings and all(w == ["{M-EU-001}"] for _, _, w in holdings), "holdings of M-EU-001 carry walls {M-EU-001}")
    planted = q(owner, "SELECT quantity, weight_pct FROM rec.holding WHERE id = 'HLD-PRT-EU-M001-INS-GL-0001' "
                       "ORDER BY valid_from DESC LIMIT 1")
    expect(planted and str(planted[0][0]) == "457" and str(planted[0][1]) == "3.1", f"planted position {planted}")
    exposures = q(owner, "SELECT e.valid_from, count(*), array_agg(DISTINCT e.walls::text) FROM rec.factor_exposure e "
                         "JOIN rec.rel_exposure_of r ON r.src_id = e.id AND r.valid_from = e.valid_from "
                         "WHERE r.dst_id = 'PRT-EU-M001' GROUP BY 1 ORDER BY 1")
    print("factor exposures of PRT-EU-M001 by valid_from:", exposures)
    dates = [str(d) for d, _, _ in exposures]
    expect(dates == ["2026-12-11", "2026-12-18"], "factor exposures on both planted dates")
    expect(all(w == ["{M-EU-001}"] for _, _, w in exposures), "factor exposures carry walls {M-EU-001}")
    sample = q(owner, "SELECT e.id, e.exposure_value, e.previous_exposure_value, e.weekly_change FROM rec.factor_exposure e "
                      "JOIN rec.rel_exposure_of r ON r.src_id = e.id AND r.valid_from = e.valid_from "
                      "WHERE r.dst_id = 'PRT-EU-M001' AND e.valid_from = '2026-12-18' "
                      "ORDER BY abs(e.weekly_change) DESC LIMIT 3")
    print("largest weekly changes:", sample)
    expect(len(sample) == 3 and all(row[3] is not None for row in sample), "the 2026-12-18 version has its change")
    rejects = q(owner, "SELECT product_id, reason_code, reason_detail, payload->>'holding_id', payload->>'client_id' "
                       "FROM quarantine.rejected_record ORDER BY reject_id")
    for row in rejects:
        print("quarantine:", row)
    codes = sorted(r[1] for r in rejects)
    expect(codes == sorted(["missing_wall_tag", "unknown_wall", "shape_violation", "unresolved_entity",
                            "wrong_residency"]), "exactly the five planted rejects")
    expect(sum(1 for r in rejects if r[0] == "internal.holdings") == 4, "four rejects of internal.holdings")
    expect(any(r[0] == "internal.clients" and r[1] == "wrong_residency" for r in rejects),
           "the US-resident client row was refused")
    batches = q(owner, "SELECT status, count(*) FROM ctl.ingest_batch GROUP BY 1")
    print("batches:", batches)
    expect(batches == [("done", len(q(owner, "SELECT 1 FROM ctl.ingest_batch")))], "every batch is done")
    counts = q(owner, "SELECT source, count(*) FROM (SELECT source FROM rec.holding UNION ALL "
                      "SELECT source FROM rec.factor_exposure UNION ALL SELECT source FROM ts.series_value) x "
                      "GROUP BY 1 ORDER BY 1")
    print("rows by product (holdings, exposures, series):", counts)

    # The second run loaded nothing: one batch per landing file.
    dup = q(owner, "SELECT product_id, landing_file, count(*) FROM ctl.ingest_batch GROUP BY 1, 2 HAVING count(*) > 1")
    expect(dup == [], "the second run loaded nothing again")

    # builder_reader sees only the rows inside its wall scope (data-model.md, 2.6); no scope, no rows.
    reader = psycopg.connect(host="record-db", dbname="record", user="builder_reader",
                             password="test-builder-reader")
    seen = "SELECT count(*) FROM rec.factor_exposure WHERE id LIKE 'FEX-PRT-EU-M001-%%'"
    for scope, want in [(None, 0), ("{}", 0), ("{M-EU-002}", 0), ("{M-EU-001}", 16)]:
        with reader.transaction():
            if scope is not None:
                reader.execute("SELECT set_config('ifp.walls', %s, true)", (scope,))
            got = q(reader, seen)[0][0]
        expect(got == want, f"builder_reader with scope {scope} sees {got} exposures of M-EU-001 (want {want})")
    reader.close()

    # The database barriers hold whatever the loader does (data-model.md, 2.4).
    writer = psycopg.connect(host="record-db", dbname="record", user="ingest_writer",
                             password="test-ingest-writer", autocommit=True)
    for text, code in [
        ("UPDATE rec.holding SET quantity = 1", "permission denied"),
        ("DELETE FROM rec.holding", "permission denied"),
        ("INSERT INTO rec.holding (id, walls, residency, valid_from, known_at, source, batch_id) VALUES "
         "('X', '{M-EU-999}', 'EU', '2026-12-18', now(), 'internal.holdings', 'bat_x')", "ifp:unknown_wall"),
        ("INSERT INTO rec.holding (id, walls, residency, valid_from, known_at, source, batch_id) VALUES "
         "('X', '{}', 'US', '2026-12-18', now(), 'internal.holdings', 'bat_x')", "ifp:wrong_residency"),
        ("INSERT INTO rec.holding (id, residency, valid_from, known_at, source, batch_id) VALUES "
         "('X', 'EU', '2026-12-18', now(), 'internal.holdings', 'bat_x')", "walls"),
        ("INSERT INTO ctl.wall VALUES ('M-EU-999', 'mandate', 'x')", "permission denied"),
    ]:
        try:
            writer.execute(text)
            expect(False, f"refused: {text[:50]}")
        except psycopg.Error as exc:
            expect(code in str(exc), f"refused ({code}): {text[:50]}")

    events = httpx.get("http://fakes:8000/_events").json()
    kinds = [e["event_type"] for e in events]
    opened = kinds.count("ingest.batch.opened")
    print("audit events:", {k: kinds.count(k) for k in sorted(set(kinds))})
    expect(kinds.count("release.loaded") == 2 and opened == kinds.count("ingest.batch.closed") and opened > 0,
           "release.loaded at each run, one opened and one closed event per batch")
    expect(all(e["_assertion_present"] for e in events), "every audit call carries an assertion")
    print("FAILED: " + "; ".join(FAILED) if FAILED else "slice check: all expectations met")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
