"""The two databases of tick-ingest (docs/contracts/api/stream.md, 6.2 and 6.4; data-model.md 2.6,
2.7 and 4). Blocking psycopg; the stream loop calls them through asyncio.to_thread, one call at a
time.

    record-db as tick_writer   ts.tick (append, ON CONFLICT DO NOTHING), quarantine.rejected_record,
                               ctl.wall (read). One open transaction per window: the rows are
                               inserted, the audit event is written, then the transaction commits
                               (or rolls back if the event was not accepted).
    live-db as live_owner      the migrations (lock key 7811) and the walls and region of this cell
                               into live.wall and live.cell; closed before any tick is read.
    live-db as live_writer     the upsert of live.latest_value, one transaction per window.

A connection that fails is dropped and opened again at the next call. No tick value is logged.
"""

from __future__ import annotations

import contextlib
import datetime

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from ifp_common.logging import log_event
from ifp_common.migrate import apply_migrations, connect_with_retry

from app.messages import Reject, Tick

LIVE_MIGRATION_LOCK = 7811
MIGRATIONS_DIR = "/app/migrations"
CONNECT_TIMEOUT_SECONDS = 5

TICK_COLUMNS = ("series_id", "subject_class", "subject_id", "kind", "ts", "seq", "value", "unit", "walls",
                "residency", "known_at", "source", "batch_id")
UPSERT = """
INSERT INTO live.latest_value (series_id, subject_class, subject_id, kind, value, unit, ts, seq,
                               known_at, walls, residency, source, updated_at)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now())
ON CONFLICT (series_id) DO UPDATE SET value = EXCLUDED.value, unit = EXCLUDED.unit,
    ts = EXCLUDED.ts, seq = EXCLUDED.seq, known_at = EXCLUDED.known_at,
    walls = EXCLUDED.walls, residency = EXCLUDED.residency, source = EXCLUDED.source,
    updated_at = now()
WHERE (EXCLUDED.ts, EXCLUDED.seq) > (live.latest_value.ts, live.latest_value.seq)
"""


class StoreDown(Exception):
    """A database cannot be reached or refused the connection: the window is tried again."""


def map_refusal(exc: psycopg.Error) -> tuple[str, str]:
    """The quarantine reason of a tick the database refused (data-model.md 2.4: the second
    barrier), as batch ingestion maps it."""
    message = (exc.diag.message_primary or "") if exc.diag else ""
    state = exc.sqlstate or ""
    if message in ("ifp:unknown_wall", "ifp:walls_not_canonical"):
        return "unknown_wall", message
    if message == "ifp:wrong_residency":
        return "wrong_residency", message
    if state == "23502" and getattr(exc.diag, "column_name", None) == "walls":
        return "missing_wall_tag", "database:23502"
    return "shape_violation", f"database:{state}"


def row_level(exc: Exception) -> bool:
    """A refusal caused by the row (it goes to the quarantine), not by the connection. A row the
    database refuses as of an unknown source or as a change is a defect: not row level."""
    if not isinstance(exc, (psycopg.errors.IntegrityError, psycopg.errors.DataError)):
        return False
    message = (exc.diag.message_primary or "") if exc.diag else ""
    return message not in ("ifp:unknown_source", "ifp:append_only")


def live_owner_step(*, host: str, port: int, dbname: str, password: str, walls: dict, region: str,
                    folder: str = MIGRATIONS_DIR, wait_seconds: float = 60.0) -> list[str]:
    """Start-up (stream.md 6.5): the migrations of live-db, then this cell's walls (added, never
    removed) and region. A live-db that holds another region stops the start."""
    applied = apply_migrations(host=host, port=port, dbname=dbname, user="live_owner", password=password,
                               folder=folder, lock_key=LIVE_MIGRATION_LOCK, schema="live",
                               connect_wait_seconds=wait_seconds)
    connection = connect_with_retry(host=host, port=port, dbname=dbname, user="live_owner", password=password,
                                    wait_seconds=wait_seconds)
    try:
        with connection.transaction():
            for wall_id in sorted(walls):
                connection.execute("INSERT INTO live.wall (wall_id) VALUES (%s) ON CONFLICT (wall_id) DO NOTHING",
                                   (wall_id,))
            connection.execute("INSERT INTO live.cell (one, region) VALUES (true, %s) ON CONFLICT (one) DO NOTHING",
                               (region,))
            held = connection.execute("SELECT region FROM live.cell").fetchone()[0]
    finally:
        connection.close()
    if held != region:
        raise RuntimeError(f"live-db {host} holds the latest values of region {held}, not {region}")
    return applied


@contextlib.contextmanager
def _savepoint(connection):
    """A savepoint inside the open transaction, written out (the window's transaction is opened
    and ended by RecordStore itself, never by a transaction block)."""
    connection.execute("SAVEPOINT tick_window")
    try:
        yield
    except BaseException:
        connection.execute("ROLLBACK TO SAVEPOINT tick_window")
        raise
    connection.execute("RELEASE SAVEPOINT tick_window")


def _connect(*, host: str, port: int, dbname: str, user: str, password: str, autocommit: bool):
    try:
        return psycopg.connect(host=host, port=port, dbname=dbname, user=user, password=password,
                               autocommit=autocommit, connect_timeout=CONNECT_TIMEOUT_SECONDS,
                               application_name="tick-ingest")
    except psycopg.Error as exc:
        log_event("db_unreachable", "warning", host=host, role=user, error=type(exc).__name__)
        raise StoreDown(f"{host} as {user}") from None


class RecordStore:
    """record-db as tick_writer."""

    def __init__(self, *, host: str, port: int, dbname: str, password: str):
        self._args = {"host": host, "port": port, "dbname": dbname, "user": "tick_writer", "password": password}
        self._connection: psycopg.Connection | None = None

    def _conn(self) -> psycopg.Connection:
        if self._connection is None or self._connection.closed:
            self._connection = _connect(autocommit=False, **self._args)
        return self._connection

    def _drop(self) -> None:
        if self._connection is not None:
            try:
                self._connection.close()
            except Exception:  # noqa: BLE001
                pass
        self._connection = None

    def ping(self) -> bool:
        try:
            with psycopg.connect(connect_timeout=2, autocommit=True, application_name="tick-ingest", **self._args) as c:
                c.execute("SELECT 1")
            return True
        except psycopg.Error:
            return False

    def walls(self) -> frozenset[str]:
        """ctl.wall, read at start and again every 60 seconds (stream.md 6.3, rule 2)."""
        try:
            connection = self._conn()
            rows = connection.execute("SELECT wall_id FROM ctl.wall").fetchall()
            connection.rollback()
        except psycopg.Error as exc:
            self._drop()
            raise StoreDown(f"record-db: {type(exc).__name__}") from None
        return frozenset(row[0] for row in rows)

    def store(self, ticks: list[Tick], rejects: list[Reject], *, window_id: str) -> tuple[int, int, list[Reject]]:
        """Step 3: insert the accepted ticks and the refused messages, NOT committed. Returns
        (stored, duplicate, refused by the database). A tick the database refuses (its own
        check of the tags) goes to the quarantine with the matching reason."""
        try:
            connection = self._conn()
            connection.rollback()  # a fresh transaction, whatever came before
            connection.execute("SELECT 1")  # opens it (not autocommit): savepoints below stay inside
            stored, duplicate, refused = self._insert_ticks(connection, ticks)
            self._quarantine(connection, list(rejects) + refused, window_id=window_id)
            return stored, duplicate, refused
        except psycopg.Error as exc:
            self._drop()
            log_event("record_db_refused", "warning", error=type(exc).__name__, sqlstate=getattr(exc, "sqlstate", None))
            raise StoreDown(f"record-db: {type(exc).__name__}") from None

    def _insert_ticks(self, connection, ticks: list[Tick]) -> tuple[int, int, list[Reject]]:
        if not ticks:
            return 0, 0, []
        try:
            with _savepoint(connection):  # inside the window's open transaction
                inserted = self._insert(connection, ticks)
            return inserted, len(ticks) - inserted, []
        except psycopg.Error as exc:
            if not row_level(exc):
                raise
        # One tick of the window was refused: each again in its own savepoint.
        stored, refused = 0, []
        for tick in ticks:
            try:
                with _savepoint(connection):
                    stored += self._insert(connection, [tick])
            except psycopg.Error as exc:
                if not row_level(exc):
                    raise
                reason, detail = map_refusal(exc)
                refused.append(Reject(reason=reason, rule=detail, partition=tick.partition, offset=tick.offset,
                                      payload=tick.payload))
        return stored, len(ticks) - stored - len(refused), refused

    @staticmethod
    def _insert(connection, ticks: list[Tick]) -> int:
        row = sql.SQL("(" + ", ".join(["%s"] * len(TICK_COLUMNS)) + ")")
        statement = sql.SQL("INSERT INTO ts.tick ({}) VALUES {} ON CONFLICT (series_id, ts, seq) DO NOTHING"
                            " RETURNING series_id").format(
            sql.SQL(", ").join(sql.Identifier(name) for name in TICK_COLUMNS),
            sql.SQL(", ").join([row] * len(ticks)))
        params: list = []
        for tick in ticks:
            params += [tick.series_id, tick.subject_class, tick.subject_id, tick.kind, tick.ts, tick.seq, tick.value,
                       tick.unit, list(tick.walls), tick.residency, tick.known_at, tick.source, tick.batch_id]
        return len(connection.execute(statement, params).fetchall())

    @staticmethod
    def _quarantine(connection, rejects: list[Reject], *, window_id: str) -> None:
        for start in range(0, len(rejects), 500):
            part = rejects[start:start + 500]
            row = sql.SQL("(%s, %s, %s, NULL, %s, %s, %s)")
            statement = sql.SQL("INSERT INTO quarantine.rejected_record (batch_id, product_id, target_table,"
                                " source_row, reason_code, reason_detail, payload) VALUES {}").format(
                sql.SQL(", ").join([row] * len(part)))
            params: list = []
            for reject in part:
                params += [window_id, "market.ticks", "ts.tick", reject.reason, reject.detail, Jsonb(reject.payload)]
            connection.execute(statement, params)

    def commit(self) -> None:
        """Step 5."""
        try:
            self._conn().commit()
        except psycopg.Error as exc:
            self._drop()
            raise StoreDown(f"record-db commit: {type(exc).__name__}") from None

    def rollback(self) -> None:
        if self._connection is None:
            return
        try:
            self._connection.rollback()
        except psycopg.Error:
            self._drop()

    def close(self) -> None:
        self._drop()


class LiveStore:
    """live-db as live_writer."""

    def __init__(self, *, host: str, port: int, dbname: str, password: str):
        self._args = {"host": host, "port": port, "dbname": dbname, "user": "live_writer", "password": password}
        self._connection: psycopg.Connection | None = None

    def _conn(self) -> psycopg.Connection:
        if self._connection is None or self._connection.closed:
            self._connection = _connect(autocommit=True, **self._args)
        return self._connection

    def ping(self) -> bool:
        try:
            with psycopg.connect(connect_timeout=2, autocommit=True, application_name="tick-ingest", **self._args) as c:
                c.execute("SELECT 1")
            return True
        except psycopg.Error:
            return False

    def upsert(self, ticks: list[Tick]) -> None:
        """Step 6: the newest accepted tick of each series, replacing a row only with a later
        (ts, seq). One transaction."""
        if not ticks:
            return
        try:
            connection = self._conn()
            with connection.transaction():
                with connection.cursor() as cursor:
                    cursor.executemany(UPSERT, [
                        (t.series_id, t.subject_class, t.subject_id, t.kind, t.value, t.unit, t.ts, t.seq,
                         t.known_at, list(t.walls), t.residency, t.source) for t in ticks])
        except psycopg.Error as exc:
            if self._connection is not None:
                try:
                    self._connection.close()
                except Exception:  # noqa: BLE001
                    pass
            self._connection = None
            log_event("live_db_refused", "warning", error=type(exc).__name__, sqlstate=getattr(exc, "sqlstate", None))
            raise StoreDown(f"live-db: {type(exc).__name__}") from None

    def close(self) -> None:
        if self._connection is not None:
            try:
                self._connection.close()
            except Exception:  # noqa: BLE001
                pass
        self._connection = None


def utc(moment: datetime.datetime) -> str:
    return moment.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
