"""The approval records of session-service: table ses.approval (data-model.md, 5.3), as
session_app. A mixin of app.store.PgStore, so that the session code stays as it was.

    audit_ref = await store.insert_approval(row, write_event)      # row + approval.requested, one transaction
    row = await store.approval(approval_id)
    rows = await store.approvals(cell=, status=, kind=, requested_by=, limit=, offset=)
    async with store.approval_tx(approval_id) as tx:               # the row, locked (FOR UPDATE)
        tx.row                                                     # None: no such record
        await tx.update(status="approved", ...)                    # only the columns session_app may change
        closed = await tx.revoke_sessions(now)                     # open sessions of this approval: revoked
        await write_event()                                        # raising rolls everything back

Every change of a record is written together with its audit event in ONE transaction: the
change is committed only when audit-service has stored the event (api/session-service.md,
section 10: "every approval change: 503 audit_unavailable"). The unit tests use a stand-in
with the same methods (tests/memapprovals.py).
"""

from __future__ import annotations

import contextlib
import datetime
from collections.abc import AsyncIterator, Awaitable, Callable

from psycopg.types.json import Jsonb

APPROVAL_COLUMNS = ("approval_id", "kind", "cell", "status", "requested_by", "requested_at", "request_auth_time",
                    "target", "reason_code", "decided_by", "decided_at", "decision_auth_time", "valid_until",
                    "used_at")
# The columns session_app may update (migrations/0001_session.sql, the last GRANT).
CHANGEABLE = frozenset({"status", "decided_by", "decided_at", "decision_auth_time", "valid_until", "used_at"})
SELECT_APPROVAL = f"SELECT {', '.join(APPROVAL_COLUMNS)} FROM ses.approval"
STATE_COLUMNS = "sid, kind, expires_at, closed_at, close_reason, approval_id"


class PgApprovalTx:
    """One locked approval record inside an open transaction."""

    def __init__(self, conn, row: dict | None):
        self._conn = conn
        self.row = row

    async def update(self, **values) -> dict:
        if not values or not set(values) <= CHANGEABLE:
            raise ValueError("only the decision columns of an approval change")
        names = sorted(values)
        cursor = await self._conn.execute(
            f"UPDATE ses.approval SET {', '.join(f'{name} = %s' for name in names)} WHERE approval_id = %s"
            f" RETURNING {', '.join(APPROVAL_COLUMNS)}",
            (*[values[name] for name in names], self.row["approval_id"]))
        self.row = await cursor.fetchone()
        return self.row

    async def revoke_sessions(self, now: datetime.datetime) -> list[dict]:
        """Close every open session issued under this approval, reason revoked (5.10, cancel)."""
        cursor = await self._conn.execute(
            "UPDATE ses.session SET closed_at = %s, close_reason = 'revoked'"
            " WHERE approval_id = %s AND closed_at IS NULL"
            f" RETURNING {STATE_COLUMNS}", (now, self.row["approval_id"]))
        return await cursor.fetchall()


class PgApprovals:
    """The approval methods of PgStore. Needs self.transaction() (app.store.PgStore)."""

    async def insert_approval(self, row: dict, write_event: Callable[[], Awaitable[str]]) -> str:
        async with self.transaction() as conn:
            await conn.execute(
                f"INSERT INTO ses.approval ({', '.join(APPROVAL_COLUMNS)})"
                f" VALUES ({', '.join(['%s'] * len(APPROVAL_COLUMNS))})",
                tuple(Jsonb(row[name]) if name == "target" else row[name] for name in APPROVAL_COLUMNS))
            return await write_event()

    async def approval(self, approval_id: str) -> dict | None:
        async with self.transaction() as conn:
            cursor = await conn.execute(SELECT_APPROVAL + " WHERE approval_id = %s", (approval_id,))
            return await cursor.fetchone()

    async def approvals(self, *, cell: str, status: str | None, kind: str | None, requested_by: str | None,
                        limit: int, offset: int) -> list[dict]:
        """Newest first. One more row than `limit` tells the caller there is a next page."""
        where, args = ["cell = %s"], [cell]
        for column, value in (("status", status), ("kind", kind), ("requested_by", requested_by)):
            if value is not None:
                where.append(f"{column} = %s")
                args.append(value)
        async with self.transaction() as conn:
            cursor = await conn.execute(
                SELECT_APPROVAL + f" WHERE {' AND '.join(where)} ORDER BY requested_at DESC, approval_id DESC"
                " LIMIT %s OFFSET %s", (*args, limit + 1, offset))
            return await cursor.fetchall()

    @contextlib.asynccontextmanager
    async def approval_tx(self, approval_id: str) -> AsyncIterator[PgApprovalTx]:
        async with self.transaction() as conn:
            cursor = await conn.execute(SELECT_APPROVAL + " WHERE approval_id = %s FOR UPDATE", (approval_id,))
            yield PgApprovalTx(conn, await cursor.fetchone())
