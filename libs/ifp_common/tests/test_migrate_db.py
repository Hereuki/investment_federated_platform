"""Migrations against a real PostgreSQL: test plan cases LIB-18, LIB-19 and LIB-20.

These tests need a database, so they are skipped in the image's test stage. They run through
libs/ifp_common/compose.test.yaml, which starts a throw-away PostgreSQL next to the test
container and sets the LIBTEST_DB_* variables (see the README of this package).

Every test works in its own schema, so the tests do not disturb each other.
"""

import json
import os
import secrets
import subprocess
import sys

import pytest

# Read at import: the fixtures of conftest.py clean the environment for each test.
DB = {
    "host": os.environ.get("LIBTEST_DB_HOST", ""),
    "port": int(os.environ.get("LIBTEST_DB_PORT", "5432")),
    "dbname": os.environ.get("LIBTEST_DB_NAME", ""),
    "user": os.environ.get("LIBTEST_DB_USER", ""),
    "password": os.environ.get("LIBTEST_DB_PASSWORD", ""),
}

pytestmark = pytest.mark.skipif(not DB["host"], reason="needs PostgreSQL: run libs/ifp_common/compose.test.yaml")

LOCK_KEY = 7801


def connect():
    from ifp_common.migrate import connect_with_retry

    return connect_with_retry(wait_seconds=60, **DB)


@pytest.fixture
def db():
    connection = connect()
    yield connection
    connection.close()


@pytest.fixture
def schema(db):
    name = "t_" + secrets.token_hex(6)
    db.execute(f"CREATE SCHEMA {name}")
    yield name
    db.execute(f"DROP SCHEMA {name} CASCADE")


@pytest.fixture
def folder(tmp_path, schema):
    path = tmp_path / "migrations"
    path.mkdir()
    files = {
        "0001_events.sql": f"CREATE TABLE {schema}.event (id text PRIMARY KEY, note text);\n"
                           f"CREATE TABLE {schema}.mark (file text NOT NULL);\n"
                           f"INSERT INTO {schema}.mark VALUES ('0001');\n",
        "0002_payloads.sql": f"CREATE TABLE {schema}.payload (id text PRIMARY KEY, event_id text "
                             f"REFERENCES {schema}.event (id));\n"
                             f"INSERT INTO {schema}.mark VALUES ('0002');\n",
        "0003_index.sql": f"CREATE INDEX payload_event ON {schema}.payload (event_id);\n"
                          f"INSERT INTO {schema}.mark VALUES ('0003');\n"
                          f"INSERT INTO {schema}.event VALUES ('e1', '100% literal; a ''quoted'' text');\n",
    }
    for name, sql in files.items():
        (path / name).write_text(sql, encoding="utf-8", newline="\n")
    return path


def apply(folder, schema, **more):
    from ifp_common.migrate import apply_migrations

    return apply_migrations(folder=str(folder), lock_key=LOCK_KEY, schema=schema, **DB, **more)


def marks(db, schema) -> list[str]:
    return [row[0] for row in db.execute(f"SELECT file FROM {schema}.mark ORDER BY file").fetchall()]


def bookkeeping(db, schema) -> list[tuple]:
    return db.execute(f"SELECT version, name, checksum FROM {schema}.schema_migration ORDER BY version").fetchall()


def held_locks(db) -> int:
    return db.execute("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND objid::bigint = %s",
                      (LOCK_KEY,)).fetchone()[0]


ALL = ["0001_events.sql", "0002_payloads.sql", "0003_index.sql"]


# ---------------------------------------------------------------- LIB-18


def test_lib_18_db_three_files_on_an_empty_database_then_a_second_run_is_a_no_op(db, schema, folder):
    import hashlib

    assert apply(folder, schema) == ALL
    assert marks(db, schema) == ["0001", "0002", "0003"]  # each file ran once
    rows = bookkeeping(db, schema)
    assert [(version, name) for version, name, _ in rows] == [("0001", ALL[0]), ("0002", ALL[1]), ("0003", ALL[2])]
    assert rows[0][2] == hashlib.sha256((folder / ALL[0]).read_bytes()).hexdigest()
    assert db.execute(f"SELECT note FROM {schema}.event").fetchone()[0] == "100% literal; a 'quoted' text"
    assert db.execute(f"SELECT count(*) FROM {schema}.schema_migration WHERE applied_at <= now()").fetchone()[0] == 3

    assert apply(folder, schema) == []
    assert marks(db, schema) == ["0001", "0002", "0003"]
    assert len(bookkeeping(db, schema)) == 3
    assert held_locks(db) == 0  # the lock is not left behind

    (folder / "0004_more.sql").write_text(f"INSERT INTO {schema}.mark VALUES ('0004');\n", encoding="utf-8")
    assert apply(folder, schema) == ["0004_more.sql"]
    assert marks(db, schema) == ["0001", "0002", "0003", "0004"]


def test_lib_18_db_a_file_that_fails_is_rolled_back_whole(db, schema, folder):
    from ifp_common.migrate import MigrationError

    (folder / "0004_broken.sql").write_text(
        f"CREATE TABLE {schema}.half (id text);\nINSERT INTO {schema}.mark VALUES ('0004');\nSELEC 1;\n",
        encoding="utf-8")
    (folder / "0005_after.sql").write_text(f"INSERT INTO {schema}.mark VALUES ('0005');\n", encoding="utf-8")
    with pytest.raises(MigrationError) as error:
        apply(folder, schema)
    assert "0004_broken.sql" in str(error.value) and DB["password"] not in str(error.value)
    # the three good files stay; nothing of the broken file stays; the file after it did not run
    assert marks(db, schema) == ["0001", "0002", "0003"]
    assert db.execute("SELECT to_regclass(%s)", (f"{schema}.half",)).fetchone()[0] is None
    assert [row[0] for row in bookkeeping(db, schema)] == ["0001", "0002", "0003"]
    assert held_locks(db) == 0

    (folder / "0004_broken.sql").write_text(
        f"CREATE TABLE {schema}.half (id text);\nINSERT INTO {schema}.mark VALUES ('0004');\n", encoding="utf-8")
    assert apply(folder, schema) == ["0004_broken.sql", "0005_after.sql"]


# ---------------------------------------------------------------- LIB-19


INSTANCE = r"""
import json, os, sys
from ifp_common.migrate import apply_migrations
db = json.loads(os.environ["LIBTEST_DB_JSON"])
applied = apply_migrations(folder=sys.argv[1], lock_key=int(sys.argv[3]), schema=sys.argv[2], **db)
print("RESULT " + json.dumps(applied))
"""


def start_instance(folder, schema) -> subprocess.Popen:
    env = {"PATH": os.environ.get("PATH", ""), "IFP_SERVICE": "migrate-test", "IFP_CELL": "eu", "IFP_REGION": "EU",
           "LIBTEST_DB_JSON": json.dumps(DB), "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.Popen([sys.executable, "-c", INSTANCE, str(folder), schema, str(LOCK_KEY)],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)


def result_of(process: subprocess.Popen) -> tuple[list[str], list[dict], str]:
    out, err = process.communicate(timeout=120)
    assert process.returncode == 0, err
    applied, events = None, []
    for line in out.splitlines():
        if line.startswith("RESULT "):
            applied = json.loads(line[len("RESULT "):])
        elif line.startswith("{"):
            events.append(json.loads(line))
    assert applied is not None, out
    return applied, events, err


def test_lib_19_db_two_processes_at_the_same_time(db, schema, folder):
    """The first file sleeps for two seconds, so the process that got the lock still holds
    it when the other one asks."""
    first = folder / "0001_events.sql"
    first.write_text(first.read_text(encoding="utf-8") + "SELECT pg_sleep(2);\n", encoding="utf-8", newline="\n")

    processes = [start_instance(folder, schema), start_instance(folder, schema)]
    results = [result_of(process) for process in processes]

    assert all(err == "" for _, _, err in results)  # no error, no traceback
    assert sorted((applied for applied, _, _ in results), key=len) == [[], ALL]  # one did the work
    assert marks(db, schema) == ["0001", "0002", "0003"]  # no file ran twice
    assert len(bookkeeping(db, schema)) == 3
    waiter = [events for applied, events, _ in results if applied == []][0]
    assert any(event["event"] == "migrations_waiting" for event in waiter)  # the other one waited
    assert held_locks(db) == 0


def test_lib_19_db_four_processes_at_the_same_time(db, schema, folder):
    processes = [start_instance(folder, schema) for _ in range(4)]
    results = [result_of(process) for process in processes]
    assert sorted(len(applied) for applied, _, _ in results) == [0, 0, 0, 3]
    assert marks(db, schema) == ["0001", "0002", "0003"]
    assert held_locks(db) == 0


def test_lib_19_db_the_lock_is_the_advisory_lock_of_the_given_key(db, schema, folder):
    """While another session holds the advisory lock with this key, nothing is applied; when
    it lets go, the run goes through."""
    from ifp_common.migrate import MigrationError

    other = connect()
    try:
        assert other.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_KEY,)).fetchone()[0] is True
        with pytest.raises(MigrationError, match="held the migration lock"):
            apply(folder, schema, lock_wait_seconds=1)
        assert db.execute("SELECT to_regclass(%s)", (f"{schema}.mark",)).fetchone()[0] is None
        other.execute("SELECT pg_advisory_unlock(%s)", (LOCK_KEY,))
        assert apply(folder, schema, lock_wait_seconds=1) == ALL
    finally:
        other.close()


def test_lib_19_db_a_process_that_dies_gives_the_lock_back(db, schema, folder):
    """The lock belongs to the database session. A connection that is closed without an
    unlock - a container that was killed - does not block the next start."""
    other = connect()
    assert other.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_KEY,)).fetchone()[0] is True
    other.close()
    assert apply(folder, schema, lock_wait_seconds=5) == ALL


# ---------------------------------------------------------------- LIB-20


def test_lib_20_db_a_changed_applied_file_stops_the_next_start_with_its_name(db, schema, folder):
    from ifp_common.migrate import MigrationError

    assert apply(folder, schema) == ALL
    changed = folder / "0002_payloads.sql"
    changed.write_text(changed.read_text(encoding="utf-8") + "-- one more line\n", encoding="utf-8", newline="\n")
    (folder / "0004_more.sql").write_text(f"INSERT INTO {schema}.mark VALUES ('0004');\n", encoding="utf-8")
    with pytest.raises(MigrationError) as error:
        apply(folder, schema)
    assert "0002_payloads.sql" in str(error.value)
    assert marks(db, schema) == ["0001", "0002", "0003"]  # the new file did not run either
    assert held_locks(db) == 0


# ---------------------------------------------------------------- the connection


def test_db_a_wrong_password_stops_with_a_plain_message_and_never_prints_the_password(schema, folder, capsys):
    from ifp_common.migrate import MigrationError

    wrong = dict(DB, password="wrong-" + secrets.token_hex(8))
    from ifp_common.migrate import apply_migrations

    with pytest.raises(MigrationError) as error:
        apply_migrations(folder=str(folder), lock_key=LOCK_KEY, schema=schema, connect_wait_seconds=2, **wrong)
    out = capsys.readouterr().out
    assert DB["user"] in str(error.value)
    assert wrong["password"] not in str(error.value) and wrong["password"] not in out
    assert "db_auth_failed" in out


def test_db_a_host_that_does_not_exist_stops_after_the_wait(schema, folder, capsys):
    from ifp_common.migrate import MigrationError, apply_migrations

    nowhere = dict(DB, host="no-such-host.invalid")
    with pytest.raises(MigrationError, match="cannot be reached"):
        apply_migrations(folder=str(folder), lock_key=LOCK_KEY, schema=schema, connect_wait_seconds=1, **nowhere)
    assert "db_unreachable" in capsys.readouterr().out
