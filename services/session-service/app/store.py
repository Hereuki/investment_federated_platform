"""The database of session-service: table ses.session (data-model.md, 5.3), as session_app.
The approval records (ses.approval) are in app/approval_store.py.

    store = PgStore(connector(...))
    audit_ref = await store.open_session(row, write_event)   # row + session.opened, one transaction
    row = await store.state(sid)
    row, first = await store.close(sid, reason, now, kind)
    closed = await store.close_expired(now)

open_session() inserts the row and then awaits write_event() INSIDE the same transaction: the
row is committed only when audit-service has stored session.opened. If the event cannot be
written, write_event raises (503 audit_unavailable) and the row is rolled back
(api/session-service.md, 5.3, step 6). A close is the other way round: it is committed first
and audited afterwards, because closing only ever takes access away and must never wait for
the audit service (5.9). The expiry sweep is the exception: an expired session gives no access
any more, so close_expired() closes a session only once its session.closed is stored.

A database that cannot be reached, or does not answer in time, is 503 platform_db_unavailable
(section 10). The unit tests use a stand-in with the same methods (tests/memstore.py).
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime
import time
from collections.abc import AsyncIterator, Awaitable, Callable

import psycopg
from psycopg.rows import dict_row

from ifp_common.errors import IfpError
from ifp_common.logging import log_event

from app.approval_store import PgApprovals

UNAVAILABLE_CODE = "platform_db_unavailable"
UNAVAILABLE_MESSAGE = "The session database cannot be used at the moment. Try again later."
MAX_CONNECTIONS = 6
CONNECT_TIMEOUT_SECONDS = 3
RETRY_AFTER_SECONDS = 1.0
SWEEP_BATCH = 100
# A transaction waits for audit-service (at most two tries of 5 seconds) before it commits.
SESSION_OPTIONS = (
    "-c timezone=UTC -c lock_timeout=10000 -c statement_timeout=20000 "
    "-c idle_in_transaction_session_timeout=60000"
)

COLUMNS = ("sid", "kind", "sub", "agent", "projection", "contract", "holder", "wall_scope", "all_walls", "purpose",
           "run_id", "conversation_id", "turn_id", "approval_id", "policy_decision_id", "issued_at", "expires_at")
STATE_COLUMNS = "sid, kind, expires_at, closed_at, close_reason, approval_id"

Connect = Callable[[], Awaitable[psycopg.AsyncConnection]]


def unavailable() -> IfpError:
    return IfpError(503, UNAVAILABLE_CODE, UNAVAILABLE_MESSAGE)


class BudgetExhausted(Exception):
    """A person has used up the sessions of one kind for the day (5.7)."""


def connector(*, host: str, port: int, dbname: str, user: str, password: str) -> Connect:
    async def connect() -> psycopg.AsyncConnection:
        return await psycopg.AsyncConnection.connect(
            host=host, port=port, dbname=dbname, user=user, password=password, autocommit=True,
            row_factory=dict_row, connect_timeout=CONNECT_TIMEOUT_SECONDS, application_name="session-service",
            options=SESSION_OPTIONS,
        )

    return connect


class PgStore(PgApprovals):
    """At most MAX_CONNECTIONS connections; idle ones are kept and used again. The approval
    records (ses.approval) are handled by the methods of app.approval_store.PgApprovals."""

    def __init__(self, connect: Connect, max_connections: int = MAX_CONNECTIONS):
        self._connect = connect
        self._idle: list[psycopg.AsyncConnection] = []
        self._free = asyncio.Semaphore(max_connections)
        self._closed = False
        self._no_attempt_before = 0.0

    # ---------------------------------------------------------------- connections

    async def _new(self) -> psycopg.AsyncConnection:
        if time.monotonic() < self._no_attempt_before:
            raise psycopg.OperationalError("the last connection attempt failed a moment ago")
        try:
            return await asyncio.wait_for(self._connect(), CONNECT_TIMEOUT_SECONDS)
        except (psycopg.Error, OSError, asyncio.TimeoutError):
            self._no_attempt_before = time.monotonic() + RETRY_AFTER_SECONDS
            raise psycopg.OperationalError("the database could not be reached") from None

    async def _begin(self) -> psycopg.AsyncConnection:
        while self._idle:
            conn = self._idle.pop()
            if conn.closed:
                continue
            try:
                await conn.execute("BEGIN")
                return conn
            except (psycopg.OperationalError, psycopg.InterfaceError):
                with contextlib.suppress(Exception):
                    await conn.close()
                await self._drop_idle()
        conn = await self._new()
        try:
            await conn.execute("BEGIN")
        except BaseException:
            with contextlib.suppress(Exception):
                await asyncio.shield(conn.close())
            raise
        return conn

    async def _drop_idle(self) -> None:
        idle, self._idle = self._idle, []
        for conn in idle:
            with contextlib.suppress(Exception):
                await conn.close()

    @contextlib.asynccontextmanager
    async def transaction(self) -> AsyncIterator[psycopg.AsyncConnection]:
        """One transaction: committed when the block ends, rolled back on any exception."""
        if self._closed:
            raise unavailable()
        async with self._free:
            conn = None
            clean = False
            try:
                try:
                    conn = await self._begin()
                    yield conn
                    await conn.execute("COMMIT")
                    clean = True
                except (psycopg.OperationalError, psycopg.InterfaceError) as exc:
                    log_event("database_unavailable", "error", exception=type(exc).__name__,
                              sqlstate=getattr(exc, "sqlstate", None))
                    if conn is not None and not conn.closed:
                        with contextlib.suppress(Exception):
                            await conn.execute("ROLLBACK")
                    await self._drop_idle()
                    raise unavailable() from None
                except BaseException:
                    if conn is not None and not conn.closed:
                        with contextlib.suppress(Exception):
                            await conn.execute("ROLLBACK")
                            clean = True
                    raise
            finally:
                if conn is not None:
                    idle = not conn.closed and conn.info.transaction_status == psycopg.pq.TransactionStatus.IDLE
                    if clean and idle and not self._closed:
                        self._idle.append(conn)
                    else:
                        with contextlib.suppress(Exception):
                            await asyncio.shield(conn.close())

    async def ping(self) -> bool:
        try:
            async with self.transaction() as conn:
                await conn.execute("SELECT 1")
            return True
        except IfpError:
            return False

    async def aclose(self) -> None:
        self._closed = True
        await self._drop_idle()

    # ---------------------------------------------------------------- sessions

    async def open_session(self, row: dict, write_event: Callable[[], Awaitable[str]], *,
                           budget: tuple[int, datetime.datetime] | None = None) -> str:
        """Insert one session row and write its session.opened event in one transaction.
        Returns the event id. `budget` = (limit, start of the UTC day): at most `limit` rows of
        this kind for this person since then, counted under a lock per person (5.7)."""
        async with self.transaction() as conn:
            if budget is not None:
                limit, since = budget
                await conn.execute("SELECT pg_advisory_xact_lock(7203, hashtext(%s))", (row["kind"] + ":" + row["sub"],))
                cursor = await conn.execute(
                    "SELECT count(*) AS n FROM ses.session WHERE sub = %s AND kind = %s AND issued_at >= %s",
                    (row["sub"], row["kind"], since))
                if (await cursor.fetchone())["n"] >= limit:
                    raise BudgetExhausted()
            await conn.execute(
                f"INSERT INTO ses.session ({', '.join(COLUMNS)}) VALUES ({', '.join(['%s'] * len(COLUMNS))})",
                tuple(row[name] for name in COLUMNS))
            return await write_event()

    async def state(self, sid: str) -> dict | None:
        async with self.transaction() as conn:
            cursor = await conn.execute(f"SELECT {STATE_COLUMNS} FROM ses.session WHERE sid = %s", (sid,))
            return await cursor.fetchone()

    async def close(self, sid: str, reason: str, now: datetime.datetime, kind: str) -> tuple[dict, bool] | None:
        """Record the close of a session of `kind`. None if there is no such session of that
        kind. (row, True) for the first close, (row, False) when it was closed already: then
        nothing changes and the first close is returned."""
        async with self.transaction() as conn:
            cursor = await conn.execute(
                f"SELECT {STATE_COLUMNS} FROM ses.session WHERE sid = %s FOR UPDATE", (sid,))
            row = await cursor.fetchone()
            if row is None or row["kind"] != kind:
                return None
            if row["closed_at"] is not None:
                return row, False
            cursor = await conn.execute(
                f"UPDATE ses.session SET closed_at = %s, close_reason = %s WHERE sid = %s RETURNING {STATE_COLUMNS}",
                (now, reason, sid))
            return await cursor.fetchone(), True

    async def close_expired(self, now: datetime.datetime, limit: int = SWEEP_BATCH,
                            audit: Callable[[dict], Awaitable[bool]] | None = None) -> list[dict]:
        """Close open sessions past expires_at with reason expired. Each is returned by exactly
        one caller, also when two instances sweep at the same time (the rows stay locked until
        the transaction ends). With `audit`, each row is closed only after audit(row) said True
        (its session.closed is stored); a row whose audit(row) says False stays open for the
        next round and the others go on. An expired session gives no access any more, so waiting for
        the audit service takes nothing away (branch 37: on a second start session-service
        sweeps before audit-service is up, and closes committed first lost their event)."""
        async with self.transaction() as conn:
            cursor = await conn.execute(
                f"SELECT {STATE_COLUMNS} FROM ses.session WHERE closed_at IS NULL AND expires_at <= %s"
                " ORDER BY expires_at LIMIT %s FOR UPDATE SKIP LOCKED", (now, limit))
            due = await cursor.fetchall()
            closed = []
            for row in due:
                if audit is not None and not await audit(dict(row)):
                    continue
                cursor = await conn.execute(
                    "UPDATE ses.session SET closed_at = %s, close_reason = 'expired' WHERE sid = %s"
                    f" RETURNING {STATE_COLUMNS}", (now, row["sid"]))
                closed.append(await cursor.fetchone())
            return closed
