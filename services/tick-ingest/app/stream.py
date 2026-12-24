"""The stream loop of tick-ingest: one window, step by step (docs/contracts/api/stream.md, 6.2 and 6.5).

    1  read       messages until TICK_WINDOW_SECONDS have passed or TICK_WINDOW_MAX are read;
                  an empty window ends here (no event)
    2  check      rules and tags of EP1 (app.messages); the window id is bat_ + 32 hex
    3  record     insert into ts.tick (ON CONFLICT DO NOTHING) and quarantine.rejected_record,
                  not committed
    4  audit      tick.window; not accepted: roll back, keep the window, read nothing new, try
                  again after 1 s, doubling to 10 s
    5  commit     the record transaction
    6  latest     live.latest_value, the newest accepted tick per series; live-db down: tried
                  again (1 s, doubling to 10 s) until written; the history stays committed
    7  offsets    committed to the broker only now
    8  freshness  every TICK_FRESHNESS_SECONDS, if ticks were stored (a failure is logged only)

record-db down is handled as audit down (step 3 is tried again). The parts (source, record,
live, audit, catalog) are injected, so the unit tests drive the loop with stand-ins.
"""

from __future__ import annotations

import asyncio
import datetime
import time
from dataclasses import dataclass, field

from ifp_common import ids
from ifp_common.errors import IfpError
from ifp_common.logging import log_event

from app import messages
from app.generated import Generated
from app.stores import StoreDown, utc

FIRST_PAUSE, LONGEST_PAUSE = 1.0, 10.0
WALLS_REREAD_SECONDS = 60.0


def utc_now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


@dataclass
class WindowResult:
    window_id: str
    fields: dict
    stored: int
    duplicate: int
    rejected: int
    reasons: dict = field(default_factory=dict)


@dataclass
class Health:
    """What /readyz reports besides the live probes: the last outcome of each step."""

    kafka: bool = False
    record_db: bool = False
    live_db: bool = False
    audit: bool = False


class Stream:
    def __init__(self, *, settings, generated: Generated, source, record, live, audit, catalog,
                 walls: frozenset[str], to_thread=asyncio.to_thread, sleep=asyncio.sleep,
                 now=utc_now, monotonic=time.monotonic):
        self.settings = settings
        self.generated = generated
        self.source = source
        self.record = record
        self.live = live
        self.audit = audit
        self.catalog = catalog
        self.walls = walls
        self.health = Health(kafka=False, record_db=True, live_db=True, audit=True)
        self._to_thread = to_thread
        self._sleep = sleep
        self._now = now
        self._monotonic = monotonic
        self._walls_read_at = monotonic()
        self._freshness_at = monotonic()
        self._stored_since_freshness = False
        self._newest_receipt: datetime.datetime | None = None
        self.windows = 0

    # ------------------------------------------------------------------ the loop

    async def run_forever(self) -> None:
        while True:
            try:
                await self.one_window()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - never die quietly: log, pause, go on
                log_event("tick_window_failed", "error", error=type(exc).__name__)
                await self._sleep(FIRST_PAUSE)

    async def one_window(self) -> WindowResult | None:
        await self._maybe_reread_walls()
        batch = await self._to_thread(self.source.read_window, self.settings.tick_window_seconds,
                                      self.settings.tick_window_max)                       # 1
        self.health.kafka = bool(getattr(self.source, "healthy", True)) or bool(batch)
        if not batch:
            await self._maybe_freshness()
            return None
        window_start = batch[0].received_at
        window_end = batch[-1].received_at
        window_id = ids.new_id("bat")
        now = self._now()
        accepted, rejected = [], []
        for message in batch:                                                             # 2
            outcome = messages.check(message, generated=self.generated, walls=self.walls,
                                     region=self.settings.ifp_region, window_id=window_id, now=now,
                                     max_future_seconds=self.settings.tick_max_future_seconds)
            (accepted if isinstance(outcome, messages.Tick) else rejected).append(outcome)
        unique, repeats = messages.without_repeats(accepted)

        pause = FIRST_PAUSE
        while True:                                                                       # 3 to 5
            try:
                stored, duplicate, refused = await self._to_thread(self.record.store, unique, rejected,
                                                                   window_id=window_id)
                self.health.record_db = True
            except StoreDown:
                self.health.record_db = False
                log_event("tick_window_retry", "warning", ids={"batch_id": window_id}, step="record", retry_in=pause)
                await self._sleep(pause)
                pause = min(pause * 2, LONGEST_PAUSE)
                continue
            all_rejected = rejected + refused
            fields = {
                "window_id": window_id, "topic": self.settings.tick_topic,
                "partition": batch[0].partition,
                "first_offset": min(m.offset for m in batch), "last_offset": max(m.offset for m in batch),
                "ticks_read": len(batch), "ticks_stored": stored, "ticks_duplicate": duplicate + repeats,
                "ticks_rejected": len(all_rejected),
                "window_start": utc(window_start), "window_end": utc(window_end),
            }
            try:
                await self.audit.tick_window(fields)                                       # 4
                self.health.audit = True
            except IfpError:
                self.health.audit = False
                await self._to_thread(self.record.rollback)
                log_event("tick_window_retry", "warning", ids={"batch_id": window_id}, step="audit", retry_in=pause)
                await self._sleep(pause)
                pause = min(pause * 2, LONGEST_PAUSE)
                continue
            try:
                await self._to_thread(self.record.commit)                                  # 5
            except StoreDown:
                self.health.record_db = False
                log_event("tick_window_retry", "warning", ids={"batch_id": window_id}, step="commit", retry_in=pause)
                await self._sleep(pause)
                pause = min(pause * 2, LONGEST_PAUSE)
                continue
            break

        refused_keys = {(r.partition, r.offset) for r in refused}
        kept = [tick for tick in unique if (tick.partition, tick.offset) not in refused_keys]
        newest = messages.newest_per_series(kept)
        pause = FIRST_PAUSE
        while True:                                                                       # 6
            try:
                await self._to_thread(self.live.upsert, newest)
                self.health.live_db = True
                break
            except StoreDown:
                self.health.live_db = False
                log_event("tick_window_retry", "warning", ids={"batch_id": window_id}, step="live", retry_in=pause)
                await self._sleep(pause)
                pause = min(pause * 2, LONGEST_PAUSE)

        pause = FIRST_PAUSE
        while True:                                                                       # 7
            try:
                await self._to_thread(self.source.commit, batch)
                break
            except Exception as exc:  # noqa: BLE001 - the broker refused: the rows are safe to store again
                self.health.kafka = False
                log_event("tick_window_retry", "warning", ids={"batch_id": window_id}, step="offsets",
                          error=type(exc).__name__, retry_in=pause)
                await self._sleep(pause)
                pause = min(pause * 2, LONGEST_PAUSE)

        if stored:
            self._stored_since_freshness = True
            self._newest_receipt = max(filter(None, [self._newest_receipt, window_end]))
        reasons: dict[str, int] = {}
        for reject in all_rejected:
            reasons[reject.reason] = reasons.get(reject.reason, 0) + 1
        self.windows += 1
        log_event("tick.window", ids={"batch_id": window_id}, first_offset=fields["first_offset"],
                  last_offset=fields["last_offset"], read=len(batch), stored=stored,
                  duplicate=duplicate + repeats, rejected=len(all_rejected),
                  reasons=sorted(f"{code}:{count}" for code, count in reasons.items()))
        await self._maybe_freshness()                                                     # 8
        return WindowResult(window_id=window_id, fields=fields, stored=stored, duplicate=duplicate + repeats,
                            rejected=len(all_rejected), reasons=reasons)

    # ------------------------------------------------------------------ the side steps

    async def _maybe_reread_walls(self) -> None:
        if self._monotonic() - self._walls_read_at < WALLS_REREAD_SECONDS:
            return
        try:
            self.walls = await self._to_thread(self.record.walls)
            self.health.record_db = True
        except StoreDown:
            self.health.record_db = False  # the last list read stays in use
        self._walls_read_at = self._monotonic()

    async def _maybe_freshness(self) -> None:
        if not self._stored_since_freshness:
            return
        if self._monotonic() - self._freshness_at < self.settings.tick_freshness_seconds:
            return
        self._freshness_at = self._monotonic()
        took = await self.catalog.freshness(utc(self._now()), utc(self._newest_receipt or self._now()))
        if took:
            self._stored_since_freshness = False
