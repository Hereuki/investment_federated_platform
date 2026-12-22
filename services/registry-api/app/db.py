"""The database of registry-api: a few kept connections as registry_app, and transactions.

    async with db.transaction() as conn:            # one state change = one transaction
        ...
    async with db.transaction(read_only=True) as conn:   # a read: one snapshot, no write possible

A state change commits when the block ends without an exception, and is rolled back on any
exception - also on the IfpError of an audit event that could not be written. That is how
"write the audit event before the commit, or change nothing" is kept (api/registry-api.md,
section 4): the event is written inside the block, as its last step.

A read runs REPEATABLE READ READ ONLY: every statement of the block sees the same moment, so a
reader sees the old live build or the new one, with the restriction list of that moment.

A database that cannot be reached, or does not answer in time, is 503 registry_api_unavailable.
A connection attempt is given CONNECT_TIMEOUT_SECONDS as a whole (name look-up included). After
a failed attempt, the calls of the next RETRY_AFTER_SECONDS are refused at once, without a new
attempt: while the database is away a caller gets its 503 quickly, and the few connection
places are not all taken by attempts that wait.

Reads keep working while changes wait. A change holds its connection while it waits for
audit-service (up to about 10 seconds). At most MAX_CHANGES of the MAX_CONNECTIONS places are
given to changes at the same moment; the others are always there for reads, so that resolve,
the listings and /readyz answer while audit-service is slow (api/registry-api.md, section 7).

A lock that was not given in time, a deadlock and a statement that ran into its time limit
are also 503 registry_api_unavailable (the caller may try again), but they say nothing about
the server: the transaction is rolled back, the connection is kept, and so are the idle ones.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import AsyncIterator, Awaitable, Callable

import psycopg
from psycopg.rows import dict_row

from ifp_common.errors import IfpError
from ifp_common.logging import log_event

UNAVAILABLE_CODE = "registry_api_unavailable"
UNAVAILABLE_MESSAGE = "The registry cannot be used at the moment. Try again later."
MAX_CONNECTIONS = 8
MAX_CHANGES = 5  # of those, how many a state change may hold at the same moment
# SQLSTATEs of "busy, not broken": lock_not_available, deadlock_detected, query_canceled.
BUSY_SQLSTATES = ("55P03", "40P01", "57014")
CONNECT_TIMEOUT_SECONDS = 3
RETRY_AFTER_SECONDS = 1.0
READ_ONLY_BEGIN = "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY"
# Limits of one connection. A change waits for the audit service inside its transaction
# (at most two tries of 5 seconds), so "idle in transaction" must allow more than that.
SESSION_OPTIONS = (
    "-c timezone=UTC -c lock_timeout=10000 -c statement_timeout=20000 "
    "-c idle_in_transaction_session_timeout=60000"
)

_monotonic = time.monotonic  # a name of its own, so that a test can set the time of this module only

Connect = Callable[[], Awaitable[psycopg.AsyncConnection]]


def unavailable() -> IfpError:
    return IfpError(503, UNAVAILABLE_CODE, UNAVAILABLE_MESSAGE)


def connector(*, host: str, port: int, dbname: str, user: str, password: str) -> Connect:
    """How a new connection is made (autocommit: transactions are opened by transaction())."""

    async def connect() -> psycopg.AsyncConnection:
        return await psycopg.AsyncConnection.connect(
            host=host, port=port, dbname=dbname, user=user, password=password,
            autocommit=True, row_factory=dict_row, connect_timeout=CONNECT_TIMEOUT_SECONDS,
            application_name="registry-api", options=SESSION_OPTIONS,
        )

    return connect


class Database:
    """At most MAX_CONNECTIONS connections; idle ones are kept and used again. At most
    MAX_CHANGES of them serve state changes at the same moment."""

    def __init__(self, connect: Connect, max_connections: int = MAX_CONNECTIONS, max_changes: int | None = None):
        if max_changes is None:
            # One place at least is kept for reads (with one connection there is nothing to keep:
            # the command line, which only reads).
            max_changes = min(MAX_CHANGES, max(1, max_connections - 1))
        if max_connections < 1 or not 1 <= max_changes <= max_connections:
            raise ValueError("a database needs at least one connection, and changes get at most all of them")
        self._connect = connect
        self._idle: list[psycopg.AsyncConnection] = []
        self._free = asyncio.Semaphore(max_connections)
        self._free_for_changes = asyncio.Semaphore(max_changes)
        self._closed = False
        self._no_attempt_before = 0.0  # _monotonic() of the next allowed connection attempt

    async def _begin(self, statement: str) -> psycopg.AsyncConnection:
        """A connection with a transaction begun. A kept connection that the server closed
        meanwhile (a database restart) is noticed here, at its first statement: it is thrown
        away with the other kept ones and one new connection is made, so that the first call
        after a restart of the database is served like any other."""
        while self._idle:
            conn = self._idle.pop()
            if conn.closed:
                continue
            try:
                await conn.execute(statement)
                return conn
            except (psycopg.OperationalError, psycopg.InterfaceError):
                with contextlib.suppress(Exception):
                    await conn.close()
                await self._drop_idle()
            except BaseException:
                with contextlib.suppress(Exception):
                    await asyncio.shield(conn.close())
                raise
        conn = await self._new()
        try:
            await conn.execute(statement)
        except BaseException:
            with contextlib.suppress(Exception):
                await asyncio.shield(conn.close())
            raise
        return conn

    async def _new(self) -> psycopg.AsyncConnection:
        if _monotonic() < self._no_attempt_before:
            raise psycopg.OperationalError("the last connection attempt failed a moment ago")
        try:
            return await asyncio.wait_for(self._connect(), CONNECT_TIMEOUT_SECONDS)
        except (psycopg.Error, OSError, asyncio.TimeoutError):
            self._no_attempt_before = _monotonic() + RETRY_AFTER_SECONDS
            raise psycopg.OperationalError("the database could not be reached") from None

    async def _drop_idle(self) -> None:
        idle, self._idle = self._idle, []
        for conn in idle:
            with contextlib.suppress(Exception):
                await conn.close()

    @contextlib.asynccontextmanager
    async def transaction(self, *, read_only: bool = False) -> AsyncIterator[psycopg.AsyncConnection]:
        if self._closed:
            raise unavailable()
        async with contextlib.AsyncExitStack() as places:
            if not read_only:
                await places.enter_async_context(self._free_for_changes)
            await places.enter_async_context(self._free)
            conn = None
            clean = False
            try:
                try:
                    conn = await self._begin(READ_ONLY_BEGIN if read_only else "BEGIN")
                    yield conn
                    await conn.execute("COMMIT")
                    clean = True
                except (psycopg.OperationalError, psycopg.InterfaceError) as exc:
                    sqlstate = getattr(exc, "sqlstate", None)
                    if sqlstate in BUSY_SQLSTATES and conn is not None and not conn.closed:
                        # A lock or statement time limit, or a deadlock: the server is there and
                        # this connection is good. Nothing of the block stays; the caller may
                        # try again.
                        log_event("database_busy", "warning", exception=type(exc).__name__, sqlstate=sqlstate)
                        with contextlib.suppress(Exception):
                            await conn.execute("ROLLBACK")
                            clean = True
                    else:
                        # Cannot connect, or the connection was lost.
                        log_event("database_unavailable", "error", exception=type(exc).__name__, sqlstate=sqlstate)
                        await self._drop_idle()  # the others are most likely gone as well
                    raise unavailable() from None
                except Exception:
                    # A refusal or a defect inside the block: nothing of the block stays.
                    if conn is not None and not conn.closed:
                        with contextlib.suppress(Exception):
                            await conn.execute("ROLLBACK")
                            clean = True
                    raise
            finally:
                if conn is not None:
                    idle = (not conn.closed
                            and conn.info.transaction_status == psycopg.pq.TransactionStatus.IDLE)
                    if clean and idle and not self._closed:
                        self._idle.append(conn)
                    else:
                        # Also after a cancelled request: closing ends its transaction.
                        with contextlib.suppress(Exception):
                            await asyncio.shield(conn.close())

    async def ping(self) -> bool:
        """True if a query succeeds (the ready check platform_db)."""
        try:
            async with self.transaction(read_only=True) as conn:
                await conn.execute("SELECT 1")
            return True
        except IfpError:
            return False

    async def close(self) -> None:
        self._closed = True
        await self._drop_idle()
