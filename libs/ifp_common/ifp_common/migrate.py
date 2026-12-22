"""Migrations (tokens.md, section 8.11; data-model.md, section 1).

Each service that owns tables applies its own numbered SQL files at start, signed in as its
owner role:

    applied = apply_migrations(host="audit-db-eu", dbname="audit", user="audit_owner",
                               password=db_password("audit_owner"),
                               folder="/app/migrations", lock_key=7801, schema="aud")

Rules:
- A file is named NNNN_<name>.sql (four digits, then lower-case letters, digits and
  underscores). Files are applied in the order of their numbers.
- Each file runs in one transaction together with its bookkeeping row, so a file is either
  applied whole and recorded, or not at all. A file must not hold BEGIN or COMMIT itself.
- The whole run holds one PostgreSQL advisory lock (pg_advisory_lock with `lock_key`). A
  second instance that starts at the same time waits, then finds everything applied and
  does nothing.
- Bookkeeping: table schema_migration (version, name, checksum, applied_at).
- A file that was changed, renamed or removed after it was applied stops the start, with
  the file's name. So does a new file with a number below one that is already applied.
- The first connection is retried once a second for 60 seconds (README.md, section 3).

The logic (run) works on a small "store" interface, so it is unit-tested with a store in
memory; PostgresStore is the real one, tested against PostgreSQL (see README).
"""

from __future__ import annotations

import hashlib
import os
import re
import time
from dataclasses import dataclass
from typing import Protocol

from ifp_common.logging import log_event

TABLE = "schema_migration"
FILE_NAME = re.compile(r"^(\d{4})_[a-z0-9_]+\.sql$")
_SCHEMA_NAME = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
CONNECT_WAIT_SECONDS = 60.0
LOCK_WAIT_SECONDS = 300.0
LOCK_POLL_SECONDS = 0.5


class MigrationError(Exception):
    """The migrations cannot be applied. A plain message that names the file; never a
    password. A service lets it stop the start."""


@dataclass(frozen=True)
class Migration:
    version: str  # "0001"
    name: str  # the file name, "0001_events.sql"
    checksum: str  # SHA-256 of the file's bytes, hex
    sql: str


class Store(Protocol):
    """What run() needs from a database."""

    def try_lock(self, key: int) -> bool: ...
    def unlock(self, key: int) -> None: ...
    def ensure_table(self) -> None: ...
    def applied(self) -> dict[str, tuple[str, str]]: ...  # version -> (name, checksum)
    def apply(self, migration: Migration) -> None: ...  # the file and its row, one transaction


def read_folder(folder: str) -> list[Migration]:
    """The migration files of a folder, in order. Files that do not end in .sql are ignored;
    a .sql file with a wrong name, or two files with one number, are refused."""
    if not os.path.isdir(folder):
        raise MigrationError(f"The migrations folder {folder} does not exist.")
    found: dict[str, Migration] = {}
    for name in sorted(os.listdir(folder)):
        if not name.endswith(".sql"):
            continue
        match = FILE_NAME.fullmatch(name)
        if match is None:
            raise MigrationError(
                f"The migration file {name} has a wrong name. Use NNNN_<name>.sql: four digits, "
                "then lower-case letters, digits and underscores."
            )
        version = match.group(1)
        if version in found:
            raise MigrationError(f"The migration files {found[version].name} and {name} have the same number.")
        with open(os.path.join(folder, name), "rb") as handle:
            data = handle.read()
        try:
            sql = data.decode("utf-8")
        except UnicodeDecodeError:
            raise MigrationError(f"The migration file {name} is not UTF-8 text.") from None
        found[version] = Migration(version=version, name=name, checksum=hashlib.sha256(data).hexdigest(), sql=sql)
    return [found[version] for version in sorted(found)]


def pending(files: list[Migration], applied: dict[str, tuple[str, str]]) -> list[Migration]:
    """The files still to apply. Refuses, with the file's name, when what was applied before
    no longer agrees with the files."""
    by_version = {migration.version: migration for migration in files}
    for version in sorted(applied):
        name, checksum = applied[version]
        migration = by_version.get(version)
        if migration is None:
            raise MigrationError(
                f"The migration file {name} was applied before, but it is no longer in the folder. "
                "An applied migration is never removed."
            )
        if migration.name != name:
            raise MigrationError(
                f"The migration file {migration.name} was applied before under the name {name}. "
                "An applied migration is never renamed."
            )
        if migration.checksum != checksum:
            raise MigrationError(
                f"The migration file {migration.name} was changed after it was applied. "
                "An applied migration is never changed; add a new file instead."
            )
    newest = max(applied) if applied else ""
    todo = [migration for migration in files if migration.version not in applied]
    for migration in todo:
        if migration.version < newest:
            raise MigrationError(
                f"The migration file {migration.name} is new, but number {newest} is already applied. "
                "A new migration gets a number above every applied one."
            )
    return todo


def run(
    store: Store,
    folder: str,
    lock_key: int,
    *,
    lock_wait_seconds: float = LOCK_WAIT_SECONDS,
    sleep=time.sleep,
    monotonic=time.monotonic,
) -> list[str]:
    """Apply what is pending, under the advisory lock. Returns the names of the files this
    call applied, in order ([] when there was nothing to do)."""
    if isinstance(lock_key, bool) or not isinstance(lock_key, int):
        raise ValueError("lock_key is a whole number")
    files = read_folder(folder)

    started = monotonic()
    waiting_logged = False
    while not store.try_lock(lock_key):
        if not waiting_logged:
            log_event("migrations_waiting", lock_key=lock_key)
            waiting_logged = True
        if monotonic() - started > lock_wait_seconds:
            raise MigrationError(
                "Another instance has held the migration lock for too long. Nothing was applied here."
            )
        sleep(LOCK_POLL_SECONDS)

    done: list[str] = []
    try:
        store.ensure_table()
        for migration in pending(files, store.applied()):
            try:
                store.apply(migration)
            except Exception as exc:
                reason = (str(exc).strip().splitlines() or [type(exc).__name__])[0]
                raise MigrationError(
                    f"The migration file {migration.name} could not be applied and was rolled back: {reason}"
                ) from exc
            done.append(migration.name)
            log_event("migration_applied", file=migration.name)
    finally:
        store.unlock(lock_key)
    log_event("migrations_done", applied=len(done), present=len(files))
    return done


class PostgresStore:
    """The store on a psycopg connection in autocommit mode."""

    def __init__(self, connection, schema: str | None = None):
        from psycopg import sql

        if schema is not None and not _SCHEMA_NAME.fullmatch(schema):
            raise ValueError("a schema name is lower-case letters, digits and underscores")
        self._connection = connection
        self._sql = sql
        self._table = sql.Identifier(schema, TABLE) if schema else sql.Identifier(TABLE)

    def try_lock(self, key: int) -> bool:
        row = self._connection.execute("SELECT pg_try_advisory_lock(%s)", (key,)).fetchone()
        return bool(row[0])

    def unlock(self, key: int) -> None:
        self._connection.execute("SELECT pg_advisory_unlock(%s)", (key,))

    def ensure_table(self) -> None:
        self._connection.execute(
            self._sql.SQL(
                "CREATE TABLE IF NOT EXISTS {} ("
                "version text PRIMARY KEY, "
                "name text NOT NULL, "
                "checksum text NOT NULL, "
                "applied_at timestamptz NOT NULL DEFAULT now())"
            ).format(self._table)
        )

    def applied(self) -> dict[str, tuple[str, str]]:
        rows = self._connection.execute(
            self._sql.SQL("SELECT version, name, checksum FROM {} ORDER BY version").format(self._table)
        ).fetchall()
        return {version: (name, checksum) for version, name, checksum in rows}

    def apply(self, migration: Migration) -> None:
        with self._connection.transaction():
            # No parameters: the file is sent as it is and may hold several statements.
            self._connection.execute(migration.sql)
            self._connection.execute(
                self._sql.SQL("INSERT INTO {} (version, name, checksum) VALUES (%s, %s, %s)").format(self._table),
                (migration.version, migration.name, migration.checksum),
            )


def connect_with_retry(*, host: str, port: int, dbname: str, user: str, password: str,
                       wait_seconds: float = CONNECT_WAIT_SECONDS, sleep=time.sleep, monotonic=time.monotonic):
    """A psycopg connection in autocommit mode. The first connection is tried once a second
    for `wait_seconds`: a database can be marked healthy a moment before it accepts every
    role's sign-in."""
    import psycopg

    started = monotonic()
    logged = False
    while True:
        try:
            return psycopg.connect(
                host=host, port=port, dbname=dbname, user=user, password=password,
                autocommit=True, connect_timeout=5, application_name="ifp-migrate",
            )
        except psycopg.OperationalError as exc:
            auth = getattr(exc, "sqlstate", None) in ("28P01", "28000") or "authentication failed" in str(exc)
            if not logged:
                log_event("db_auth_failed" if auth else "db_waiting", "warning", host=host, dbname=dbname, role=user)
                logged = True
            if monotonic() - started > wait_seconds:
                log_event("db_auth_failed" if auth else "db_unreachable", "error", host=host, dbname=dbname, role=user)
                raise MigrationError(
                    f"The database {dbname} on {host} "
                    + ("refused the sign-in of role " + user if auth else "cannot be reached")
                    + f" after {int(wait_seconds)} seconds."
                ) from None
            sleep(1.0)


def apply_migrations(
    *,
    host: str,
    dbname: str,
    user: str,
    password: str,
    folder: str,
    lock_key: int,
    port: int = 5432,
    schema: str | None = None,
    connect_wait_seconds: float = CONNECT_WAIT_SECONDS,
    lock_wait_seconds: float = LOCK_WAIT_SECONDS,
) -> list[str]:
    """Apply the numbered files NNNN_name.sql of `folder` in order, each in one transaction,
    under a PostgreSQL advisory lock, and record them in the table schema_migration. Returns
    the names of the files this call applied.

    `schema`: the owner's main schema, where schema_migration lives ("aud"). Without it the
    table is found through the role's search path.
    """
    connection = connect_with_retry(
        host=host, port=port, dbname=dbname, user=user, password=password, wait_seconds=connect_wait_seconds
    )
    try:
        return run(PostgresStore(connection, schema), folder, lock_key, lock_wait_seconds=lock_wait_seconds)
    finally:
        connection.close()
