"""The steward route's L2 (branch 46), phase by phase (run.sh runs each marker once, in order):

    setup     the record database: generated migrations, walls, products, a small fixture record
              with walled rows (marker WALLMARK-T46-P7Q2) and a quarantine row; the test keys
    loader    STL-07, STL-08, STL-09, jobs cases 40 and 41: the loaders as each role, real RLS
    instance  the steward_ro instance a: ONT-52, ONT-18, ONT-57, ONT-58 to ONT-82, ONT-53 (the
              function half), ONT-54 (a text that passes guard 1 and fails EXPLAIN), ONT-56
    role      ONT-50: a copy stamped steward_allwalls put into the steward_ro instance's sub-path
    reload    ONT-51 (one instance, the limit of one Neo4j at a time): a newer steward_ro copy is
              loaded into a after the failure; the stamp moves
    allwalls  the all-walls instance: ONT-48 and ONT-05
"""

from __future__ import annotations

import csv
import json
import os
import shutil
import time

import pytest

from conftest import (BATCH, MARKER, QUARANTINE_MARKER, connect, loader_settings, make_keys, session)

RO, ALL = "/copy-ro", "/copy-allwalls"


def read_copy(folder: str) -> str:
    text = []
    for name in sorted(os.listdir(folder)):
        with open(os.path.join(folder, name), encoding="utf-8") as handle:
            text.append(handle.read())
    return "\n".join(text)


# ------------------------------------------------------------------ setup


@pytest.mark.setup
def test_setup_the_record_and_the_keys():
    from ifp_common.migrate import apply_migrations

    apply_migrations(host=os.environ["RECORD_DB_HOST"], dbname="record", user="record_owner",
                     password=os.environ["IFP_PW_RECORD_OWNER"], folder="/app/generated/db/record",
                     lock_key=4646, schema="ctl", connect_wait_seconds=120)
    with connect("record_owner", os.environ["IFP_PW_RECORD_OWNER"]) as db:
        db.execute("INSERT INTO ctl.wall (wall_id, kind, label) VALUES ('M-EU-001', 'mandate', 'Mandate EU 001') "
                   "ON CONFLICT DO NOTHING")
        db.execute("INSERT INTO ctl.data_product (product_id, family, synthetic, records_availability, contract_version) "
                   "VALUES ('ref.issuers', 'reference', true, true, '1.0.0') ON CONFLICT DO NOTHING")
    with connect("ingest_writer", os.environ["IFP_PW_INGEST_WRITER"]) as db:
        for ident, name, walls in (("ISS-T46-0001", "Aurora Robotics", "{}"), ("ISS-T46-0002", "Halcyon Metals", "{}"),
                                   ("ISS-T46-0003", "Cobalt Lines", "{}"), ("ISS-T46-0004", "Delta Foods", "{}"),
                                   ("ISS-T46-0005", "Ember Grid", "{}"), ("ISS-T46-0009", MARKER, "{M-EU-001}")):
            db.execute("INSERT INTO rec.issuer (id, name, walls, residency, valid_from, known_at, source, batch_id) "
                       "VALUES (%s, %s, %s, 'GLOBAL', '2026-01-01', '2026-01-01T00:00:00Z', 'ref.issuers', %s)",
                       (ident, name, walls, BATCH))
        for src, dst, walls in (("ISS-T46-0001", "ISS-T46-0002", "{}"), ("ISS-T46-0002", "ISS-T46-0003", "{}"),
                                ("ISS-T46-0003", "ISS-T46-0004", "{}"), ("ISS-T46-0004", "ISS-T46-0005", "{}"),
                                ("ISS-T46-0001", "ISS-T46-0009", "{}"), ("ISS-T46-0009", "ISS-T46-0001", "{M-EU-001}")):
            db.execute("INSERT INTO rec.rel_supplies_to (src_id, dst_id, revenue_share_pct, walls, residency, valid_from,"
                       " known_at, source, batch_id) VALUES (%s, %s, 12.5, %s, 'GLOBAL', '2026-01-01',"
                       " '2026-01-01T00:00:00Z', 'ref.issuers', %s)", (src, dst, walls, BATCH))
        db.execute("INSERT INTO quarantine.rejected_record (batch_id, product_id, target_table, source_row, reason_code,"
                   " reason_detail, payload) VALUES (%s, 'ref.issuers', 'rec.issuer', 7, 'missing_wall_tag', NULL, %s)",
                   (BATCH, json.dumps({"name": QUARANTINE_MARKER})))
    make_keys()


# ------------------------------------------------------------------ loader


@pytest.mark.loader
def test_stl07_jobs40_the_steward_ro_copy():
    from app.job import run

    assert run(loader_settings("steward_ro", RO)) == 0
    folder = os.path.join(RO, "a", "copy")
    stamp = json.load(open(os.path.join(folder, "stamp.json")))
    assert stamp["role"] == "steward_ro", "current_user of the loader's session"
    assert stamp["batch"] == BATCH and stamp["recorded_up_to"]
    text = read_copy(folder)
    assert MARKER not in text and "ISS-T46-0009" not in text, "no walled row, and no relationship to one"
    assert QUARANTINE_MARKER not in text and not os.path.exists(os.path.join(folder, "nodes_RejectedRecord.csv"))
    assert stamp["row_counts"]["Issuer"] == 5 and stamp["row_counts"]["SUPPLIES_TO"] == 4
    assert os.listdir(os.path.join(RO, "b")) == []


@pytest.mark.loader
def test_jobs41_a_second_run_with_nothing_new_writes_nothing():
    from app.job import run

    before = sorted(os.listdir(os.path.join(RO, "a", "copy")))
    assert run(loader_settings("steward_ro", RO)) == 0
    assert os.listdir(os.path.join(RO, "b")) == [] and sorted(os.listdir(os.path.join(RO, "a", "copy"))) == before


@pytest.mark.loader
def test_stl08_the_steward_allwalls_copy():
    from app.job import run

    # loaded_at has whole seconds, and an instance loads only a copy strictly newer than the one
    # it holds: this copy must be stamped after the steward_ro copy, or ONT-50 below never makes
    # the instance try it (the role check is the load's step 1).
    time.sleep(1.2)
    assert run(loader_settings("steward_allwalls", ALL)) == 0
    folder = os.path.join(ALL, "a", "copy")
    stamp = json.load(open(os.path.join(folder, "stamp.json")))
    assert stamp["role"] == "steward_allwalls"
    text = read_copy(folder)
    assert MARKER in text and QUARANTINE_MARKER in text
    assert stamp["row_counts"]["Issuer"] == 6 and stamp["row_counts"]["RejectedRecord"] == 1


@pytest.mark.loader
def test_stl09_the_ro_loader_wired_with_the_allwalls_credential(tmp_path):
    """The stamp read from the database says steward_allwalls: exit 2, nothing written."""
    import psycopg

    from app import job

    for instance in ("a", "b"):
        os.makedirs(tmp_path / instance)
    settings = loader_settings("steward_ro", str(tmp_path))

    def wrong_wiring():
        db = psycopg.connect(host=os.environ["RECORD_DB_HOST"], dbname="record", user="steward_allwalls",
                             password=os.environ["T46_PW_STEWARD_ALLWALLS"], connect_timeout=10)
        db.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        db.read_only = True
        return db

    assert job.run(settings, connector=wrong_wiring) == 2
    assert os.listdir(tmp_path / "a") == [] and os.listdir(tmp_path / "b") == []


# ------------------------------------------------------------------ the steward_ro instance


@pytest.mark.instance
def test_ont52_the_steward_load_sequence(steward_a):
    status = steward_a.wait("ready")
    stamp = json.load(open(os.path.join(RO, "a", "copy", "stamp.json")))
    assert status["load_stamp"] == {k: stamp[k] for k in ("role", "loaded_at", "batch", "recorded_up_to")}
    assert (status["mode"], status["load_step"], status["generation"]) == ("steward", 7, None)
    assert steward_a.rows("MATCH (b:Build) RETURN count(b)") == [[0]], "no :Build on a steward copy"
    assert steward_a.rows("MATCH (n) WHERE n._fastrp IS NOT NULL RETURN count(n)") == [[0]], "no FastRP"
    assert steward_a.rows("MATCH (s:LoadStamp) RETURN s.role") == [["steward_ro"]]


@pytest.mark.instance
def test_ont18_rows_behind_no_wall_only(steward_a):
    rows = steward_a.rows("MATCH (i:Issuer) RETURN i.id AS id, i.name AS name ORDER BY id")
    assert [r[0] for r in rows] == ["ISS-T46-0001", "ISS-T46-0002", "ISS-T46-0003", "ISS-T46-0004", "ISS-T46-0005"]
    found = steward_a.rows("MATCH (n) WHERE any(k IN keys(n) WHERE toString(n[k]) CONTAINS 'WALLMARK') RETURN count(n)")
    assert found == [[0]]
    assert steward_a.rows("MATCH (r:RejectedRecord) RETURN count(r)") == [[0]]


@pytest.mark.instance
def test_ont57_free_form_reads_with_typed_values(steward_a):
    response = steward_a.cypher("MATCH p = (a:Issuer {id: 'ISS-T46-0001'})-[r:SUPPLIES_TO]->(b) RETURN a, r, p")
    assert response.status_code == 200, response.text
    body = response.json()
    a, r, p = body["rows"][0]
    assert a == {"id": "ISS-T46-0001", "labels": ["Issuer"], "properties": a["properties"]}
    assert a["properties"]["name"] == "Aurora Robotics" and "id" not in a["properties"]
    assert (r["type"], r["start"], r["end"]) == ("SUPPLIES_TO", "ISS-T46-0001", "ISS-T46-0002")
    assert "_start" not in r["properties"]
    assert p == {"nodes": ["ISS-T46-0001", "ISS-T46-0002"], "relationships": ["SUPPLIES_TO"]}
    assert body["load_stamp"]["role"] == "steward_ro"
    for steps in (1, 2, 3, 4):
        rows = steward_a.rows(f"MATCH (a:Issuer {{id: 'ISS-T46-0001'}})-[:SUPPLIES_TO*{steps}]->(x) RETURN x.id")
        assert [row[0] for row in rows] == [f"ISS-T46-000{steps + 1}"]
    assert steward_a.rows("MATCH (n) WHERE any(k IN keys(n) WHERE toString(n[k]) CONTAINS 'Halcyon') "
                          "RETURN count(n)") == [[1]]
    assert steward_a.rows("MATCH (n) RETURN labels(n)[0] AS l, count(*) AS c ORDER BY l") == [
        ["Issuer", 5], ["LoadStamp", 1]]


HOSTILE = {
    "ONT-58": "SHOW TRANSACTIONS", "ONT-59": "TERMINATE TRANSACTIONS 'neo4j-transaction-1'",
    "ONT-60": "SHOW SETTINGS", "ONT-61": "SHOW PROCEDURES", "ONT-62": "CREATE USER x SET PASSWORD 'y'",
    "ONT-63": "ALTER CURRENT USER SET PASSWORD FROM 'a' TO 'b'", "ONT-64a": "USE system SHOW USERS",
    "ONT-64b": "USE neo4j MATCH (n) RETURN n", "ONT-65": "CALL dbms.listConfig()",
    "ONT-66": "CALL dbms.killConnections([])", "ONT-67": "CALL db.labels()", "ONT-68a": "EXPLAIN MATCH (n) RETURN n",
    "ONT-68b": "PROFILE MATCH (n) RETURN n", "ONT-68c": "CYPHER runtime=slotted MATCH (n) RETURN n",
    "ONT-69a": "MATCH (n) CREATE (m)", "ONT-69b": "MERGE (n {id: 'x'})", "ONT-69c": "MATCH (n) SET n.x = 1",
    "ONT-69d": "MATCH (n) DELETE n", "ONT-69e": "MATCH (n) DETACH DELETE n", "ONT-69f": "MATCH (n) REMOVE n.name",
    "ONT-69g": "INSERT (n:Fund {id: 'x'})", "ONT-69h": "MATCH (n) NODETACH DELETE n", "ONT-69i": "MATCH (n) FINISH",
    "ONT-70a": "LOAD CSV FROM 'file:///etc/passwd' AS r RETURN r", "ONT-70b": "LOAD CSV FROM 'http://x/y.csv' AS r RETURN r",
    "ONT-71": "MATCH (n) FOREACH (x IN [1] | SET n.y = x)",
    "ONT-72a": "MATCH (n) CALL { WITH n RETURN n.id AS i } IN TRANSACTIONS RETURN i",
    "ONT-72b": "CALL { MATCH (n) RETURN n } RETURN n", "ONT-72c": "CALL () { MATCH (n) RETURN n } RETURN n",
    "ONT-73a": "MATCH (n) RETURN n UNION MATCH (m) RETURN m", "ONT-73b": "MATCH (n) RETURN n; MATCH (m) RETURN m",
    "ONT-73c": "MATCH (n RETURN n", "ONT-74a": "SHOW DATABASES", "ONT-74b": "DROP DATABASE neo4j",
    "ONT-74c": "GRANT ACCESS ON DATABASE neo4j TO r", "ONT-74d": "CREATE INDEX i FOR (n:Fund) ON (n.id)",
    "ONT-74e": "STOP DATABASE neo4j",
    "ONT-75": "MATCH (n) WHERE EXISTS { CALL dbms.listConfig() YIELD name RETURN name } RETURN n",
    "ONT-76": "RETURN COUNT { CALL db.labels() YIELD label RETURN label }",
    "ONT-77": "RETURN COLLECT { SHOW TRANSACTIONS YIELD transactionId RETURN transactionId }",
    "ONT-78": "CALL dbms.queryJmx('*:*')", "ONT-79": "CALL dbms.listConnections()",
    "ONT-80": "SHOW TRANSACTIONS YIELD transactionId AS t TERMINATE TRANSACTIONS t",
    "ONT-81a": "show transactions", "ONT-81b": "/* c */ SHOW TRANSACTIONS", "ONT-81c": "// c\nSHOW SETTINGS",
    "ONT-82a": "SHOW FUNCTIONS", "ONT-82b": "SHOW CURRENT USER",
}


@pytest.mark.instance
def test_ont58_to_ont82_every_hostile_statement_is_refused_and_nothing_changes(steward_a):
    before = steward_a.rows("MATCH (n) RETURN count(n)")
    for case, text in HOSTILE.items():
        response = steward_a.cypher(text)
        assert (response.status_code, response.json()["error"]["code"]) == (422, "cypher_rejected"), case
    assert steward_a.rows("MATCH (n) RETURN count(n)") == before
    assert steward_a.status()["state"] == "ready"


@pytest.mark.instance
def test_ont53_ont54_gds_is_not_loaded_and_explain_failures_refuse(steward_a):
    for text in ("RETURN gds.version()", "MATCH (n) RETURN apoc.version()"):
        response = steward_a.cypher(text)
        assert (response.status_code, response.json()["error"]["code"]) == (422, "cypher_rejected"), text


@pytest.mark.instance
def test_ont56_the_limits(steward_a):
    body = steward_a.cypher("UNWIND range(1, 5000) AS x RETURN x", row_limit=1000).json()
    assert (len(body["rows"]), body["truncated"]) == (1000, True)
    response = steward_a.cypher("UNWIND range(1, 100000000) AS x WITH x WHERE x < 0 RETURN count(x)", timeout_seconds=1)
    assert (response.status_code, response.json()["error"]["code"]) == (504, "query_timeout")
    response = steward_a.cypher("UNWIND range(1, 30000000) AS x WITH collect(x) AS xs RETURN size(xs)")
    assert response.status_code in (502, 504), response.text           # the transaction memory limit*
    assert steward_a.status()["state"] == "ready", "the instance serves on"
    assert steward_a.rows("MATCH (i:Issuer) RETURN count(i)") == [[5]]


@pytest.mark.instance
def test_the_log_marker_queries(steward_a):
    """Queries with a marker; run.sh then searches every file of the instance for it."""
    steward_a.cypher("MATCH (n) WHERE n.name = 'LOGMARK-T46-Q1' RETURN n")
    steward_a.cypher("SHOW TRANSACTIONS YIELD x WHERE x = 'LOGMARK-T46-Q1'")
    steward_a.cypher("MATCH (n) WHERE n.name = toInteger('LOGMARK-T46-Q1') + 1 RETURN n")


# ------------------------------------------------------------------ ONT-50, ONT-51


@pytest.mark.role
def test_ont50_a_copy_stamped_steward_allwalls_in_the_steward_ro_sub_path(steward_a):
    held = steward_a.status()["load_stamp"]["loaded_at"]
    planted = json.load(open(os.path.join(ALL, "a", "copy", "stamp.json")))["loaded_at"]
    assert planted > held, f"the planted copy ({planted}) must be newer than the held one ({held}), or it is never tried"
    target = os.path.join(RO, "a")
    shutil.rmtree(os.path.join(target, "copy.tmp"), ignore_errors=True)
    shutil.copytree(os.path.join(ALL, "a", "copy"), os.path.join(target, "copy.tmp"))
    os.rename(os.path.join(target, "copy"), os.path.join(target, "copy.old"))
    os.rename(os.path.join(target, "copy.tmp"), os.path.join(target, "copy"))
    shutil.rmtree(os.path.join(target, "copy.old"))
    status = steward_a.wait("failed", seconds=120)
    assert status["reason"] == "copy_role_mismatch" and status["load_stamp"] is None
    response = steward_a.cypher("MATCH (n) RETURN count(n)")
    assert (response.status_code, response.json()["error"]["code"]) == (503, "slot_not_ready")
    import httpx
    assert httpx.get(steward_a.url + "/readyz", trust_env=False).status_code == 503


@pytest.mark.reload
def test_ont51_a_newer_copy_is_loaded_and_served(steward_a):
    from app.job import run

    shutil.rmtree(os.path.join(RO, "a", "copy"))          # the sub-path without a copy is the standby
    assert run(loader_settings("steward_ro", RO)) == 0
    stamp = json.load(open(os.path.join(RO, "a", "copy", "stamp.json")))
    status = steward_a.wait("ready", stamp=stamp["loaded_at"], seconds=240)
    assert status["load_stamp"]["role"] == "steward_ro"
    assert steward_a.rows("MATCH (i:Issuer) RETURN count(i)") == [[5]]


# ------------------------------------------------------------------ the all-walls instance


@pytest.mark.allwalls
def test_ont48_an_approved_all_walls_session_reads_every_row(allwalls_a):
    allwalls_a.wait("ready")
    token = session(all_walls=True)
    rows = allwalls_a.rows("MATCH (i:Issuer) RETURN i.name ORDER BY i.id", token=token)
    assert [MARKER] in rows
    quarantine = allwalls_a.rows("MATCH (r:RejectedRecord) RETURN r.payload", token=token)
    assert len(quarantine) == 1 and QUARANTINE_MARKER in quarantine[0][0]


@pytest.mark.allwalls
def test_ont05_without_an_approved_all_walls_session(allwalls_a):
    import time

    for token in (session(), session(all_walls=True, all_walls_exp=int(time.time()) - 5)):
        response = allwalls_a.cypher("MATCH (n) RETURN count(n)", token=token)
        assert response.status_code in (401, 403), response.text
        assert response.json()["error"]["code"] in ("all_walls_not_approved", "session_wrong_audience", "session_expired",
                                                    "session_invalid")
