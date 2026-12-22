"""Anchoring (docs/contracts/api/audit-service.md, sections 4.5 and 9).

The newest chain hash is handed to audit-anchor, which keeps it in a file audit-service
cannot rewrite. One round:

    1. reconcile  ask audit-anchor for its lines beyond the newest row of aud.anchor. A line
                  without a row is a round that stopped half-way (the process ended between
                  the answer of audit-anchor and the commit); the row and the event
                  anchor.written are written now. A line the trail does not agree with is
                  logged as anchor_mismatch and left for the verify command.
    2. anchor     if an event other than anchor.written is waiting: POST the newest seq and
                  hash, then write the row in aud.anchor and the event anchor.written in one
                  transaction.

If audit-anchor cannot be reached, events are still accepted; the round is tried again every
10 seconds and /readyz shows anchor: false.
"""

from __future__ import annotations

import asyncio
import datetime
import re
import time

from ifp_common import clock
from ifp_common.errors import IfpError
from ifp_common.http import ServiceClient
from ifp_common.logging import log_event

RETRY_SECONDS = 10.0
TICK_SECONDS = 1.0
PAGE = 1000
MAX_PAGES = 100000
TIMEOUT_SECONDS = 5.0

_HASH = re.compile(r"^[0-9a-f]{64}$")
_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

KEEPER_MESSAGE = "A service this request needs cannot be reached."


def keeper_unavailable() -> IfpError:
    return IfpError(503, "audit_anchor_unavailable", KEEPER_MESSAGE)


def parse_time(text: str) -> datetime.datetime:
    return datetime.datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)


def ack_of(line: dict) -> str:
    """The line audit-anchor keeps and acknowledges: "<seq> <hex hash> <timestamp>"."""
    return f"{line['seq']} {line['hash']} {line['anchored_at']}"


def _is_line(item: object) -> bool:
    return (isinstance(item, dict) and set(item) == {"seq", "hash", "anchored_at"}
            and isinstance(item["seq"], int) and not isinstance(item["seq"], bool) and item["seq"] >= 1
            and isinstance(item["hash"], str) and _HASH.fullmatch(item["hash"]) is not None
            and isinstance(item["anchored_at"], str) and _TIMESTAMP.fullmatch(item["anchored_at"]) is not None)


def _line_of_ack(ack: object) -> dict | None:
    if not isinstance(ack, str):
        return None
    parts = ack.split(" ")
    if len(parts) != 3 or not parts[0].isdigit():
        return None
    line = {"seq": int(parts[0]), "hash": parts[1], "anchored_at": parts[2]}
    return line if _is_line(line) and ack_of(line) == ack else None


class Keeper:
    """The client of audit-anchor. Every answer is checked before it is used."""

    def __init__(self, base_url: str, *, client: ServiceClient | None = None):
        self._client = client or ServiceClient("audit-anchor", base_url, timeout=TIMEOUT_SECONDS)

    async def lines(self, from_seq: int = 1) -> list[dict]:
        """Every line with seq >= from_seq, in order."""
        out: list[dict] = []
        for _ in range(MAX_PAGES):
            response = await self._client.request("GET", "/v1/anchors", params={"from_seq": from_seq, "limit": PAGE})
            try:
                body = response.json() if response.status_code == 200 else None
            except ValueError:
                body = None
            if not isinstance(body, dict) or not isinstance(body.get("items"), list) \
                    or not all(_is_line(item) for item in body["items"]):
                raise keeper_unavailable()
            out.extend(body["items"])
            cursor = body.get("next_cursor")
            if cursor is None:
                return out
            if not (isinstance(cursor, str) and cursor.isdigit() and int(cursor) > from_seq):
                raise keeper_unavailable()
            from_seq = int(cursor)
        raise keeper_unavailable()

    async def append(self, seq: int, hash_hex: str, anchored_at: str) -> tuple[str, dict | None]:
        """("ok", the acknowledged line) for 201 and 200; ("out_of_order", None) and
        ("conflict", None) for the two 409 answers. Anything else: 503."""
        response = await self._client.request(
            "POST", "/v1/anchors", json={"seq": seq, "hash": hash_hex, "anchored_at": anchored_at})
        try:
            body = response.json()
        except ValueError:
            raise keeper_unavailable() from None
        if response.status_code in (200, 201) and isinstance(body, dict):
            line = _line_of_ack(body.get("ack"))
            if line is None or line["seq"] != seq or line["hash"] != hash_hex:
                raise keeper_unavailable()
            return "ok", line
        code = body.get("error", {}).get("code") if isinstance(body, dict) and isinstance(body.get("error"), dict) else None
        if response.status_code == 409 and code == "anchor_out_of_order":
            return "out_of_order", None
        if response.status_code == 409 and code == "anchor_conflict":
            return "conflict", None
        log_event("anchor_refused", "error", status=response.status_code, code=code if isinstance(code, str) else None)
        raise keeper_unavailable()

    async def aclose(self) -> None:
        await self._client.aclose()


class Anchorer:
    def __init__(self, trail, keeper, settings, *, monotonic=None):
        self.trail = trail
        self.keeper = keeper
        self.every_events = settings.audit_anchor_every_events
        self.every_seconds = settings.audit_anchor_every_seconds
        self.ok = False  # the last anchor attempt succeeded (/readyz "anchor")
        self._reconciled = False
        self._retry_at = 0.0
        self._monotonic = monotonic or time.monotonic

    def _due(self, state: dict) -> bool:
        if not state["pending"]:
            return False
        if state["head_seq"] - state["anchored_seq"] >= self.every_events:
            return True
        since = state["anchored_at"] or state["pending_since"]
        return (clock.now() - since).total_seconds() >= self.every_seconds

    async def reconcile(self) -> bool:
        """Step 1 of a round. False when a line of audit-anchor does not agree with the trail."""
        state = await asyncio.to_thread(self.trail.anchor_state)
        agreed = True
        for line in await self.keeper.lines(state["anchored_seq"] + 1):
            result = await asyncio.to_thread(
                self.trail.record_anchor, line["seq"], line["hash"], parse_time(line["anchored_at"]), ack_of(line))
            if result == "recorded":
                log_event("anchor_repaired", "warning", seq=line["seq"])
            elif result == "mismatch":
                log_event("anchor_mismatch", "error", seq=line["seq"])
                agreed = False
        return agreed

    async def anchor_now(self) -> bool:
        """One round. True when it succeeded (also when there was nothing to anchor)."""
        agreed = await self.reconcile()
        self._reconciled = True
        state = await asyncio.to_thread(self.trail.anchor_state)
        if not state["pending"]:
            return agreed
        seq, hash_hex = state["head_seq"], state["head_hash"]
        result, line = await self.keeper.append(seq, hash_hex, clock.ts(clock.now()))
        if result != "ok":
            # out_of_order: audit-anchor holds a newer line (the next round reconciles it).
            # conflict: it holds another hash for this seq.
            log_event("anchor_mismatch" if result == "conflict" else "anchor_out_of_order", "error", seq=seq)
            return False
        recorded = await asyncio.to_thread(
            self.trail.record_anchor, seq, hash_hex, parse_time(line["anchored_at"]), ack_of(line))
        if recorded == "mismatch":
            log_event("anchor_mismatch", "error", seq=seq)
            return False
        log_event("anchor_written", seq=seq)
        return agreed

    async def step(self) -> None:
        """Called every second: runs a round when one is due."""
        now = self._monotonic()
        if now < self._retry_at:
            return
        try:
            if self._reconciled and self.ok:
                state = await asyncio.to_thread(self.trail.anchor_state)
                if not self._due(state):
                    return
            self.ok = await self.anchor_now()
        except IfpError as error:
            self.ok = False
            log_event("anchor_attempt_failed", "warning", code=error.code)
        if not self.ok:
            self._retry_at = self._monotonic() + RETRY_SECONDS

    async def run(self) -> None:
        while True:
            try:
                await self.step()
            except asyncio.CancelledError:
                raise
            except Exception as error:  # the task must not die: events keep coming
                self.ok = False
                self._retry_at = self._monotonic() + RETRY_SECONDS
                log_event("anchor_task_error", "error", exception=type(error).__name__)
            await asyncio.sleep(TICK_SECONDS)
