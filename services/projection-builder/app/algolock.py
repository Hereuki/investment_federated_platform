"""The cell's algorithm lock for the builder's algorithm questions (api/projection-builder.md 7;
owner's decision of 2026-12-26, branch 54).

The question tests of a publish run algorithm templates on the build's slot. They take the very
lock the query API instances take (api/query-api.md 4.4), so one algorithm at a time per cell
(caps.algorithms_per_cell = 1) always holds, also while a build is being published:

    BEGIN;                                       a dedicated connection to serving-db, as the build's
    SELECT pg_try_advisory_xact_lock(            reader r_<hex> (the builder made its password in
        hashtextextended('ifp.algorithm.<cell>', 0));   step 1; an advisory lock needs no grant)
                                                 tried every 0.5 s for the wait below
    ... POST /v1/run ...
    ROLLBACK;                                    only after the supervisor confirmed the end

The builder waits longer than a person would (no one waits for it): up to the longest a person's
algorithm can hold the lock, caps.graph_budget_seconds + 5 (the slot's margin) + 10
(RUN_CONFIRM_SECONDS) + 5 seconds. Still busy: Unavailable("algorithm_lock"), so the test phase
is tried again (BUILDER_MAX_ATTEMPTS, with the usual back-off) and finally fails with
dependency_unavailable. A build is never published without the question.

Released as in the query API: at once after a 200 with ended_confirmed true or any error answer
of the run; without an answer (or a 200 that does not confirm the end), only after the slot's own
limits have certainly passed (the start of the call + timeout_seconds + 20 s), by which time the
supervisor has stopped Neo4j itself. Transaction-scoped: if the builder dies, PostgreSQL ends the
transaction with the connection and the lock goes with it.
"""

from __future__ import annotations

import asyncio
import time

from ifp_common.logging import log_event

from app import store
from app.clients import Unavailable

LOCK_SQL = "SELECT pg_try_advisory_xact_lock(hashtextextended(%s, 0))"
POLL_SECONDS = 0.5
# The slot's margin (5) + RUN_CONFIRM_SECONDS (10) + 5: after timeout_seconds + this, the
# supervisor has certainly ended or stopped the Neo4j transaction (api/query-api.md 4.4, step 4).
SLOT_LIMIT_MARGIN_SECONDS = 5 + 10 + 5


def _connect(settings, reader: str, password: str):
    return store.connect_serving(settings, reader, password, autocommit=False,
                                 options="-c default_transaction_read_only=on -c statement_timeout=5000")


def _try(connection, key: str) -> bool:
    row = connection.execute(LOCK_SQL, (key,)).fetchone()
    return row is not None and row[0] is True


def _end(connection) -> None:
    try:
        connection.rollback()
    except Exception:  # noqa: BLE001 - closing the connection ends the transaction too
        pass
    try:
        connection.close()
    except Exception:  # noqa: BLE001
        pass


class Held:
    """One held lock; release() ends its transaction (and so the lock) at the right moment."""

    def __init__(self, owner: "AlgorithmLock", connection, build_id: str):
        self.owner = owner
        self.connection = connection
        self.build_id = build_id
        self.released = False

    async def release(self, *, confirmed: bool, hold_until: float) -> None:
        if self.released:
            return
        if not confirmed and self.owner.clock() < hold_until:
            log_event("algorithm_lock_held_until_slot_limit", "warning", ids={"build_id": self.build_id},
                      seconds=round(hold_until - self.owner.clock(), 1))
            await self.owner.sleep(max(0.0, hold_until - self.owner.clock()))
        self.released = True
        await asyncio.to_thread(self.owner.end, self.connection)
        log_event("algorithm_lock_released", ids={"build_id": self.build_id})


class AlgorithmLock:
    def __init__(self, settings, *, wait_seconds: float, connect=_connect, try_lock=_try, end=_end,
                 sleep=asyncio.sleep, clock=time.monotonic):
        self.settings = settings
        self.key = f"ifp.algorithm.{settings.ifp_cell}"
        self.wait_seconds = wait_seconds
        self.connect = connect
        self.try_lock = try_lock
        self.end = end
        self.sleep = sleep
        self.clock = clock

    async def acquire(self, build_id: str, reader: str, password: str) -> Held:
        """The lock, tried every POLL_SECONDS for wait_seconds. Unavailable("algorithm_lock") when
        another algorithm keeps it; Unavailable("serving_db") when the database cannot be reached."""
        deadline = self.clock() + self.wait_seconds
        try:
            connection = await asyncio.to_thread(self.connect, self.settings, reader, password)
        except store.DatabaseDown:
            raise Unavailable("serving_db") from None
        try:
            while True:
                if await asyncio.to_thread(self.try_lock, connection, self.key):
                    log_event("algorithm_lock_taken", ids={"build_id": build_id})
                    return Held(self, connection, build_id)
                if self.clock() + POLL_SECONDS > deadline:
                    break
                await self.sleep(POLL_SECONDS)
        except Unavailable:
            await asyncio.to_thread(self.end, connection)
            raise
        except Exception:  # noqa: BLE001 - psycopg.Error, OSError
            await asyncio.to_thread(self.end, connection)
            raise Unavailable("serving_db") from None
        await asyncio.to_thread(self.end, connection)
        log_event("algorithm_lock_busy", "warning", ids={"build_id": build_id}, waited=self.wait_seconds)
        raise Unavailable("algorithm_lock")
