"""A stand-in for app.store.PgStore, in memory, with the same methods and the same rules.

open_session() keeps the row only when write_event() succeeds (the transaction of 5.3, step
6). `up = False` makes every call fail as a database that cannot be reached does.
"""

from __future__ import annotations

import datetime

from ifp_common.errors import IfpError

from app.store import UNAVAILABLE_CODE, UNAVAILABLE_MESSAGE, BudgetExhausted
from memapprovals import MemApprovals


class MemoryStore(MemApprovals):
    def __init__(self):
        self.rows: dict[str, dict] = {}
        self.approval_rows: dict[str, dict] = {}
        self.up = True
        self.rolled_back = 0
        self.closed = False

    def _check(self) -> None:
        if not self.up:
            raise IfpError(503, UNAVAILABLE_CODE, UNAVAILABLE_MESSAGE)

    async def open_session(self, row: dict, write_event, *, budget: tuple[int, datetime.datetime] | None = None) -> str:
        self._check()
        if budget is not None:
            limit, since = budget
            used = [r for r in self.rows.values()
                    if r["sub"] == row["sub"] and r["kind"] == row["kind"] and r["issued_at"] >= since]
            if len(used) >= limit:
                raise BudgetExhausted()
        if row["sid"] in self.rows:
            raise AssertionError("a session id was made twice")
        try:
            ref = await write_event()
        except BaseException:
            self.rolled_back += 1
            raise
        self.rows[row["sid"]] = dict(row, closed_at=None, close_reason=None)
        return ref

    async def state(self, sid: str) -> dict | None:
        self._check()
        row = self.rows.get(sid)
        return dict(row) if row else None

    async def close(self, sid: str, reason: str, now: datetime.datetime, kind: str):
        self._check()
        row = self.rows.get(sid)
        if row is None or row["kind"] != kind:
            return None
        if row["closed_at"] is not None:
            return dict(row), False
        row["closed_at"], row["close_reason"] = now, reason
        return dict(row), True

    async def close_expired(self, now: datetime.datetime, limit: int = 100, audit=None) -> list[dict]:
        self._check()
        out = []
        due = [row for row in sorted(self.rows.values(), key=lambda r: r["expires_at"])
               if row["closed_at"] is None and row["expires_at"] <= now][:limit]
        for row in due:
            if audit is not None and not await audit(dict(row)):
                continue
            row["closed_at"], row["close_reason"] = now, "expired"
            out.append(dict(row))
        return out

    async def ping(self) -> bool:
        return self.up

    async def aclose(self) -> None:
        self.closed = True
