"""The algorithm lock: one algorithm at a time per cell (api/query-api.md 4.4; branch 45).

Every query API instance of a cell (query-api, systems-query, xregion-query) takes the same
PostgreSQL advisory lock in the cell's serving database before it sends an algorithm to a slot:

    BEGIN;                                       a dedicated connection, as the build's reader
    SELECT pg_try_advisory_xact_lock(hashtextextended('ifp.algorithm.<cell>', 0));
                                                 tried every 100 ms for caps.algorithm_lock_wait_seconds
    ... POST /v1/run ...                         (3 s), then 429 algorithm_busy
    ROLLBACK;                                    only after the supervisor confirmed the end

The lock is transaction-scoped: if this process dies, PostgreSQL ends the transaction with the
connection and the lock goes with it. It is released only after the supervisor's answer
confirmed that the Neo4j transaction ended (a 200 with ended_confirmed true, or any error answer
of the run). Without an answer (a broken connection, a slot that cannot be reached) the lock is
held until the slot's own limits have certainly passed: the start of the call + timeout_seconds +
5 (the slot's margin) + 10 (RUN_CONFIRM_SECONDS) + 5 seconds, by which time the supervisor has
stopped Neo4j itself (run_unconfirmed); it is then released in the background, so the caller's
answer is not delayed.

The advisory lock needs no privilege, so the build's own reader r_<hex> takes it: every build of
the cell lives in the one serving database, so every reader contends for the same key. No new
credential is needed.
"""

from __future__ import annotations

import asyncio
import time

from ifp_common.errors import IfpError
from ifp_common.logging import log_event

from app import clients

LOCK_SQL = "SELECT pg_try_advisory_xact_lock(hashtextextended(%s, 0))"
POLL_SECONDS = 0.1
BUSY_MESSAGE = "Another graph algorithm is running in this cell. Try again in a moment."


def algorithm_busy() -> IfpError:
    return IfpError(429, "algorithm_busy", BUSY_MESSAGE)


async def _psycopg_connect(creds: dict):
    import psycopg

    db = creds["db"]
    return await psycopg.AsyncConnection.connect(
        host=db["host"], port=int(db.get("port") or 5432), dbname=db["name"], user=db["user"],
        password=db["password"], connect_timeout=5, autocommit=False, application_name="query-api-algorithm-lock",
        options="-c default_transaction_read_only=on -c statement_timeout=5000",
    )


class Held:
    """One held lock. release() ends its transaction (and so the lock) at the right moment."""

    def __init__(self, owner: "AlgorithmLock", connection, build_id: str):
        self.owner = owner
        self.connection = connection
        self.build_id = build_id
        self.released = False

    async def _end(self) -> None:
        if self.released:
            return
        self.released = True
        try:
            await self.connection.rollback()
        except Exception:  # noqa: BLE001 - closing the connection ends the transaction too
            pass
        try:
            await self.connection.close()
        except Exception:  # noqa: BLE001
            pass

    async def release(self, *, confirmed: bool, hold_until: float) -> None:
        """Release now when the supervisor confirmed the transaction ended; otherwise keep the
        lock until `hold_until` (time.monotonic) in a background task."""
        if confirmed or self.owner.clock() >= hold_until:
            await self._end()
            return
        log_event("algorithm_lock_held_until_slot_limit", "warning", ids={"build_id": self.build_id},
                  seconds=round(hold_until - self.owner.clock(), 1))

        async def later():
            await self.owner.sleep(max(0.0, hold_until - self.owner.clock()))
            await self._end()

        task = asyncio.create_task(later())
        self.owner.pending.add(task)
        task.add_done_callback(self.owner.pending.discard)


class AlgorithmLock:
    def __init__(self, *, cell: str, wait_seconds: float = 3.0, connect=None, sleep=asyncio.sleep,
                 clock=time.monotonic):
        self.wait_seconds = wait_seconds
        self.key = f"ifp.algorithm.{cell}"
        self.connect = connect or _psycopg_connect
        self.sleep = sleep
        self.clock = clock
        self.pending: set = set()

    async def acquire(self, creds: dict) -> Held:
        """The lock, tried for wait_seconds; 429 algorithm_busy when another holds it; 503
        build_unavailable when the serving database cannot be reached."""
        deadline = self.clock() + self.wait_seconds
        try:
            connection = await self.connect(creds)
        except Exception as exc:  # noqa: BLE001 - psycopg.Error, OSError
            log_event("algorithm_lock_unavailable", "warning", ids={"build_id": creds["build_id"]},
                      error=type(exc).__name__)
            raise clients.build_unavailable() from None
        held = Held(self, connection, creds["build_id"])
        try:
            while True:
                cursor = await connection.execute(LOCK_SQL, (self.key,))
                row = await cursor.fetchone()
                if row is not None and row[0] is True:
                    return held
                if self.clock() + POLL_SECONDS > deadline:
                    break
                await self.sleep(POLL_SECONDS)
        except IfpError:
            await held._end()
            raise
        except Exception as exc:  # noqa: BLE001
            await held._end()
            log_event("algorithm_lock_unavailable", "warning", ids={"build_id": creds["build_id"]},
                      error=type(exc).__name__)
            raise clients.build_unavailable() from None
        await held._end()
        log_event("algorithm_busy", "warning", ids={"build_id": creds["build_id"]})
        raise algorithm_busy()

    async def aclose(self) -> None:
        """At stop: every lock still held in the background ends now (the transactions end with
        their connections anyway)."""
        for task in list(self.pending):
            task.cancel()
        await asyncio.gather(*self.pending, return_exceptions=True)
