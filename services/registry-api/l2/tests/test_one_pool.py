"""REG-33 (contract case 38): the migration of branch 54 against a real PostgreSQL.

A database in the state the default start had after branch 52 (the Ontop pool of 2 spares, the
Neo4j pool of 10, every live build on a Neo4j slot with `slot_no` null) is made on the second
server (platform-db-scratch-eu, which no registry container uses) with 0001 and 0002 only. Then
the start applies 0003_one_pool.sql: `slot_no` takes the Neo4j number, the Ontop rows leave,
`graph_slot_no` and `pool` are dropped, and the start of the service seeds nothing new.
"""

import datetime
import json
import os
import shutil

import psycopg
import pytest

from ifp_common.migrate import MigrationError, apply_migrations

import reg

SCRATCH = reg.SCRATCH_DB_HOST
FOLDER = "/app/migrations"
NOW = datetime.datetime(2026, 12, 26, 9, 0, tzinfo=datetime.timezone.utc)


def scratch(query: str, params=()) -> list[dict]:
    return reg.sql(query, params, host=SCRATCH)


def migrate(folder: str) -> list[str]:
    return apply_migrations(host=SCRATCH, port=5432, dbname="registry", user="registry_owner",
                            password=os.environ["IFP_PW_REGISTRY_OWNER"], folder=folder, lock_key=7802,
                            schema="reg")


@pytest.fixture
def before_54(tmp_path):
    """An empty schema reg with 0001 and 0002 applied: the tables of branches 44 to 53."""
    scratch("DROP SCHEMA reg CASCADE")
    scratch("CREATE SCHEMA reg AUTHORIZATION registry_owner")
    folder = tmp_path / "migrations"
    folder.mkdir()
    for name in ("0001_registry.sql", "0002_neo4j_pool_and_membership.sql"):
        shutil.copy(os.path.join(FOLDER, name), folder / name)
    assert migrate(str(folder)) == ["0001_registry.sql", "0002_neo4j_pool_and_membership.sql"]
    yield
    scratch("DROP SCHEMA reg CASCADE")
    scratch("CREATE SCHEMA reg AUTHORIZATION registry_owner")


def build(build_id: str, projection: str, scope: str, status: str, *, slot_no=None, graph_slot_no=None,
          kind: str = "standing") -> None:
    """A row of reg.build as the service left it, written by the owner with the guard off (the
    guard lets a build start only as `building`)."""
    published = status in ("live", "previous", "retired")
    manifest = {"build_id": build_id} if published else None
    with reg.connect(host=SCRATCH) as connection, connection.transaction():
        connection.execute("ALTER TABLE reg.build DISABLE TRIGGER build_guard")
        connection.execute(
            "INSERT INTO reg.build (build_id, projection, wall_scope, walls, region, kind, time_mode, as_of, known_at, "
            "cutoff, status, slot_no, graph_slot_no, manifest, manifest_sha256, synthetic, resident, "
            "items_outside_view, created_at, published_at, live_at, retired_at, expires_at) "
            "VALUES (%s, %s, %s, %s, 'EU', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (build_id, projection, scope, reg.WALLS_OF_SCOPE[scope], kind,
             "latest" if kind == "standing" else "fixed",
             NOW.date() if published else None, NOW if published else None, NOW if published else None,
             status, slot_no, graph_slot_no, json.dumps(manifest) if manifest else None,
             "a" * 64 if published else None, True if published else None, True if published else None,
             0 if published else None, NOW, NOW if published else None, NOW if published else None,
             NOW if status == "retired" else None,
             NOW + datetime.timedelta(hours=24) if kind == "requested" and published else None))
        connection.execute("ALTER TABLE reg.build ENABLE TRIGGER build_guard")


def slot(pool: str, number: int, state: str = "idle", build_id: str | None = None, generation: int = 0) -> None:
    scratch("INSERT INTO reg.slot (pool, slot_no, state, build_id, generation, updated_at) "
            "VALUES (%s, %s, %s, %s, %s, %s)", (pool, number, state, build_id, generation, NOW))


B = {name: "b_" + (str(n) * 32) for n, name in enumerate(
    ("research", "risk", "previous_neo4j", "testing", "previous_ontop", "retired", "requested"), start=1)}


def state_after_52() -> None:
    """The cell after branch 52: every agent switched; the Ontop pool keeps its 2 spares."""
    build(B["research"], "research", "eu-public", "live", graph_slot_no=1)
    build(B["risk"], "risk", "eu-m001", "live", graph_slot_no=2)
    build(B["previous_neo4j"], "research", "eu-public", "previous", graph_slot_no=3)
    build(B["testing"], "client", "eu-m001", "testing", graph_slot_no=4)
    # a previous build of before its agent's switch, whose Ontop slot still drains
    build(B["previous_ontop"], "risk", "eu-m001", "previous", slot_no=2)
    build(B["retired"], "ops", "eu-public", "retired")
    build(B["requested"], "trading", "eu-m001", "live", graph_slot_no=5, kind="requested")
    slot("ontop", 1)
    slot("ontop", 2, "draining", B["previous_ontop"], 7)
    for number, build_id, state in ((1, B["research"], "assigned"), (2, B["risk"], "assigned"),
                                    (3, B["previous_neo4j"], "draining"), (4, B["testing"], "assigned"),
                                    (5, B["requested"], "assigned")):
        slot("neo4j", number, state, build_id, 3)
    for number in range(6, 11):
        slot("neo4j", number)


def columns() -> set[tuple[str, str]]:
    return {(row["table_name"], row["column_name"]) for row in scratch(
        "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'reg'")}


def test_reg_33_the_migration_moves_the_neo4j_number_into_slot_no_and_leaves_one_pool(before_54):
    state_after_52()
    assert migrate(FOLDER) == ["0003_one_pool.sql"]
    slot_of = {row["build_id"]: row["slot_no"] for row in scratch("SELECT build_id, slot_no FROM reg.build")}
    assert slot_of == {B["research"]: 1, B["risk"]: 2, B["previous_neo4j"]: 3, B["testing"]: 4,
                       B["requested"]: 5, B["previous_ontop"]: None, B["retired"]: None}
    slots = scratch("SELECT slot_no, state, build_id, generation FROM reg.slot ORDER BY slot_no")
    assert [row["slot_no"] for row in slots] == list(range(1, 11))  # the Ontop rows are gone
    assert [(row["state"], row["build_id"]) for row in slots[:5]] == [
        ("assigned", B["research"]), ("assigned", B["risk"]), ("draining", B["previous_neo4j"]),
        ("assigned", B["testing"]), ("assigned", B["requested"])]
    assert all(row["state"] == "idle" and row["generation"] == 0 for row in slots[5:])
    assert ("build", "graph_slot_no") not in columns() and ("slot", "pool") not in columns()
    # the rules of 0001 hold again, on one pool
    with pytest.raises(psycopg.errors.UniqueViolation):
        scratch("UPDATE reg.build SET slot_no = 1 WHERE build_id = %s", (B["previous_ontop"],))
    with pytest.raises(psycopg.errors.CheckViolation):
        scratch("UPDATE reg.slot SET slot_no = 11 WHERE slot_no = 6")
    with pytest.raises(psycopg.errors.UniqueViolation):
        scratch("INSERT INTO reg.slot (slot_no, state, generation, updated_at) VALUES (6, 'idle', 0, now())")
    with pytest.raises(psycopg.errors.CheckViolation):
        scratch("UPDATE reg.build SET slot_no = NULL WHERE build_id = %s", (B["research"],))
    # the service reads the result as it reads a database made from scratch
    resolved = scratch("SELECT slot_no FROM reg.build WHERE status = 'live' AND kind = 'standing' ORDER BY slot_no")
    assert [row["slot_no"] for row in resolved] == [1, 2]


def test_reg_33_a_build_that_answers_from_an_ontop_slot_stops_the_migration_and_changes_nothing(before_54):
    build(B["risk"], "risk", "eu-m001", "live", slot_no=1)  # an agent that was never switched
    slot("ontop", 1, "assigned", B["risk"], 1)
    slot("neo4j", 1)
    with pytest.raises(MigrationError) as stopped:
        migrate(FOLDER)
    assert "0003_one_pool.sql" in str(stopped.value) and "switch its agent" in str(stopped.value)
    assert [row["version"] for row in scratch("SELECT version FROM reg.schema_migration ORDER BY version")] == \
        ["0001", "0002"]
    assert ("build", "graph_slot_no") in columns() and ("slot", "pool") in columns()
    assert scratch("SELECT pool, slot_no FROM reg.slot ORDER BY pool, slot_no") == [
        {"pool": "neo4j", "slot_no": 1}, {"pool": "ontop", "slot_no": 1}]
