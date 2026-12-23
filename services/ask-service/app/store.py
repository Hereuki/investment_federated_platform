"""The database of ask-service: tables ask.conversation and ask.turn (data-model.md, 5.4), as
ask_app. Ids, codes, states and times only: never the text of a question or an answer.

    store = PgStore(connector(...))
    turn = await store.create_turn(conversation, turn)   # new conversation + turn, or a follow-up
    row = await store.turn(turn_id)                      # with the conversation's pinned values
    await store.update_turn(turn_id, status="answered", answer_ref=..., finished_at=...)

A database that cannot be reached, or does not answer in time, is 503 platform_db_unavailable
(api/ask-service.md, section 10). The unit tests use a stand-in with the same methods
(tests/memstore.py); the database tests (l2/) use this class against the real database.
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

UNAVAILABLE_CODE = "platform_db_unavailable"
UNAVAILABLE_MESSAGE = "The turn index cannot be used at the moment. Try again later."
MAX_CONNECTIONS = 6
CONNECT_TIMEOUT_SECONDS = 3
RETRY_AFTER_SECONDS = 1.0
SESSION_OPTIONS = "-c timezone=UTC -c lock_timeout=10000 -c statement_timeout=20000 " \
                  "-c idle_in_transaction_session_timeout=60000"

IN_PROGRESS = ("received", "running", "filing")
ENDED = ("answered", "refused", "failed", "cancelled", "interrupted", "not_recorded")
CONVERSATION_COLUMNS = ("conversation_id", "owner_sub", "wall_scope", "agent", "time_mode", "as_of", "known_at",
                        "created_at", "last_turn_at")
TURN_COLUMNS = ("turn_id", "conversation_id", "seq", "owner_sub", "agent", "routed", "route_reason_code",
                "model_route", "status", "session_id", "run_id", "question_ref", "answer_ref", "refusal_code",
                "evidence_state", "created_at", "finished_at")
UPDATABLE = ("agent", "model_route", "status", "session_id", "run_id", "answer_ref", "refusal_code", "evidence_state",
             "finished_at")
_TURN_SELECT = (
    "SELECT t.turn_id, t.conversation_id, t.seq, t.owner_sub, t.agent, t.routed, t.route_reason_code, "
    "t.model_route, t.status, t.session_id, t.run_id, t.question_ref, t.answer_ref, t.refusal_code, "
    "t.evidence_state, t.created_at, t.finished_at, c.wall_scope, c.time_mode, c.as_of, c.known_at, "
    "c.agent AS conversation_agent FROM ask.turn t JOIN ask.conversation c USING (conversation_id)"
)

Connect = Callable[[], Awaitable[psycopg.AsyncConnection]]


def unavailable() -> IfpError:
    return IfpError(503, UNAVAILABLE_CODE, UNAVAILABLE_MESSAGE)


class SeqTaken(Exception):
    """Another turn of the same conversation took this number at the same moment."""


def connector(*, host: str, port: int, dbname: str, user: str, password: str) -> Connect:
    async def connect() -> psycopg.AsyncConnection:
        return await psycopg.AsyncConnection.connect(
            host=host, port=port, dbname=dbname, user=user, password=password, autocommit=True,
            row_factory=dict_row, connect_timeout=CONNECT_TIMEOUT_SECONDS, application_name="ask-service",
            options=SESSION_OPTIONS,
        )

    return connect


def _plain(row: dict | None) -> dict | None:
    """Dates and times as Python objects in UTC; everything else as it is."""
    if row is None:
        return None
    out = dict(row)
    for key in ("created_at", "finished_at", "known_at", "last_turn_at"):
        value = out.get(key)
        if isinstance(value, datetime.datetime):
            out[key] = value.astimezone(datetime.timezone.utc)
    return out


class PgStore:
    """At most MAX_CONNECTIONS connections; idle ones are kept and used again."""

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

    # ---------------------------------------------------------------- reads

    async def turn(self, turn_id: str) -> dict | None:
        """The turn with its conversation's pinned values (wall_scope, time pair), or None."""
        async with self.transaction() as conn:
            cursor = await conn.execute(_TURN_SELECT + " WHERE t.turn_id = %s", (turn_id,))
            return _plain(await cursor.fetchone())

    async def conversation(self, conversation_id: str) -> dict | None:
        async with self.transaction() as conn:
            cursor = await conn.execute(
                f"SELECT {', '.join(CONVERSATION_COLUMNS)} FROM ask.conversation WHERE conversation_id = %s",
                (conversation_id,))
            return _plain(await cursor.fetchone())

    async def last_turn(self, conversation_id: str) -> dict | None:
        async with self.transaction() as conn:
            cursor = await conn.execute(_TURN_SELECT + " WHERE t.conversation_id = %s ORDER BY t.seq DESC LIMIT 1",
                                        (conversation_id,))
            return _plain(await cursor.fetchone())

    async def running_count(self, owner_sub: str) -> int:
        async with self.transaction() as conn:
            cursor = await conn.execute(
                "SELECT count(*) AS n FROM ask.turn WHERE owner_sub = %s AND status IN ('received', 'running', 'filing')",
                (owner_sub,))
            return int((await cursor.fetchone())["n"])

    async def answered_before(self, conversation_id: str, seq: int, limit: int) -> list[dict]:
        """The newest `limit` answered turns of the conversation before `seq`, oldest first."""
        if limit < 1:
            return []
        async with self.transaction() as conn:
            cursor = await conn.execute(
                _TURN_SELECT + " WHERE t.conversation_id = %s AND t.seq < %s AND t.status = 'answered' "
                "AND t.answer_ref IS NOT NULL ORDER BY t.seq DESC LIMIT %s", (conversation_id, seq, limit))
            rows = [_plain(row) for row in await cursor.fetchall()]
        return list(reversed(rows))

    # ---------------------------------------------------------------- writes

    async def create_turn(self, conversation: dict | None, turn: dict) -> int:
        """Write a turn, with its new conversation when `conversation` is given, in one
        transaction; the turn's number is the next one in the conversation. Returns it.
        Raises SeqTaken when another turn took the number at the same moment."""
        try:
            async with self.transaction() as conn:
                if conversation is not None:
                    await conn.execute(
                        f"INSERT INTO ask.conversation ({', '.join(CONVERSATION_COLUMNS)}) "
                        f"VALUES ({', '.join(['%s'] * len(CONVERSATION_COLUMNS))})",
                        tuple(conversation[name] for name in CONVERSATION_COLUMNS))
                else:
                    await conn.execute("UPDATE ask.conversation SET last_turn_at = %s WHERE conversation_id = %s",
                                       (turn["created_at"], turn["conversation_id"]))
                cursor = await conn.execute(
                    "SELECT coalesce(max(seq), 0) + 1 AS seq FROM ask.turn WHERE conversation_id = %s",
                    (turn["conversation_id"],))
                seq = int((await cursor.fetchone())["seq"])
                if turn.get("seq") is not None and turn["seq"] != seq:
                    raise SeqTaken()
                row = dict(turn, seq=seq)
                await conn.execute(
                    f"INSERT INTO ask.turn ({', '.join(TURN_COLUMNS)}) VALUES ({', '.join(['%s'] * len(TURN_COLUMNS))})",
                    tuple(row.get(name) for name in TURN_COLUMNS))
                return seq
        except psycopg.errors.UniqueViolation:
            raise SeqTaken() from None

    async def interrupt_left_over(self, now: datetime.datetime) -> int:
        """At start: every turn still received, running or filing from before a restart
        becomes interrupted with refusal_code run_interrupted (api/ask-service.md, section 6).
        Returns how many. Runs once, before the server listens."""
        async with self.transaction() as conn:
            cursor = await conn.execute(
                "UPDATE ask.turn SET status = 'interrupted', refusal_code = 'run_interrupted', finished_at = %s "
                "WHERE status IN ('received', 'running', 'filing')", (now,))
            return cursor.rowcount

    async def update_turn(self, turn_id: str, **values) -> None:
        unknown = set(values) - set(UPDATABLE)
        if unknown:
            raise ValueError("a turn's ids and owner never change: " + ", ".join(sorted(unknown)))
        if not values:
            return
        names = sorted(values)
        async with self.transaction() as conn:
            await conn.execute(
                f"UPDATE ask.turn SET {', '.join(f'{name} = %s' for name in names)} WHERE turn_id = %s",
                tuple(values[name] for name in names) + (turn_id,))
