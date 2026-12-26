"""The platform database server as registry-api meets it (docs/test-plans/db-platform.md, the
cases that concern the registry: DBP-01, DBP-04 to DBP-09), and the rules the registry's own
tables keep whatever the service does.

The server cases run against a second server of the same image (platform-db-scratch-eu),
which no registry container uses: its schema reg is dropped and made again here.
"""

import multiprocessing
import os
import shutil
import subprocess
import sys
import time

import psycopg
import pytest

import reg

SCRATCH = reg.SCRATCH_DB_HOST
OTHER_DATABASES = ("catalog", "session", "ask")
OTHER_ROLES = ("catalog_owner", "catalog_app", "session_owner", "session_app", "ask_owner", "ask_app")
START_ENV = {
    "IFP_CELL": "eu", "IFP_REGION": "EU", "IFP_SERVICE": "registry-api", "PLATFORM_DB_HOST": SCRATCH,
    "DB_NAME": "registry", "AUDIT_URL": reg.AUDIT, "REGISTRY_SLOT_COUNT": "10",
}


def scratch(query: str, params=(), *, user: str = "registry_owner") -> list[dict]:
    return reg.sql(query, params, user=user, host=SCRATCH)


def empty_scratch() -> None:
    """The database registry as the first start of the server leaves it: an empty schema reg."""
    scratch("DROP SCHEMA reg CASCADE")
    scratch("CREATE SCHEMA reg AUTHORIZATION registry_owner")


def refused(user: str, dbname: str, *, host: str = SCRATCH, password: str | None = None) -> bool:
    try:
        reg.connect(user, host=host, dbname=dbname, password=password).close()
    except psycopg.OperationalError:
        return True
    return False


# ------------------------------------------------------------------ the server


def test_dbp_01_the_first_start_made_the_registry_database_its_two_roles_and_an_empty_schema():
    databases = {row["datname"] for row in scratch("SELECT datname FROM pg_database WHERE NOT datistemplate")}
    assert databases == {"postgres", "registry", "catalog", "session", "ask"}
    roles = {row["rolname"] for row in scratch("SELECT rolname FROM pg_roles WHERE rolname !~ '^pg_'")}
    assert roles == {"postgres", "registry_owner", "registry_app", *OTHER_ROLES}  # no role of another server
    owner = scratch("SELECT pg_get_userbyid(datdba) AS owner FROM pg_database WHERE datname = 'registry'")
    assert owner == [{"owner": "registry_owner"}]
    schema = scratch("SELECT pg_get_userbyid(nspowner) AS owner FROM pg_namespace WHERE nspname = 'reg'")
    assert schema == [{"owner": "registry_owner"}]
    for role in ("registry_owner", "registry_app"):
        flags = scratch("SELECT rolsuper, rolcreaterole, rolcreatedb, rolreplication, rolbypassrls FROM pg_roles "
                        "WHERE rolname = %s", (role,))
        assert flags == [{"rolsuper": False, "rolcreaterole": False, "rolcreatedb": False, "rolreplication": False,
                          "rolbypassrls": False}]
    assert scratch("SHOW timezone")[0]["TimeZone"] == "UTC"


def test_dbp_05_the_server_is_postgresql_18():
    assert scratch("SHOW server_version")[0]["server_version"].startswith("18")


def test_dbp_04_the_superuser_does_not_sign_in_over_the_network():
    """deploy/db/platform/02_superuser_local_only.sql (branch 39): the superuser has no password
    after the first start, so no network sign-in works, not even with POSTGRES_PASSWORD."""
    assert refused("postgres", "postgres", password=os.environ["POSTGRES_PASSWORD"])
    assert refused("postgres", "registry", password=os.environ["POSTGRES_PASSWORD"])
    assert refused("postgres", "registry", host=reg.DB_HOST, password=os.environ["POSTGRES_PASSWORD"])


def test_dbp_06_the_registry_roles_connect_to_their_database_and_the_owner_creates_a_table():
    scratch("DROP TABLE IF EXISTS reg.dbp06")
    scratch("CREATE TABLE reg.dbp06 (x integer)")
    scratch("INSERT INTO reg.dbp06 VALUES (1)")
    assert scratch("SELECT x FROM reg.dbp06") == [{"x": 1}]
    scratch("DROP TABLE reg.dbp06")
    assert scratch("SELECT current_user AS who", user="registry_app") == [{"who": "registry_app"}]
    # the service's day-to-day role makes no tables
    with pytest.raises(psycopg.Error):
        scratch("CREATE TABLE reg.dbp06 (x integer)", user="registry_app")
    with pytest.raises(psycopg.Error):
        scratch("CREATE TABLE public.dbp06 (x integer)", user="registry_app")
    with pytest.raises(psycopg.Error):
        scratch("CREATE SCHEMA other", user="registry_app")


def test_dbp_07_no_registry_role_reaches_another_database_and_no_other_role_reaches_the_registry():
    """The registry's part of the 20 refusals of DBP-07: 2 roles x 5 databases that are not
    theirs, and 6 other roles x the registry database."""
    attempts = 0
    for role in ("registry_owner", "registry_app"):
        for dbname in (*OTHER_DATABASES, "postgres", "template1"):
            assert refused(role, dbname), (role, dbname)
            attempts += 1
    for role in OTHER_ROLES:
        assert refused(role, "registry"), role
        attempts += 1
        # ... while the same role and password do work on its own database: the refusal is the rule, not a typo
        reg.connect(role, host=SCRATCH, dbname=role.split("_")[0]).close()
    assert attempts == 16
    assert refused("registry_owner", "registry", password="wrong-password")
    assert refused("registry_app", "registry", password=os.environ["IFP_PW_REGISTRY_OWNER"])


# ------------------------------------------------------------------ migrations


def _migrate(job: tuple) -> list:
    """Runs in a worker process: the migration step of the real start, at a common moment."""
    start_at, env, folder = job
    os.environ.update(env)
    sys.path.insert(0, "/app")
    from app import config, startup

    settings = config.load_settings()
    while time.time() < start_at:
        time.sleep(0.001)
    applied = startup.migrate(settings, folder) if folder else startup.migrate(settings)
    startup.seed(settings)
    return applied


def _start_env() -> dict:
    return {**START_ENV, "IFP_PW_REGISTRY_OWNER": os.environ["IFP_PW_REGISTRY_OWNER"],
            "IFP_PW_REGISTRY_APP": os.environ["IFP_PW_REGISTRY_APP"]}


def test_dbp_08_six_instances_migrating_at_the_same_moment_apply_each_migration_once():
    """DBP-08. Six processes run the start's migration step (lock key 7802) and the seeding of
    the slots at the same moment against an empty schema; 5 rounds."""
    context = multiprocessing.get_context("spawn")
    with context.Pool(6) as pool:
        pool.map(_noop, range(6))
        for number in range(5):
            empty_scratch()
            start_at = time.time() + 0.3
            results = pool.map(_migrate, [(start_at, _start_env(), None)] * 6)
            assert sorted(results) == [[]] * 5 + [["0001_registry.sql", "0002_neo4j_pool_and_membership.sql"]], \
                (number, results)
            assert scratch("SELECT version, name FROM reg.schema_migration ORDER BY version") == [
                {"version": "0001", "name": "0001_registry.sql"},
                {"version": "0002", "name": "0002_neo4j_pool_and_membership.sql"}]
            slots = scratch("SELECT slot_no, state, generation FROM reg.slot WHERE pool = 'ontop' ORDER BY slot_no")
            assert slots == [{"slot_no": n, "state": "idle", "generation": 0} for n in range(1, 11)]
            assert scratch("SELECT count(*) AS n FROM reg.cell_state") == [{"n": 1}]


def _noop(_: int) -> int:
    time.sleep(0.3)
    return os.getpid()


def _start(folder: str, keys: str) -> subprocess.CompletedProcess:
    """The start of the service up to the point where the server would listen: importing
    app.main runs settings, keys, policy data, migrations and seeding (app/startup.py)."""
    env = {**os.environ, **_start_env(), "IFP_KEYS_DIR": keys, "PYTHONPATH": folder}
    return subprocess.run([sys.executable, "-c", "import app.main"], cwd=folder, env=env, capture_output=True,
                          text=True, timeout=120)


@pytest.fixture
def service_copy(tmp_path):
    """A copy of the service's files whose migrations folder a test can change, and a key
    folder laid out as the service's mounts are."""
    folder = tmp_path / "service"
    shutil.copytree("/app/app", folder / "app")
    shutil.copytree("/app/migrations", folder / "migrations")
    shutil.copytree("/app/generated", folder / "generated")
    keys = tmp_path / "keys"
    keys.mkdir()
    os.symlink(os.path.join(reg.KEYS, "private", "registry-api"), keys / "own")
    os.symlink(os.path.join(reg.KEYS, "public"), keys / "public")
    return str(folder), str(keys)


def test_dbp_09_a_migration_that_fails_half_way_is_rolled_back_and_the_next_start_retries(service_copy):
    """DBP-09. The second file creates a table, fills it, then fails. The start stops with one
    plain sentence that names the file (so the container never becomes healthy); nothing of
    the file stays; the first file stays applied. With the file corrected the next start
    applies it."""
    folder, keys = service_copy
    empty_scratch()
    broken = os.path.join(folder, "migrations", "0003_half.sql")
    with open(broken, "w", encoding="utf-8") as handle:
        handle.write("CREATE TABLE reg.half (x integer);\nINSERT INTO reg.half VALUES (1);\n"
                     "ALTER TABLE reg.slot ADD COLUMN half integer;\nSELECT 1 / 0;\n")
    stopped = _start(folder, keys)
    assert stopped.returncode == 1
    assert "registry-api cannot start" in stopped.stderr and "0003_half.sql" in stopped.stderr
    assert "Traceback" not in stopped.stderr
    assert os.environ["IFP_PW_REGISTRY_OWNER"] not in stopped.stderr + stopped.stdout
    assert scratch("SELECT version FROM reg.schema_migration ORDER BY version") == [{"version": "0001"}, {"version": "0002"}]
    assert scratch("SELECT to_regclass('reg.half') AS t") == [{"t": None}]
    columns = {row["column_name"] for row in scratch(
        "SELECT column_name FROM information_schema.columns WHERE table_schema = 'reg' AND table_name = 'slot'")}
    assert "half" not in columns
    # the same again: still stopped, still nothing of the file
    assert _start(folder, keys).returncode == 1
    assert scratch("SELECT to_regclass('reg.half') AS t") == [{"t": None}]
    # corrected: the next start applies it, once
    with open(broken, "w", encoding="utf-8") as handle:
        handle.write("CREATE TABLE reg.half (x integer);\nINSERT INTO reg.half VALUES (1);\n")
    started = _start(folder, keys)
    assert started.returncode == 0, started.stderr
    assert scratch("SELECT version FROM reg.schema_migration ORDER BY version") == [
        {"version": "0001"}, {"version": "0002"}, {"version": "0003"}]
    assert scratch("SELECT x FROM reg.half") == [{"x": 1}]
    assert _start(folder, keys).returncode == 0
    assert scratch("SELECT x FROM reg.half") == [{"x": 1}]  # not applied a second time


def test_reg_17_a_second_start_against_the_same_database_applies_nothing_and_keeps_the_state(service_copy):
    folder, keys = service_copy
    empty_scratch()
    assert _start(folder, keys).returncode == 0
    first = scratch("SELECT version, checksum, applied_at FROM reg.schema_migration")
    assert _start(folder, keys).returncode == 0
    assert scratch("SELECT version, checksum, applied_at FROM reg.schema_migration") == first
    assert scratch("SELECT count(*) AS n FROM reg.slot") == [{"n": 10}]
    assert scratch("SELECT count(*) AS n FROM reg.cell_state") == [{"n": 1}]


def test_a_start_stops_when_an_applied_migration_was_changed(service_copy):
    folder, keys = service_copy
    empty_scratch()
    assert _start(folder, keys).returncode == 0
    with open(os.path.join(folder, "migrations", "0001_registry.sql"), "a", encoding="utf-8") as handle:
        handle.write("\n-- changed after it was applied\n")
    stopped = _start(folder, keys)
    assert stopped.returncode == 1 and "0001_registry.sql" in stopped.stderr and "Traceback" not in stopped.stderr


def test_a_start_stops_when_the_slot_count_was_lowered_on_a_used_database(service_copy):
    folder, keys = service_copy
    empty_scratch()
    assert _start(folder, keys).returncode == 0
    # 8 Ontop slots with Research switched (8 + 2 = caps.slots_per_cell, so the cap check passes):
    # the start must stop because the used database holds 10 Ontop slots.
    env = {**os.environ, **_start_env(), "IFP_KEYS_DIR": keys, "PYTHONPATH": folder, "REGISTRY_SLOT_COUNT": "8",
           "REGISTRY_ENGINE_RESEARCH": "neo4j", "REGISTRY_GRAPH_SLOT_COUNT": "2"}
    stopped = subprocess.run([sys.executable, "-c", "import app.main"], cwd=folder, env=env, capture_output=True,
                             text=True, timeout=120)
    assert stopped.returncode == 1 and "Traceback" not in stopped.stderr
    assert "reg.slot holds slot 10, but REGISTRY_SLOT_COUNT is 8" in stopped.stderr
    assert scratch("SELECT count(*) AS n FROM reg.slot WHERE pool = 'ontop'") == [{"n": 10}]


def test_a_start_stops_with_a_plain_sentence_when_the_database_password_is_wrong(service_copy):
    folder, keys = service_copy
    env = {**os.environ, **_start_env(), "IFP_KEYS_DIR": keys, "PYTHONPATH": folder,
           "IFP_PW_REGISTRY_APP": "not-the-password"}
    stopped = subprocess.run([sys.executable, "-c", "import app.main"], cwd=folder, env=env, capture_output=True,
                             text=True, timeout=180)
    assert stopped.returncode == 1 and "registry-api cannot start" in stopped.stderr
    assert "Traceback" not in stopped.stderr and "not-the-password" not in stopped.stderr + stopped.stdout


# ------------------------------------------------------------------ the rules the tables keep


def owner_refuses(statement: str, params=()) -> None:
    """Even the owner role (which no route uses) cannot do this: a constraint or a trigger refuses."""
    with pytest.raises(psycopg.Error) as refused_by:
        reg.sql(statement, params)
    assert refused_by.value.sqlstate in ("23514", "23505", "23503", "23502"), refused_by.value.sqlstate


def test_the_tables_refuse_a_second_live_build_for_one_projection_and_scope():
    live = reg.make_live("risk", "eu-m001")["build"]["build_id"]
    testing = reg.to_testing("risk", "eu-m001", reason="age")
    manifest = reg.manifest_of(testing)
    before = reg.dump()
    owner_refuses(
        "UPDATE reg.build SET status = 'live', manifest = '{}'::jsonb, manifest_sha256 = %s, published_at = now(), "
        "live_at = now(), as_of = current_date, known_at = now(), cutoff = now(), synthetic = true, resident = true, "
        "items_outside_view = 0 WHERE build_id = %s", (reg.sha256_of(manifest), testing["build_id"]))
    assert reg.dump() == before
    assert reg.resolve("risk", "eu-m001").json()["build"]["build_id"] == live


@pytest.mark.parametrize("statement", [
    # a build goes live only from testing or previous, and only with a manifest
    "UPDATE reg.build SET status = 'live' WHERE status = 'building'",
    "UPDATE reg.build SET status = 'live' WHERE status = 'testing'",
    "UPDATE reg.build SET status = 'previous' WHERE status = 'testing'",
    "UPDATE reg.build SET status = 'testing' WHERE status = 'building'",          # testing needs a slot
    "UPDATE reg.build SET status = 'building' WHERE status = 'live'",
    "UPDATE reg.build SET status = 'retired' WHERE status = 'live'",              # a live standing build
    "UPDATE reg.build SET status = 'retired' WHERE status = 'testing'",
    "UPDATE reg.build SET status = 'failed' WHERE status = 'live'",
    # what a build is for never changes
    "UPDATE reg.build SET wall_scope = 'eu-all' WHERE status = 'live'",
    "UPDATE reg.build SET walls = '{}' WHERE status = 'live'",
    "UPDATE reg.build SET walls = '{M-EU-001,M-EU-002}' WHERE status = 'testing'",
    "UPDATE reg.build SET projection = 'client' WHERE status = 'live'",
    "UPDATE reg.build SET region = 'US' WHERE status = 'live'",
    "UPDATE reg.build SET kind = 'requested', time_mode = 'fixed' WHERE status = 'building'",
    "UPDATE reg.build SET manifest_sha256 = repeat('0', 64) WHERE status = 'live'",
    "UPDATE reg.build SET manifest_sha256 = NULL WHERE status = 'live'",
    # ... nor does the manifest under the same hash, nor what the row took from it
    "UPDATE reg.build SET manifest = manifest || '{\"items_outside_view\": 0}'::jsonb WHERE status = 'live'",
    "UPDATE reg.build SET manifest = NULL WHERE status = 'live'",
    "UPDATE reg.build SET published_at = published_at + interval '1 day' WHERE status = 'live'",
    "UPDATE reg.build SET published_at = published_at - interval '1 day' WHERE status = 'live'",
    "UPDATE reg.build SET cutoff = cutoff - interval '1 day', known_at = known_at - interval '1 day' "
    "WHERE status = 'live'",
    "UPDATE reg.build SET items_outside_view = 0, synthetic = false WHERE status = 'live'",
    "UPDATE reg.build SET sources_left_out = '[\"internal.holdings\"]'::jsonb WHERE status = 'live'",
    # a live standing build always holds a slot
    "UPDATE reg.build SET slot_no = NULL WHERE status = 'live'",
    # a build is not born live
    "INSERT INTO reg.build (build_id, projection, wall_scope, walls, region, kind, time_mode, status, created_at) "
    "VALUES ('b_" + "7" * 32 + "', 'risk', 'eu-m002', '{M-EU-002}', 'EU', 'standing', 'latest', 'live', now())",
    "INSERT INTO reg.build (build_id, projection, wall_scope, walls, region, kind, time_mode, status, created_at) "
    "VALUES ('b_" + "7" * 32 + "', 'risk', 'eu-m002', '{M-EU-002}', 'EU', 'standing', 'latest', 'testing', now())",
    # slots: one build per slot, one slot per build, the set states only, the generation counts
    "UPDATE reg.slot SET build_id = (SELECT build_id FROM reg.build WHERE status = 'live') WHERE slot_no = 2",
    "UPDATE reg.slot SET state = 'idle', build_id = NULL WHERE slot_no = 1",
    "UPDATE reg.slot SET state = 'idle' WHERE slot_no = 1",
    "UPDATE reg.slot SET state = 'assigned' WHERE slot_no = 5",
    "UPDATE reg.slot SET state = 'draining' WHERE slot_no = 5",
    "UPDATE reg.slot SET generation = generation + 1 WHERE slot_no = 1",
    "UPDATE reg.slot SET generation = 0 WHERE slot_no = 1",
    "UPDATE reg.slot SET slot_no = 11 WHERE slot_no = 5",
    "UPDATE reg.build SET slot_no = 1 WHERE status = 'building'",
    "INSERT INTO reg.slot (slot_no, state, generation, updated_at) VALUES (100, 'idle', 0, now())",
    "INSERT INTO reg.slot (slot_no, state, generation, updated_at) VALUES (0, 'idle', 0, now())",
    # the queue: one claimed request, one open request per key
    "UPDATE reg.build_request SET status = 'claimed', build_id = (SELECT build_id FROM reg.build "
    "WHERE status = 'live') WHERE status = 'queued'",
    "INSERT INTO reg.build_request (request_id, projection, wall_scope, time_mode, kind, requested_by, reason, "
    "requested_at, status) VALUES ('req_" + "7" * 32 + "', 'client', 'eu-m002', 'latest', 'standing', "
    "'service:first-builds', 'first_start', now(), 'queued')",
    "INSERT INTO reg.build_request (request_id, projection, wall_scope, time_mode, kind, requested_by, reason, "
    "requested_at, status) VALUES ('req_" + "7" * 32 + "', 'client', 'eu-m001', 'fixed', 'standing', "
    "'service:first-builds', 'first_start', now(), 'queued')",
    "UPDATE reg.build_request SET build_id = 'b_" + "0" * 32 + "' WHERE status = 'queued'",
    "INSERT INTO reg.cell_state (one_row) VALUES (false)",
    "INSERT INTO reg.cell_state (one_row) VALUES (true)",
])
def test_the_tables_refuse_what_no_route_does(statement):
    """One build live (slot 1), one tested (slot 2), one being built and claimed, one queued.
    Tried as the owner role and as the role of the service: the rules are in the tables."""
    reg.make_live("risk", "eu-m001")
    seeded = reg.seed_building("risk", "eu-m002", 1)[0]
    assert reg.reserve(seeded).status_code == 200
    assert reg.queue_standing("client", "eu-m001").status_code == 201
    assert reg.claim().status_code == 200
    assert reg.queue_standing("client", "eu-m002").status_code == 201
    before = reg.dump()
    owner_refuses(statement)
    with pytest.raises(psycopg.Error):
        reg.sql(statement, user="registry_app")
    assert reg.dump() == before
