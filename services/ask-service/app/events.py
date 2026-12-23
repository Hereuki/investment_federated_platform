"""The event stream of a turn (api/ask-service.md, 5.4): the buffer of its events in memory and
the Server-Sent Events it is sent as.

    hub = EventHub(buffer_seconds=600)
    stream = hub.open(turn_id)                       # when the turn starts
    stream.put("status", code="checking_access", detail=None)
    ...
    stream.put("done", status="answered", receipt_ref=..., evidence_state="verified")
    async for chunk in sse(stream, after=3): ...     # what GET /v1/turns/{id}/events sends

Rules kept here:
- every event has `seq` 1, 2, 3, ... per turn (the `id:` line and `data.seq`), `turn_id` and `at`;
- `done` is the last event, exactly once; nothing is put after it;
- a stream resumes after a number (Last-Event-ID or ?after=) with no repeat and no gap;
- a keep-alive comment every 15 seconds while nothing happens;
- a finished turn's events are dropped `buffer_seconds` after `done`.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

from ifp_common import clock

KEEP_ALIVE_SECONDS = 15.0
RETRY_MILLISECONDS = 2000
KINDS = ("status", "route", "evidence", "text", "citation", "withheld", "receipt", "error", "done")


def _monotonic() -> float:  # one place, so that tests can move this clock
    return time.monotonic()


@dataclass
class TurnEvents:
    turn_id: str
    events: list[dict] = field(default_factory=list)  # [{"seq", "kind", "data"}]
    finished_at: float | None = None  # monotonic time of `done`
    changed: asyncio.Condition = field(default_factory=asyncio.Condition)

    @property
    def done(self) -> bool:
        return self.finished_at is not None

    def last_seq(self) -> int:
        return self.events[-1]["seq"] if self.events else 0

    async def put(self, kind: str, **fields) -> int:
        """Append one event; returns its number. Nothing is added after `done`."""
        if kind not in KINDS:
            raise ValueError(f"unknown event kind {kind!r}")
        async with self.changed:
            if self.done:
                return self.last_seq()
            seq = self.last_seq() + 1
            data = {"turn_id": self.turn_id, "seq": seq, "at": clock.ts(clock.now())}
            data.update(fields)
            self.events.append({"seq": seq, "kind": kind, "data": data})
            if kind == "done":
                self.finished_at = _monotonic()
            self.changed.notify_all()
            return seq

    def kinds(self) -> list[str]:
        return [event["kind"] for event in self.events]

    def has_kind(self, kind: str) -> bool:
        return any(event["kind"] == kind for event in self.events)


class EventHub:
    """The event buffers of the turns this process runs."""

    def __init__(self, buffer_seconds: int):
        self.buffer_seconds = buffer_seconds
        self._turns: dict[str, TurnEvents] = {}

    def open(self, turn_id: str) -> TurnEvents:
        self.prune()
        stream = TurnEvents(turn_id)
        self._turns[turn_id] = stream
        return stream

    def get(self, turn_id: str) -> TurnEvents | None:
        self.prune()
        return self._turns.get(turn_id)

    def prune(self) -> int:
        """Drop the buffers of turns that finished more than buffer_seconds ago."""
        limit = _monotonic() - self.buffer_seconds
        gone = [turn_id for turn_id, stream in self._turns.items()
                if stream.finished_at is not None and stream.finished_at < limit]
        for turn_id in gone:
            del self._turns[turn_id]
        return len(gone)


def encode(seq: int | None, kind: str, data: dict) -> bytes:
    """One event as it goes on the wire: id, event, data (one line of JSON), an empty line."""
    line = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    head = f"id: {seq}\n" if seq is not None else ""
    return f"{head}event: {kind}\ndata: {line}\n\n".encode("utf-8")


def done_from_row(turn_id: str, row: dict, after: int) -> bytes:
    """The one `done` event of a finished turn whose events are gone (also after a restart):
    built from the turn's row. Its number is the one after what the client has seen, so the
    numbers it sees still only go up."""
    seq = max(after, 0) + 1
    data = {"turn_id": turn_id, "seq": seq, "at": clock.ts(clock.now()), "status": row["status"],
            "receipt_ref": row.get("answer_ref") if row["status"] == "answered" else None,
            "evidence_state": row.get("evidence_state") if row["status"] == "answered" else None}
    return encode(seq, "done", data)


async def sse(stream: TurnEvents, after: int, *, keep_alive: float = KEEP_ALIVE_SECONDS) -> AsyncIterator[bytes]:
    """The stream of one turn from the event after `after` to `done`, then the end. A comment
    line `: keep-alive` is sent after `keep_alive` seconds without an event."""
    yield f"retry: {RETRY_MILLISECONDS}\n\n".encode("ascii")
    position = max(after, 0)
    while True:
        async with stream.changed:
            pending = [event for event in stream.events if event["seq"] > position]
            if not pending and not stream.done:
                try:
                    await asyncio.wait_for(stream.changed.wait(), timeout=keep_alive)
                except asyncio.TimeoutError:
                    pass
                pending = [event for event in stream.events if event["seq"] > position]
        if not pending:
            if stream.done:
                return
            yield b": keep-alive\n\n"
            continue
        for event in pending:
            yield encode(event["seq"], event["kind"], event["data"])
            position = event["seq"]
            if event["kind"] == "done":
                return
