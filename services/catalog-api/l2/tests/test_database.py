"""The platform database server as catalog-api meets it (docs/test-plans/db-platform.md, the cases
that concern the catalog: DBP-01, DBP-04 to DBP-09; DBP-02 is a phase of checks/l2.sh and DBP-03
is the health check that checks/l2.sh waits for).

The server cases run against a second server of the same image (platform-db-scratch-eu), which
no catalog container uses: its schema cat is dropped and made again here.
"""

import multiprocessing
import os
import shutil
import subprocess
import sys
import time

import psycopg
import pytest

import cat

SCRATCH = cat.SCRATCH_DB_HOST
OTHER_DATABASES = ("registry", "session", "ask")
OTHER_ROLES = ("registry_owner", "registry_app", "session_owner", "session_app", "ask_owner", "ask_app")
START_ENV = {
    "IFP_CELL": "eu", "IFP_REGION": "EU", "IFP_SERVICE": "catalog-api", "PLATFORM_DB_HOST": SCRATCH,
    "DB_NAME": "catalog", "AUDIT_URL": cat.AUDIT,
}


def scratch(query: str, params=(), *, user: str = "catalog_owner", dbname: str = "catalog") -> list[dict]:
    return cat.sql(query, params, user=user, host=SCRATCH, dbname=dbname)


def empty_scratch() -> None:
    """The database catalog as the first start of the server leaves it: an empty schema cat."""
    scratch("DROP SCHEMA cat CASCADE")
    scratch("CREATE SCHEMA cat AUTHORIZATION catalog_owner")


def refused(user: str, dbname: str, *, host: str = SCRATCH, password: str | None = None) -> bool:
    try:
        cat.connect(user, host=host, dbname=dbname, password=password).close()
    except psycopg.OperationalError:
        return True
    return False


# ------------------------------------------------------------------ the server


def test_dbp_01_the_first_start_made_the_catalog_database_its_two_roles_and_an_empty_schema():
    databases = {row["datname"] for row in scratch("SELECT datname FROM pg_database WHERE NOT datistemplate")}
    assert databases == {"postgres", "registry", "catalog", "session", "ask"}
    roles = {row["rolname"] for row in scratch("SELECT rolname FROM pg_roles WHERE rolname !~ '^pg_'")}
    assert roles == {"postgres", "catalog_owner", "catalog_app", *OTHER_ROLES}  # no role of another server
    assert scratch("SELECT pg_get_userbyid(datdba) AS owner FROM pg_database WHERE datname = 'catalog'") == \
        [{"owner": "catalog_owner"}]
    assert scratch("SELECT pg_get_userbyid(nspowner) AS owner FROM pg_namespace WHERE nspname = 'cat'") == \
        [{"owner": "catalog_owner"}]
    for role in ("catalog_owner", "catalog_app"):
        flags = scratch("SELECT rolsuper, rolcreaterole, rolcreatedb, rolreplication, rolbypassrls FROM pg_roles "
                        "WHERE rolname = %s", (role,))
        assert flags == [{"rolsuper": False, "rolcreaterole": False, "rolcreatedb": False, "rolreplication": False,
                          "rolbypassrls": False}]
    assert scratch("SHOW timezone")[0]["TimeZone"] == "UTC"


def test_dbp_05_the_server_is_postgresql_18():
    assert scratch("SHOW server_version")[0]["server_version"].startswith("18")


@pytest.mark.xfail(strict=True, reason="measured: the platform's database image (deploy/images/postgres) lets "
                   "'postgres' sign in over the network with POSTGRES_PASSWORD (the same finding as "
                   "registry-api, README item 21). Not part of catalog-api; expected to fail until the "
                   "image is changed (branch 37 feat/proof-clean-run-and-runbook or a fix of the image).")
def test_dbp_04_the_superuser_does_not_sign_in_over_the_network():
    assert refused("postgres", "postgres", password=os.environ["POSTGRES_PASSWORD"])
    assert refused("postgres", "catalog", password=os.environ["POSTGRES_PASSWORD"])


def test_dbp_06_the_catalog_roles_connect_to_their_database_and_the_owner_creates_a_table():
    scratch("DROP TABLE IF EXISTS cat.dbp06")
    scratch("CREATE TABLE cat.dbp06 (x integer)")
    scratch("INSERT INTO cat.dbp06 VALUES (1)")
    assert scratch("SELECT x FROM cat.dbp06") == [{"x": 1}]
    scratch("DROP TABLE cat.dbp06")
    assert scratch("SELECT current_user AS who", user="catalog_app") == [{"who": "catalog_app"}]
    for statement in ("CREATE TABLE cat.dbp06 (x integer)", "CREATE TABLE public.dbp06 (x integer)",
                      "CREATE SCHEMA other"):
        with pytest.raises(psycopg.Error):
            scratch(statement, user="catalog_app")  # the day-to-day role makes no tables


def test_dbp_07_no_catalog_role_reaches_another_database_and_no_other_role_reaches_the_catalog():
    """The catalog's part of the refusals of DBP-07: 2 roles x 5 databases that are not theirs,
    and 6 other roles x the catalog database."""
    attempts = 0
    for role in ("catalog_owner", "catalog_app"):
        for dbname in (*OTHER_DATABASES, "postgres", "template1"):
            assert refused(role, dbname), (role, dbname)
            attempts += 1
    for role in OTHER_ROLES:
        assert refused(role, "catalog"), role
        attempts += 1
        cat.connect(role, host=SCRATCH, dbname=role.split("_")[0]).close()  # its own database works
    assert attempts == 16
    assert refused("catalog_owner", "catalog", password="wrong-password")
    assert refused("catalog_app", "catalog", password=os.environ["IFP_PW_CATALOG_OWNER"])


# ------------------------------------------------------------------ migrations


def _start_env() -> dict:
    return {**START_ENV, "IFP_PW_CATALOG_OWNER": os.environ["IFP_PW_CATALOG_OWNER"],
            "IFP_PW_CATALOG_APP": os.environ["IFP_PW_CATALOG_APP"]}


def _migrate(job: tuple) -> list:
    """Runs in a worker process: the migration step of the real start, at a common moment."""
    start_at, env = job
    os.environ.update(env)
    sys.path.insert(0, "/app")
    from app import config, startup

    settings = config.load_settings()
    while time.time() < start_at:
        time.sleep(0.001)
    return startup.migrate(settings)


def _noop(_: int) -> int:
    time.sleep(0.3)
    return os.getpid()


def test_dbp_08_six_instances_migrating_at_the_same_moment_apply_each_migration_once():
    """Six processes run the start's migration step (lock key 7803) at the same moment against an
    empty schema; 5 rounds."""
    context = multiprocessing.get_context("spawn")
    with context.Pool(6) as pool:
        pool.map(_noop, range(6))
        for number in range(5):
            empty_scratch()
            start_at = time.time() + 0.3
            results = pool.map(_migrate, [(start_at, _start_env())] * 6)
            assert sorted(results) == [[]] * 5 + [["0001_catalog.sql"]], (number, results)
            assert scratch("SELECT version, name FROM cat.schema_migration") == [
                {"version": "0001", "name": "0001_catalog.sql"}]
            assert scratch("SELECT count(*) AS n FROM information_schema.tables WHERE table_schema = 'cat'") == \
                [{"n": 7}]


def _start(folder: str, keys: str, **more) -> subprocess.CompletedProcess:
    """The start of the service up to the point where the server would listen: importing app.main
    runs settings, keys and migrations (app/startup.py)."""
    env = {**os.environ, **_start_env(), "IFP_KEYS_DIR": keys, "PYTHONPATH": folder, **more}
    return subprocess.run([sys.executable, "-c", "import app.main"], cwd=folder, env=env, capture_output=True,
                          text=True, timeout=180)


@pytest.fixture
def service_copy(tmp_path):
    """A copy of the service's files whose migrations folder a test can change, and a key folder
    laid out as the service's mounts are."""
    folder = tmp_path / "service"
    shutil.copytree("/app/app", folder / "app")
    shutil.copytree("/app/migrations", folder / "migrations")
    keys = tmp_path / "keys"
    keys.mkdir()
    os.symlink(os.path.join(cat.KEYS, "private", "catalog-api"), keys / "own")
    os.symlink(os.path.join(cat.KEYS, "public"), keys / "public")
    return str(folder), str(keys)


def test_dbp_09_a_migration_that_fails_half_way_is_rolled_back_and_the_next_start_retries(service_copy):
    """The second file creates a table, fills it, changes a table, then fails. The start stops
    with one plain sentence that names the file (so the container never becomes healthy and the
    service is not ready); nothing of the file stays; the first file stays applied. With the file
    corrected the next start applies it."""
    folder, keys = service_copy
    empty_scratch()
    broken = os.path.join(folder, "migrations", "0002_half.sql")
    with open(broken, "w", encoding="utf-8") as handle:
        handle.write("CREATE TABLE cat.half (x integer);\nINSERT INTO cat.half VALUES (1);\n"
                     "ALTER TABLE cat.owner ADD COLUMN half integer;\nSELECT 1 / 0;\n")
    stopped = _start(folder, keys)
    assert stopped.returncode == 1
    assert "catalog-api cannot start" in stopped.stderr and "0002_half.sql" in stopped.stderr
    assert "Traceback" not in stopped.stderr
    assert os.environ["IFP_PW_CATALOG_OWNER"] not in stopped.stderr + stopped.stdout
    assert scratch("SELECT version FROM cat.schema_migration ORDER BY version") == [{"version": "0001"}]
    assert scratch("SELECT to_regclass('cat.half') AS t") == [{"t": None}]
    columns = {row["column_name"] for row in scratch(
        "SELECT column_name FROM information_schema.columns WHERE table_schema = 'cat' AND table_name = 'owner'")}
    assert "half" not in columns
    assert _start(folder, keys).returncode == 1  # the same again: still stopped
    with open(broken, "w", encoding="utf-8") as handle:
        handle.write("CREATE TABLE cat.half (x integer);\nINSERT INTO cat.half VALUES (1);\n")
    started = _start(folder, keys)
    assert started.returncode == 0, started.stderr
    assert scratch("SELECT version FROM cat.schema_migration ORDER BY version") == [{"version": "0001"},
                                                                                   {"version": "0002"}]
    assert _start(folder, keys).returncode == 0
    assert scratch("SELECT x FROM cat.half") == [{"x": 1}]  # not applied a second time


def test_cat_14_a_second_start_against_the_same_database_applies_nothing(service_copy):
    folder, keys = service_copy
    empty_scratch()
    assert _start(folder, keys).returncode == 0
    first = scratch("SELECT version, checksum, applied_at FROM cat.schema_migration")
    assert _start(folder, keys).returncode == 0
    assert scratch("SELECT version, checksum, applied_at FROM cat.schema_migration") == first


def test_a_start_stops_when_an_applied_migration_was_changed(service_copy):
    folder, keys = service_copy
    empty_scratch()
    assert _start(folder, keys).returncode == 0
    with open(os.path.join(folder, "migrations", "0001_catalog.sql"), "a", encoding="utf-8") as handle:
        handle.write("\n-- changed after it was applied\n")
    stopped = _start(folder, keys)
    assert stopped.returncode == 1 and "0001_catalog.sql" in stopped.stderr and "Traceback" not in stopped.stderr


def test_a_start_stops_with_a_plain_sentence_when_the_owner_password_is_wrong(service_copy):
    folder, keys = service_copy
    stopped = _start(folder, keys, IFP_PW_CATALOG_OWNER="not-the-password")
    assert stopped.returncode == 1 and "catalog-api cannot start" in stopped.stderr
    assert "Traceback" not in stopped.stderr and "not-the-password" not in stopped.stderr + stopped.stdout
