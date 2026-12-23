"""The approval methods of the in-memory store (a stand-in for app.approval_store.PgApprovals),
with the same rules: a change is kept only when the block ends without an exception (the
transaction commits), the two people of a record differ (the table's check), and only the
decision columns change.
"""

from __future__ import annotations

import contextlib
import copy
import datetime

from app.approval_store import CHANGEABLE


class MemApprovalTx:
    def __init__(self, store, row: dict | None):
        self._store = store
        self.row = copy.deepcopy(row)
        self.closed_sessions: dict[str, dict] = {}

    async def update(self, **values) -> dict:
        if not values or not set(values) <= CHANGEABLE:
            raise ValueError("only the decision columns of an approval change")
        row = dict(self.row, **values)
        if row["decided_by"] is not None and row["decided_by"] == row["requested_by"]:
            raise AssertionError("approval_two_people: the check of the table refuses this")
        self.row = row
        return dict(row)

    async def revoke_sessions(self, now: datetime.datetime) -> list[dict]:
        out = []
        for sid, session in self._store.rows.items():
            if session.get("approval_id") == self.row["approval_id"] and session["closed_at"] is None:
                self.closed_sessions[sid] = dict(session, closed_at=now, close_reason="revoked")
                out.append(dict(self.closed_sessions[sid]))
        return out


class MemApprovals:
    """Needs self.approval_rows (dict) and self.rows (the sessions) and self._check()."""

    async def insert_approval(self, row: dict, write_event) -> str:
        self._check()
        if row["approval_id"] in self.approval_rows:
            raise AssertionError("an approval id was made twice")
        try:
            ref = await write_event()
        except BaseException:
            self.rolled_back += 1
            raise
        self.approval_rows[row["approval_id"]] = copy.deepcopy(row)
        return ref

    async def approval(self, approval_id: str) -> dict | None:
        self._check()
        row = self.approval_rows.get(approval_id)
        return copy.deepcopy(row) if row else None

    async def approvals(self, *, cell, status, kind, requested_by, limit, offset) -> list[dict]:
        self._check()
        rows = [row for row in self.approval_rows.values() if row["cell"] == cell
                and (status is None or row["status"] == status) and (kind is None or row["kind"] == kind)
                and (requested_by is None or row["requested_by"] == requested_by)]
        rows.sort(key=lambda row: (row["requested_at"], row["approval_id"]), reverse=True)
        return copy.deepcopy(rows[offset:offset + limit + 1])

    @contextlib.asynccontextmanager
    async def approval_tx(self, approval_id: str):
        self._check()
        tx = MemApprovalTx(self, self.approval_rows.get(approval_id))
        try:
            yield tx
        except BaseException:
            self.rolled_back += 1
            raise
        if tx.row is not None:
            self.approval_rows[approval_id] = tx.row
        self.rows.update(tx.closed_sessions)
