"""A stand-in for app.store.PgStore with the same methods and the same rules as the tables of
migrations/0001_ask.sql (ids with their prefix, one number per turn in a conversation, the
turn's owner is the conversation's, an ended turn has finished_at, an answered turn its
answer_ref, only the updatable columns change). The real database is tested in l2/.
"""

from __future__ import annotations

import copy
import datetime
import re

from app.store import IN_PROGRESS, SeqTaken, UPDATABLE, unavailable

_IDS = {"turn_id": "trn", "conversation_id": "cnv", "session_id": "ses", "run_id": "run", "question_ref": "evt",
        "answer_ref": "evt"}
STATUSES = ("received", "running", "filing", "answered", "refused", "failed", "cancelled", "interrupted",
            "not_recorded")


def _check(row: dict) -> None:
    for key, prefix in _IDS.items():
        value = row.get(key)
        if value is not None and not re.fullmatch(prefix + r"_[0-9a-f]{32}", value):
            raise AssertionError(f"{key} is not an id")
    assert row["status"] in STATUSES
    assert row["routed"] in ("automatic", "chosen")
    assert row["routed"] == "automatic" or row["route_reason_code"] is None
    assert row["model_route"] in (None, "local", "hosted", "stub")
    assert row["status"] in IN_PROGRESS or row["finished_at"] is not None
    assert row["status"] != "answered" or row["answer_ref"] is not None


class MemStore:
    def __init__(self):
        self.conversations: dict[str, dict] = {}
        self.turns: dict[str, dict] = {}
        self.down = False

    def _up(self):
        if self.down:
            raise unavailable()

    def _joined(self, row: dict | None) -> dict | None:
        if row is None:
            return None
        conversation = self.conversations[row["conversation_id"]]
        out = copy.deepcopy(row)
        out.update(wall_scope=conversation["wall_scope"], time_mode=conversation["time_mode"],
                   as_of=conversation["as_of"], known_at=conversation["known_at"],
                   conversation_agent=conversation["agent"])
        return out

    async def ping(self) -> bool:
        return not self.down

    async def aclose(self) -> None:
        pass

    async def turn(self, turn_id: str) -> dict | None:
        self._up()
        return self._joined(self.turns.get(turn_id))

    async def conversation(self, conversation_id: str) -> dict | None:
        self._up()
        found = self.conversations.get(conversation_id)
        return copy.deepcopy(found) if found else None

    async def last_turn(self, conversation_id: str) -> dict | None:
        self._up()
        rows = sorted((t for t in self.turns.values() if t["conversation_id"] == conversation_id),
                      key=lambda t: t["seq"])
        return self._joined(rows[-1]) if rows else None

    async def running_count(self, owner_sub: str) -> int:
        self._up()
        return sum(1 for t in self.turns.values() if t["owner_sub"] == owner_sub and t["status"] in IN_PROGRESS)

    async def answered_before(self, conversation_id: str, seq: int, limit: int) -> list[dict]:
        self._up()
        rows = sorted((t for t in self.turns.values() if t["conversation_id"] == conversation_id and t["seq"] < seq
                       and t["status"] == "answered" and t["answer_ref"]), key=lambda t: t["seq"])
        return [self._joined(t) for t in rows[-limit:]] if limit > 0 else []

    async def create_turn(self, conversation: dict | None, turn: dict) -> int:
        self._up()
        if conversation is not None:
            assert conversation["conversation_id"] not in self.conversations
            self.conversations[conversation["conversation_id"]] = copy.deepcopy(conversation)
        held = self.conversations[turn["conversation_id"]]
        assert held["owner_sub"] == turn["owner_sub"], "a turn has the owner of its conversation"
        seq = 1 + max((t["seq"] for t in self.turns.values() if t["conversation_id"] == turn["conversation_id"]),
                      default=0)
        if turn.get("seq") is not None and turn["seq"] != seq:
            raise SeqTaken()
        row = dict(turn, seq=seq)
        _check(row)
        held["last_turn_at"] = turn["created_at"]
        self.turns[turn["turn_id"]] = row
        return seq

    async def update_turn(self, turn_id: str, **values) -> None:
        self._up()
        assert set(values) <= set(UPDATABLE), set(values) - set(UPDATABLE)
        row = dict(self.turns[turn_id], **values)
        _check(row)
        self.turns[turn_id] = row

    async def interrupt_left_over(self, now: datetime.datetime) -> int:
        self._up()
        count = 0
        for turn_id, row in self.turns.items():
            if row["status"] in IN_PROGRESS:
                self.turns[turn_id] = dict(row, status="interrupted", refusal_code="run_interrupted", finished_at=now)
                count += 1
        return count
