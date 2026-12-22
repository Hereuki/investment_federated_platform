"""Migrations: the logic of test plan cases LIB-18 to LIB-20, against a store in memory.

The same cases against a real PostgreSQL are in test_migrate_db.py; they run through
libs/ifp_common/compose.test.yaml (see the README)."""

import os
import threading
import time

import pytest

from ifp_common import migrate
from ifp_common.migrate import Migration, MigrationError, pending, read_folder, run


class Database:
    """What two instances of a service share: one lock, one bookkeeping table, the "tables"
    the files made."""

    def __init__(self):
        self.guard = threading.Lock()
        self.lock_holder = None
        self.table_exists = False
        self.rows: dict[str, tuple[str, str]] = {}
        self.executed: list[str] = []


class MemoryStore:
    """One connection to the database in memory."""

    def __init__(self, database: Database, name: str = "one", apply_seconds: float = 0.0, fail_on: str | None = None):
        self.database, self.name = database, name
        self.apply_seconds, self.fail_on = apply_seconds, fail_on
        self.lock_tries = 0

    def try_lock(self, key: int) -> bool:
        self.lock_tries += 1
        with self.database.guard:
            if self.database.lock_holder is None:
                self.database.lock_holder = (self.name, key)
                return True
            return False

    def unlock(self, key: int) -> None:
        with self.database.guard:
            assert self.database.lock_holder == (self.name, key), "unlocked a lock it does not hold"
            self.database.lock_holder = None

    def ensure_table(self) -> None:
        assert self.database.lock_holder and self.database.lock_holder[0] == self.name, "worked without the lock"
        self.database.table_exists = True

    def applied(self) -> dict[str, tuple[str, str]]:
        assert self.database.table_exists
        return dict(self.database.rows)

    def apply(self, migration: Migration) -> None:
        assert self.database.lock_holder and self.database.lock_holder[0] == self.name, "applied without the lock"
        time.sleep(self.apply_seconds)
        if migration.name == self.fail_on:
            raise RuntimeError('syntax error at or near "TABLEE"\nLINE 1: CREATE TABLEE')
        assert migration.version not in self.database.rows, "applied a file twice"
        self.database.executed.append(migration.sql)
        self.database.rows[migration.version] = (migration.name, migration.checksum)


@pytest.fixture
def folder(tmp_path):
    path = tmp_path / "migrations"
    path.mkdir()
    for name, sql in (("0001_events.sql", "CREATE TABLE event (id text);"),
                      ("0002_payloads.sql", "CREATE TABLE payload (id text);"),
                      ("0003_index.sql", "CREATE INDEX event_id ON event (id);")):
        (path / name).write_text(sql, encoding="utf-8", newline="\n")
    return path


NO_SLEEP = {"sleep": lambda seconds: None}


# ---------------------------------------------------------------- LIB-18


def test_lib_18_three_files_are_applied_once_each_in_order_and_a_second_run_does_nothing(folder, log_lines):
    database = Database()
    log_lines()
    first = run(MemoryStore(database), str(folder), 7801)
    assert first == ["0001_events.sql", "0002_payloads.sql", "0003_index.sql"]
    assert database.executed == ["CREATE TABLE event (id text);", "CREATE TABLE payload (id text);",
                                 "CREATE INDEX event_id ON event (id);"]
    assert sorted(database.rows) == ["0001", "0002", "0003"]
    assert database.lock_holder is None  # the lock was given back
    lines = log_lines()
    assert [line["detail"]["file"] for line in lines if line["event"] == "migration_applied"] == first
    assert [line["detail"] for line in lines if line["event"] == "migrations_done"] == [{"applied": 3, "present": 3}]

    second = run(MemoryStore(database), str(folder), 7801)
    assert second == []
    assert len(database.executed) == 3
    assert database.lock_holder is None
    assert [line["detail"] for line in log_lines() if line["event"] == "migrations_done"] == [
        {"applied": 0, "present": 3}]


def test_lib_18_a_new_file_is_applied_alone_on_the_next_start(folder):
    database = Database()
    run(MemoryStore(database), str(folder), 1)
    (folder / "0004_more.sql").write_text("ALTER TABLE event ADD COLUMN more text;", encoding="utf-8")
    assert run(MemoryStore(database), str(folder), 1) == ["0004_more.sql"]
    assert len(database.executed) == 4
    assert run(MemoryStore(database), str(folder), 1) == []


def test_lib_18_an_empty_folder_is_fine_and_a_missing_one_is_not(tmp_path):
    empty = tmp_path / "none"
    empty.mkdir()
    (empty / "README.md").write_text("not a migration", encoding="utf-8")
    database = Database()
    assert run(MemoryStore(database), str(empty), 1) == []
    assert database.table_exists
    with pytest.raises(MigrationError, match="does not exist"):
        run(MemoryStore(database), str(tmp_path / "missing"), 1)
    assert database.lock_holder is None


def test_lib_18_a_file_that_fails_stops_the_run_names_the_file_and_gives_the_lock_back(folder, log_lines):
    database = Database()
    with pytest.raises(MigrationError) as error:
        run(MemoryStore(database, fail_on="0002_payloads.sql"), str(folder), 1)
    message = str(error.value)
    assert "0002_payloads.sql" in message and "TABLEE" in message and "\n" not in message
    assert sorted(database.rows) == ["0001"]  # the first stays, the failed one left no row
    assert database.lock_holder is None
    # once the cause is gone, the next start goes on where this one stopped
    assert run(MemoryStore(database), str(folder), 1) == ["0002_payloads.sql", "0003_index.sql"]


# ---------------------------------------------------------------- LIB-19


def test_lib_19_two_instances_at_the_same_time_one_waits_and_nothing_is_applied_twice(folder):
    database = Database()
    stores = [MemoryStore(database, "one", apply_seconds=0.05), MemoryStore(database, "two", apply_seconds=0.05)]
    results, errors = {}, []
    start = threading.Barrier(2)

    def instance(store: MemoryStore) -> None:
        try:
            start.wait(timeout=5)
            results[store.name] = run(store, str(folder), 7801, sleep=lambda seconds: time.sleep(0.01))
        except BaseException as exc:  # the store's own asserts land here too
            errors.append(exc)

    threads = [threading.Thread(target=instance, args=(store,)) for store in stores]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert errors == []
    assert sorted(results.values(), key=len) == [[], ["0001_events.sql", "0002_payloads.sql", "0003_index.sql"]]
    assert len(database.executed) == 3 and sorted(database.rows) == ["0001", "0002", "0003"]
    waited = [store for store in stores if results[store.name] == []][0]
    assert waited.lock_tries > 1  # it really waited for the other one
    assert database.lock_holder is None


def test_lib_19_many_instances_many_times(folder):
    for _ in range(20):
        database = Database()
        results, errors = [], []
        start = threading.Barrier(4)

        def instance(name: str) -> None:
            try:
                start.wait(timeout=5)
                results.append(run(MemoryStore(database, name), str(folder), 1, sleep=lambda seconds: time.sleep(0.001)))
            except BaseException as exc:
                errors.append(exc)

        threads = [threading.Thread(target=instance, args=(f"i{n}",)) for n in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        assert errors == []
        assert sorted(len(result) for result in results) == [0, 0, 0, 3]
        assert len(database.executed) == 3


def test_lib_19_an_instance_that_waits_too_long_stops_with_an_error_and_applies_nothing(folder):
    database = Database()
    database.lock_holder = ("another", 1)  # someone else holds the lock and never gives it back
    clock = iter(range(0, 10_000, 100))
    with pytest.raises(MigrationError, match="held the migration lock"):
        run(MemoryStore(database, "late"), str(folder), 1, lock_wait_seconds=300,
            sleep=lambda seconds: None, monotonic=lambda: next(clock))
    assert database.executed == [] and database.lock_holder == ("another", 1)


def test_lib_19_the_lock_is_given_back_when_the_files_are_refused(folder):
    database = Database()
    run(MemoryStore(database), str(folder), 1)
    (folder / "0002_payloads.sql").write_text("CREATE TABLE payload (id text, more text);", encoding="utf-8")
    with pytest.raises(MigrationError):
        run(MemoryStore(database), str(folder), 1)
    assert database.lock_holder is None


# ---------------------------------------------------------------- LIB-20


def test_lib_20_a_changed_applied_file_stops_the_next_start_with_the_files_name(folder):
    database = Database()
    run(MemoryStore(database), str(folder), 7801)
    (folder / "0002_payloads.sql").write_text("CREATE TABLE payload (id text, more text);", encoding="utf-8",
                                              newline="\n")
    with pytest.raises(MigrationError) as error:
        run(MemoryStore(database), str(folder), 7801)
    assert "0002_payloads.sql" in str(error.value) and "changed" in str(error.value)
    assert "0001_events.sql" not in str(error.value) and "0003_index.sql" not in str(error.value)
    assert len(database.executed) == 3  # nothing ran


def test_lib_20_one_changed_byte_is_enough_even_white_space(folder):
    database = Database()
    run(MemoryStore(database), str(folder), 1)
    path = folder / "0003_index.sql"
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(MigrationError, match="0003_index.sql"):
        run(MemoryStore(database), str(folder), 1)
    path.write_bytes(path.read_bytes()[:-1])  # put back: the start works again
    assert run(MemoryStore(database), str(folder), 1) == []


def test_lib_20_a_removed_or_renamed_applied_file_stops_the_start(folder):
    database = Database()
    run(MemoryStore(database), str(folder), 1)
    os.rename(folder / "0002_payloads.sql", folder / "0002_payload_store.sql")
    with pytest.raises(MigrationError) as error:
        run(MemoryStore(database), str(folder), 1)
    assert "0002_payload_store.sql" in str(error.value) and "0002_payloads.sql" in str(error.value)
    os.remove(folder / "0002_payload_store.sql")
    with pytest.raises(MigrationError, match="0002_payloads.sql"):
        run(MemoryStore(database), str(folder), 1)


def test_lib_20_a_new_file_with_a_number_below_an_applied_one_stops_the_start(folder):
    database = Database()
    os.rename(folder / "0002_payloads.sql", folder / "0005_payloads.sql")
    run(MemoryStore(database), str(folder), 1)  # 0001, 0003, 0005
    (folder / "0004_late.sql").write_text("SELECT 1;", encoding="utf-8")
    with pytest.raises(MigrationError, match="0004_late.sql"):
        run(MemoryStore(database), str(folder), 1)
    assert len(database.executed) == 3


# ---------------------------------------------------------------- the files


@pytest.mark.parametrize("name", ["1_events.sql", "001_events.sql", "00001_events.sql", "0001-events.sql",
                                  "0001_Events.sql", "0001_.sql", "0001.sql", "events.sql", "0001_events.SQL.sql",
                                  "0001_ev ents.sql"])
def test_a_sql_file_with_a_wrong_name_is_refused_with_its_name(tmp_path, name):
    (tmp_path / name).write_text("SELECT 1;", encoding="utf-8")
    with pytest.raises(MigrationError) as error:
        read_folder(str(tmp_path))
    assert name in str(error.value)


def test_two_files_with_one_number_are_refused(tmp_path):
    (tmp_path / "0001_a.sql").write_text("SELECT 1;", encoding="utf-8")
    (tmp_path / "0001_b.sql").write_text("SELECT 2;", encoding="utf-8")
    with pytest.raises(MigrationError) as error:
        read_folder(str(tmp_path))
    assert "0001_a.sql" in str(error.value) and "0001_b.sql" in str(error.value)


def test_files_are_read_in_number_order_with_a_checksum_of_their_bytes(tmp_path):
    import hashlib

    (tmp_path / "0010_b.sql").write_bytes(b"SELECT 10;\n")
    (tmp_path / "0002_a.sql").write_bytes("SELECT '\u00e9';\n".encode("utf-8"))
    (tmp_path / "notes.txt").write_text("ignored", encoding="utf-8")
    files = read_folder(str(tmp_path))
    assert [item.name for item in files] == ["0002_a.sql", "0010_b.sql"]
    assert [item.version for item in files] == ["0002", "0010"]
    assert files[1].checksum == hashlib.sha256(b"SELECT 10;\n").hexdigest()
    assert files[0].sql == "SELECT '\u00e9';\n"
    (tmp_path / "0011_bad.sql").write_bytes(b"\xff\xfe")
    with pytest.raises(MigrationError, match="0011_bad.sql"):
        read_folder(str(tmp_path))


def test_pending():
    one = Migration("0001", "0001_a.sql", "c1", "SELECT 1;")
    two = Migration("0002", "0002_b.sql", "c2", "SELECT 2;")
    assert pending([one, two], {}) == [one, two]
    assert pending([one, two], {"0001": ("0001_a.sql", "c1")}) == [two]
    assert pending([one, two], {"0001": ("0001_a.sql", "c1"), "0002": ("0002_b.sql", "c2")}) == []
    with pytest.raises(MigrationError, match="0001_a.sql"):
        pending([one, two], {"0001": ("0001_a.sql", "other")})
    with pytest.raises(MigrationError, match="0002_b.sql"):
        pending([one], {"0001": ("0001_a.sql", "c1"), "0002": ("0002_b.sql", "c2")})


@pytest.mark.parametrize("key", [None, "7801", 1.5, True])
def test_the_lock_key_is_a_whole_number(folder, key):
    with pytest.raises(ValueError):
        run(MemoryStore(Database()), str(folder), key)


def test_a_schema_name_cannot_carry_sql():
    for bad in ("aud; DROP TABLE x", 'aud"', "Aud", "", "a b"):
        if bad == "":
            continue  # no schema: the table is found through the search path
        with pytest.raises(ValueError):
            migrate.PostgresStore(object(), bad)
