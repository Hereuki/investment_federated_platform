"""Level L2: the serving database (DBS-01 to DBS-15) and builds made the way the builder makes
them, on the real record data that ingest-batch loaded (BLD-01 to BLD-13, BLD-22). The builder
container is not running during these steps."""

from __future__ import annotations

import datetime
import os
import threading

import psycopg
import pytest

from app import store
from app.failures import BuildFailed
from app.manifest import sha256_of
from lib import (GEN, MARKERS, SETTINGS, count, make, manifest_of, markers_in, reader, record, record_count,
                 serving, tables_of)

UTC = datetime.timezone.utc


@pytest.fixture(scope="session")
def a():
    """Build A: Risk {M-EU-001}, standing."""
    return make("risk", "eu-m001")


@pytest.fixture(scope="session")
def b():
    """Build B: Risk {M-EU-002}, standing."""
    return make("risk", "eu-m002")


# ------------------------------------------------------------------ DBS: the server after its first start


@pytest.mark.first_start
def test_dbs_01_roles_of_this_server_only():
    with serving("build_verifier") as db:
        roles = {r[0]: (r[1], r[2]) for r in db.execute(
            "SELECT rolname, rolcanlogin, rolsuper FROM pg_roles WHERE rolname !~ '^pg_'").fetchall()}
    assert roles["builder"] == (True, False) and roles["build_verifier"] == (True, False)
    assert roles["build_admin"] == (False, False) and roles["build_owner"] == (False, False)
    for other in ("record_owner", "ingest_writer", "builder_reader", "registry_app", "audit_writer", "live_owner"):
        assert other not in roles
    assert set(roles) <= {"postgres", "builder", "build_verifier", "build_admin", "build_owner"} | {
        r for r in roles if r.startswith("r_")}


@pytest.mark.first_start
@pytest.mark.parametrize("user,password", [("postgres", "SERVING_PG_PASSWORD"), ("build_owner", None),
                                           ("build_admin", None)])
def test_dbs_04_superuser_and_owner_roles_cannot_sign_in(user, password):
    secret = os.environ[password] if password else "throw-away-builder"
    with pytest.raises(psycopg.OperationalError):
        psycopg.connect(host="serving-db-eu", dbname="serving", user=user, password=secret, connect_timeout=10)


@pytest.mark.first_start
def test_dbs_05_server_settings():
    with serving("build_verifier") as db:
        assert db.execute("SHOW max_connections").fetchone()[0] == "200"
        assert db.execute("SELECT count(*) FROM pg_extension WHERE extname = 'vector'").fetchone()[0] == 1


# ------------------------------------------------------------------ BLD-01, 02, 03, 07: what a build holds


@pytest.mark.l2
def test_bld_01_rows_behind_no_wall_and_m001_only_counts_independent(a):
    assert a.contents.data.nodes["n_portfolio"], "the record data is loaded"
    for table in tables_of(a.build_id):
        if table in ("source_stamp", "build_identity", "manifest", "withheld_count"):
            continue
        assert count(a.build_id, table, "NOT (walls <@ ARRAY['M-EU-001']::text[])") == 0, table
    assert count(a.build_id, "n_portfolio", "walls = ARRAY['M-EU-001']::text[]") >= 1
    assert count(a.build_id, "n_issuer", "walls = '{}'") >= 1
    ctx = a.ctx
    for node in GEN.plans["risk"]["nodes"]:
        expected = record_count(node["record_table"], ["M-EU-001"], ctx.as_of, ctx.known_at, ctx.cutoff, ctx.sources)
        assert count(a.build_id, node["build_table"]) == expected, node["build_table"]


@pytest.mark.l2
def test_bld_02_no_marker_of_another_wall_in_tables_or_chunk_text(a):
    others = MARKERS["M-EU-002"] + MARKERS["RL-EU-01"]
    assert markers_in(a.build_id, others) == []
    assert not any(m in c["text"] for c in a.contents.chunks for m in others)
    # the build's own marker is there: the check would see a marker
    assert markers_in(a.build_id, ["710001.11"])


@pytest.mark.l2
def test_bld_03_without_the_builders_own_filter_row_level_security_still_holds():
    unfiltered = make("risk", "eu-m001", scope_filter=False)
    for table in tables_of(unfiltered.build_id):
        if table in ("source_stamp", "build_identity", "manifest", "withheld_count"):
            continue
        assert count(unfiltered.build_id, table, "NOT (walls <@ ARRAY['M-EU-001']::text[])") == 0, table
    assert markers_in(unfiltered.build_id, MARKERS["M-EU-002"] + MARKERS["RL-EU-01"]) == []
    store.drop(SETTINGS, unfiltered.build_id)


@pytest.mark.l2
def test_case_5_ifp_walls_not_set_gives_no_business_row():
    empty = make("risk", "eu-m001", set_scope=False)
    assert sum(len(t) for t in empty.selection.data.nodes.values()) == 0
    assert count(empty.build_id, "n_portfolio") == 0
    store.drop(SETTINGS, empty.build_id)


@pytest.mark.l2
def test_case_7_no_us_row_in_an_eu_build(a):
    for table in tables_of(a.build_id):
        if table in ("source_stamp", "build_identity", "manifest", "withheld_count", "score") or table.startswith("reach_"):
            continue
        assert count(a.build_id, table, "residency NOT IN ('GLOBAL', 'EU')") == 0, table


@pytest.mark.l2
def test_bld_07_point_in_time_restatement():
    holding = "HLD-PRT-FND-GL-0001-INS-GL-0003"
    weights = []
    for known in ("2026-06-30T23:59:59+00:00", "2026-07-15T23:59:59+00:00"):
        built = make("risk", "eu-m001", time_mode="fixed", as_of=datetime.date(2026, 6, 30),
                     known_at=datetime.datetime.fromisoformat(known))
        with serving("build_verifier") as db:
            row = db.execute(f'SELECT weight_pct FROM "{built.build_id}".n_holding WHERE id = %s', (holding,)).fetchone()
        weights.append(str(row[0]) if row else None)
        manifest = manifest_of(built.build_id)
        assert manifest["publish_tests"]["mode"] == "structural" and manifest["time_pair"]["mode"] == "fixed"
        store.drop(SETTINGS, built.build_id)
    assert [w and str(float(w)) for w in weights] == ["4.0", "4.2"]


# ------------------------------------------------------------------ BLD-04: a wrong scope is caught by the verifier


@pytest.mark.l2
def test_bld_04_wrong_scope_fails_the_publish_check():
    wrong = make("risk", "eu-m001", declared_walls=["M-EU-001", "M-EU-002"])
    assert markers_in(wrong.build_id, MARKERS["M-EU-002"])   # out-of-scope rows were copied
    failed = store.structural_db(SETTINGS, wrong.ctx, ["M-EU-001"], wrong.contents.manifest["row_counts"],
                                 wrong.password)
    assert "S1" in failed and "S2" in failed
    store.drop(SETTINGS, wrong.build_id)


@pytest.mark.l2
def test_structural_checks_pass_on_a_correct_build(a, b):
    assert store.structural_db(SETTINGS, a.ctx, ["M-EU-001"], a.contents.manifest["row_counts"], a.password) == []


# ------------------------------------------------------------------ BLD-08, 09; DBS-06 to 13, 15: rights


@pytest.mark.l2
def test_bld_08_dbs_06_07_reader_reads_its_own_schema_only(a, b):
    with reader(a.build_id, a.password) as db:
        assert db.execute("SELECT count(*) FROM n_portfolio").fetchone()[0] >= 1
        for statement in ("INSERT INTO n_portfolio (id, walls, residency, valid_from, known_at, source) "
                          "VALUES ('X', '{}', 'GLOBAL', now(), now(), 'x')",
                          "UPDATE n_portfolio SET name = 'x'", "DELETE FROM n_portfolio",
                          "CREATE TABLE t (id int)", f'CREATE TABLE "{a.build_id}".t (id int)',
                          "DROP TABLE n_portfolio", "TRUNCATE n_portfolio"):
            with pytest.raises(psycopg.Error):
                db.execute(statement)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute(f'SELECT count(*) FROM "{b.build_id}".n_portfolio')


@pytest.mark.l2
def test_bld_09_dbs_08_builder_cannot_change_a_locked_build(a):
    with serving("builder") as db:
        for statement in (f'INSERT INTO "{a.build_id}".n_mandate (id, walls, residency, valid_from, known_at, source) '
                          f"VALUES ('X', '{{}}', 'GLOBAL', now(), now(), 'x')",
                          f'UPDATE "{a.build_id}".n_portfolio SET name = $$x$$',
                          f'DELETE FROM "{a.build_id}".n_portfolio',
                          f'ALTER TABLE "{a.build_id}".n_portfolio ADD COLUMN x int',
                          f'DROP TABLE "{a.build_id}".n_portfolio',
                          f'GRANT SELECT ON ALL TABLES IN SCHEMA "{a.build_id}" TO builder',
                          f'ALTER SCHEMA "{a.build_id}" OWNER TO builder'):
            with pytest.raises(psycopg.Error):
                db.execute(statement)
        with pytest.raises(psycopg.Error):
            db.execute("SELECT ctl.lock_build(%s, %s)", (a.build_id, "x" * 43))   # locked once only


@pytest.mark.l2
def test_dbs_09_check_constraint_refuses_a_row_from_outside_before_the_lock():
    open_build = make("risk", "eu-m001", lock=False)
    with serving("builder") as db:
        with pytest.raises(psycopg.errors.CheckViolation):
            db.execute(f'INSERT INTO "{open_build.build_id}".n_mandate (id, walls, residency, valid_from, known_at, '
                       f"source) VALUES ('MND-X', '{{M-EU-002}}', 'EU', now(), now(), 'internal.mandates')")
    store.drop(SETTINGS, open_build.build_id)


@pytest.mark.l2
def test_dbs_10_verifier_counts_zero_outside_and_cannot_write(a):
    with serving("build_verifier") as db:
        total = 0
        for table in store.walled_tables(db.cursor(), a.build_id):
            total += db.execute(f'SELECT count(*) FROM "{a.build_id}"."{table}" '
                                "WHERE NOT (walls <@ ARRAY['M-EU-001']::text[])").fetchone()[0]
        assert total == 0
        with pytest.raises(psycopg.Error):
            db.execute(f'DELETE FROM "{a.build_id}".n_portfolio')


@pytest.mark.l2
def test_dbs_11_vector_search_own_build_only(a, b):
    with reader(a.build_id, a.password) as db:
        probe = db.execute("SELECT embedding::text FROM chunk LIMIT 1").fetchone()[0]
        rows = db.execute("SELECT chunk_id FROM chunk ORDER BY embedding OPERATOR(public.<=>) %s::public.vector "
                          "LIMIT 5", (probe,)).fetchall()
        assert rows and all(":" in r[0] for r in rows)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute(f'SELECT chunk_id FROM "{b.build_id}".chunk ORDER BY embedding OPERATOR(public.<=>) '
                       "%s::public.vector LIMIT 5", (probe,))
    with serving("build_verifier") as db:
        assert db.execute("SELECT count(*) FROM pg_indexes WHERE schemaname = %s AND indexdef LIKE %s",
                          (a.build_id, "%hnsw%vector_cosine_ops%")).fetchone()[0] == 1


@pytest.mark.l2
def test_bld_10_dbs_12_manifest_and_identity_as_the_reader(a, b):
    with reader(a.build_id, a.password) as db:
        identity = db.execute("SELECT build_id, projection, wall_scope, region, manifest_sha256 FROM build_identity"
                              ).fetchall()
        document, sha = db.execute("SELECT document, sha256 FROM manifest").fetchone()
        withheld = db.execute("SELECT items_outside_view FROM withheld_count").fetchall()
    assert len(identity) == 1 and identity[0][:4] == (a.build_id, "risk", "eu-m001", "EU")
    assert identity[0][4] == sha == sha256_of(document)
    for key in ("build_id", "projection", "wall_scope", "walls", "region", "kind", "time_pair", "data_cutoff",
                "spec_version", "contract_version", "ontology_version", "mapping_version", "policy_version",
                "release", "embedding_model", "embedding_dimensions", "sources", "sources_left_out", "row_counts",
                "synthetic", "resident", "items_outside_view", "publish_tests", "built_at"):
        assert key in document, key
    assert document["mapping_version"].startswith("sha256:") and document["policy_version"].startswith("sha256:")
    assert len(withheld) == 1
    assert a.build_id != b.build_id   # random ids


@pytest.mark.l2
def test_dbs_13_dropping_b_leaves_a_untouched(a):
    c = make("risk", "eu-m002")
    before = count(a.build_id, "n_holding")
    store.drop(SETTINGS, c.build_id)
    with serving("build_verifier") as db:
        assert db.execute("SELECT count(*) FROM pg_namespace WHERE nspname = %s", (c.build_id,)).fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM pg_roles WHERE rolname = %s", ("r_" + c.build_id[2:],)).fetchone()[0] == 0
    assert count(a.build_id, "n_holding") == before


@pytest.mark.l2
def test_dbs_14_connections_of_a_full_cell_stay_below_200(a, b):
    held, errors = [], []

    def one(fn):
        try:
            held.append(fn())
        except Exception as exc:  # noqa: BLE001
            errors.append(type(exc).__name__)

    work = [lambda: reader(a.build_id, a.password)] * 8 + [lambda: reader(b.build_id, b.password)] * 8
    work += [lambda: serving("builder")] * 15 + [lambda: serving("build_verifier")] * 16
    threads = [threading.Thread(target=one, args=(fn,)) for fn in work]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    try:
        assert errors == [] and len(held) == 47
        with serving("build_verifier") as db:
            assert db.execute("SELECT count(*) FROM pg_stat_activity WHERE datname = 'serving'").fetchone()[0] >= 47
    finally:
        for conn in held:
            conn.close()


@pytest.mark.l2
def test_dbs_15_statistics_of_another_build_but_no_row_content(a, b):
    with reader(a.build_id, a.password) as db:
        # row-count estimates of the catalog: visible, accepted and written down (README, "Known")
        db.execute("SELECT reltuples FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                   "WHERE n.nspname = %s", (b.build_id,)).fetchall()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute(f'SELECT name FROM "{b.build_id}".n_portfolio')


# ------------------------------------------------------------------ BLD-11, 12, 13, 22: stamps and counts


@pytest.mark.l2
def test_bld_11_synthetic_stamp(a):
    assert a.contents.identity["synthetic"] is True and manifest_of(a.build_id)["synthetic"] is True

    def one_not_synthetic(items):
        items[0]["synthetic"] = False

    not_synthetic = make("risk", "eu-m001", patch_items=one_not_synthetic)
    with serving("build_verifier") as db:
        identity = db.execute(f'SELECT synthetic FROM "{not_synthetic.build_id}".build_identity').fetchone()[0]
        stamped = db.execute(f'SELECT count(*) FROM "{not_synthetic.build_id}".source_stamp WHERE NOT synthetic'
                             ).fetchone()[0]
    assert identity is False and stamped == 1 and manifest_of(not_synthetic.build_id)["synthetic"] is False
    store.drop(SETTINGS, not_synthetic.build_id)


@pytest.mark.l2
def test_bld_12_two_agents_one_model_different_chunks(a):
    trading = make("trading", "eu-m001")
    risk_texts = {c["chunk_id"]: c["text"] for c in a.contents.chunks}
    trading_texts = {c["chunk_id"]: c["text"] for c in trading.contents.chunks}
    assert set(risk_texts) != set(trading_texts)
    assert {c.split(":")[0] for c in risk_texts} != {c.split(":")[0] for c in trading_texts}
    assert manifest_of(a.build_id)["embedding_model"] == manifest_of(trading.build_id)["embedding_model"] == \
        "BAAI/bge-small-en-v1.5"
    store.drop(SETTINGS, trading.build_id)


@pytest.mark.l2
def test_bld_13_depth_and_row_cap(a):
    with serving("build_verifier") as db:
        deepest = db.execute(f'SELECT max(depth) FROM "{a.build_id}".reach_portfolio_issuer').fetchone()[0]
        macro = db.execute(f'SELECT max(depth) FROM "{a.build_id}".reach_portfolio_macro').fetchone()[0]
    assert deepest == 3 and (macro is None or macro <= 4)   # at most the depths of the spec
    with pytest.raises(BuildFailed) as refused:
        make("risk", "eu-m001", row_cap=10)
    assert refused.value.code == "row_cap_exceeded"
    with serving("builder") as db:   # the schema it began is dropped by the worker; here by hand
        for (build_id,) in db.execute("SELECT build_id FROM ctl.list_builds() WHERE NOT locked").fetchall():
            store.drop(SETTINGS, build_id)


@pytest.mark.l2
def test_bld_22_withheld_count_equals_an_independent_count(a):
    ctx = a.ctx
    plan = GEN.plans["risk"]
    tables = [(n["record_table"], "id") for n in plan["nodes"]] + [(e["record_table"], "src_id, dst_id")
                                                                   for e in plan["edges"]]
    every, inside = 0, 0
    for table, key in tables:
        every += record_count(table, None, ctx.as_of, ctx.known_at, ctx.cutoff, ctx.sources, key)
        inside += record_count(table, ["M-EU-001"], ctx.as_of, ctx.known_at, ctx.cutoff, ctx.sources, key)
    assert a.contents.items_outside_view == every - inside > 0
    with serving("build_verifier") as db:
        assert db.execute(f'SELECT items_outside_view FROM "{a.build_id}".withheld_count').fetchone()[0] == every - inside


@pytest.mark.l2
def test_dbr_16_the_builder_reports_overlapping_versions(a):
    """No component checks for overlapping valid periods (DBR-16); the builder counts versions of
    one entity in force on the same day and logs the number (never the rows)."""
    assert a.selection.overlapping_versions >= 0


# ------------------------------------------------------------------ DBS-02: after a restart


@pytest.mark.restart_check
def test_dbs_02_builds_intact_after_a_restart():
    builds = store.list_builds(SETTINGS)
    assert len([b for b in builds if b["locked"]]) >= 2
    with serving("build_verifier") as db:
        for b in builds:
            if not b["locked"]:
                continue
            document, sha = db.execute(f'SELECT document, sha256 FROM "{b["build_id"]}".manifest').fetchone()
            assert sha == sha256_of(document)
            for table, rows in document["row_counts"].items():
                assert db.execute(f'SELECT count(*) FROM "{b["build_id"]}"."{table}"').fetchone()[0] == rows


# ------------------------------------------------------------------ BLD-05: the two-wall row (runs last)


@pytest.mark.twowall
def test_bld_05_a_row_behind_two_walls_only_in_a_scope_holding_both():
    hid = "HLD-PRT-EU-M001-TWO-WALLS"
    with record("ingest_writer") as db:
        if not db.execute("SELECT 1 FROM rec.holding WHERE id = %s", (hid,)).fetchone():
            db.execute("INSERT INTO rec.holding (id, quantity, weight_pct, walls, residency, valid_from, known_at, "
                       "source, batch_id) VALUES (%s, 1, 0.1, '{M-EU-001,M-EU-002}', 'EU', '2026-01-01', "
                       "'2026-01-01T00:00:00Z', 'internal.holdings', 'bat_' || repeat('0', 32))", (hid,))
            db.execute("INSERT INTO rec.rel_held_in (src_id, dst_id, walls, residency, valid_from, known_at, source, "
                       "batch_id) VALUES (%s, 'PRT-EU-M001', '{M-EU-001,M-EU-002}', 'EU', '2026-01-01', "
                       "'2026-01-01T00:00:00Z', 'internal.holdings', 'bat_' || repeat('0', 32))", (hid,))
    one, two = make("risk", "eu-m001"), make("risk", "eu-m002")
    both = make("risk", "eu-m001", walls=["M-EU-001", "M-EU-002"])
    try:
        assert count(one.build_id, "n_holding", "id = %s", (hid,)) == 0
        assert count(two.build_id, "n_holding", "id = %s", (hid,)) == 0
        assert count(both.build_id, "n_holding", "id = %s", (hid,)) == 1
        assert count(both.build_id, "e_held_in", "src_id = %s", (hid,)) == 1
        # derived rows that used it carry both walls
        assert count(both.build_id, "reach_portfolio_issuer", "dst_id = %s AND walls @> ARRAY['M-EU-001','M-EU-002']",
                     (hid,)) == 1
    finally:
        for built in (one, two, both):
            store.drop(SETTINGS, built.build_id)
