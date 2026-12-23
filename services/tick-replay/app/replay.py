"""The replay: publishes the generator's ticks in event-time order at TICK_RATE_PER_SECOND
(docs/contracts/api/stream.md, 5.2; docs/test-plans/tick-replay.md).

- Order: one tick every 1 / TICK_RATE_PER_SECOND seconds, the next series each time (the
  generator's round-robin). The event time is the moment the tick is made, so the ticks leave in
  non-decreasing event time. The pace is kept against a fixed schedule, so a slow send does not
  stretch the whole replay. Rate 0 publishes nothing.
- Key: the series id; value: the message as compact JSON, UTF-8.
- Broker down: the tick in hand is sent again after 1 s, doubling to 10 s, for ever, and no new
  tick is made meanwhile. Nothing piles up (no queue) and no tick that was made is lost; the
  walk simply pauses. /readyz reports not ready until a send succeeds again.
- TICK_AWKWARD: after the 10th, 20th, 30th and 40th tick of the walk, one extra message each: a
  repeated tick (the previous message again), a late tick (the previous tick of that series with
  an event time 60 seconds earlier and a lower sequence number), a tick for an unknown
  instrument (INS-GL-9999) and a malformed message (cut-off JSON). Each is named in the report.
  The planted bad tick (value -1, the 50th) is the generator's and is always sent.
- TICK_LIMIT: stop after that many ticks of the walk; 0 runs for ever.
- The report (log event tick_replay.report, counts only) is written every 60 seconds and at the
  end. It never holds a tick value.

The replay sets no tag: residency, source, receipt time and window id are set by tick-ingest
(stream.md 4 and 6.3); the walls in the message are the producer's statement, checked there.
"""

from __future__ import annotations

import asyncio
import datetime
import json
import time
from collections.abc import Iterator
from dataclasses import dataclass, field

from ifp_common.logging import log_event

FIRST_PAUSE, LONGEST_PAUSE = 1.0, 10.0
REPORT_SECONDS = 60.0
AWKWARD_AT = {10: "repeated", 20: "late", 30: "unknown_instrument", 40: "malformed"}
UNKNOWN_INSTRUMENT = "INS-GL-9999"
MALFORMED = b'{"schema_version": 1, "series_id": "TICK-INS-GL-0001", "value": '
PLANTED_BAD_VALUE = "-1"


class SinkDown(Exception):
    """The broker did not take the message."""


def encode(message: dict) -> bytes:
    return json.dumps(message, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


@dataclass
class Report:
    sent: int = 0                       # every message the broker took, awkward ones included
    walk: int = 0                       # ticks of the walk the broker took
    retries: int = 0                    # sends tried again because the broker did not take them
    planted_bad: int = 0                # value -1
    awkward: dict = field(default_factory=lambda: {name: 0 for name in AWKWARD_AT.values()})

    def as_detail(self) -> dict:
        return {"sent": self.sent, "walk": self.walk, "retries": self.retries, "planted_bad": self.planted_bad,
                "awkward": sorted(f"{name}:{count}" for name, count in self.awkward.items() if count)}


class Replay:
    def __init__(self, *, sink, messages: Iterator[dict], rate: int, awkward: bool = False, limit: int = 0,
                 sleep=asyncio.sleep, monotonic=time.monotonic):
        self.sink = sink
        self.messages = messages
        self.rate = rate
        self.awkward = awkward
        self.limit = limit
        self.report = Report()
        self._sleep = sleep
        self._monotonic = monotonic
        self._last_of_series: dict[str, dict] = {}
        self._previous: dict | None = None
        self._reported_at = 0.0

    async def _send(self, key: bytes, value: bytes) -> None:
        """Send one message; while the broker does not take it, the same message again after
        1 s, doubling to 10 s."""
        pause = FIRST_PAUSE
        while True:
            try:
                await self.sink.send(key, value)
                self.report.sent += 1
                return
            except SinkDown:
                self.report.retries += 1
                if self.report.retries == 1 or pause == LONGEST_PAUSE:
                    log_event("tick_replay.broker_down", "warning", retry_in=pause)
                await self._sleep(pause)
                pause = min(pause * 2, LONGEST_PAUSE)

    async def _extra(self, kind: str) -> None:
        previous = self._previous
        if previous is None:
            return
        if kind == "repeated":
            await self._send(previous["series_id"].encode(), encode(previous))
        elif kind == "late":
            moment = datetime.datetime.strptime(previous["ts"], "%Y-%m-%dT%H:%M:%SZ") - datetime.timedelta(seconds=60)
            late = dict(previous, ts=moment.strftime("%Y-%m-%dT%H:%M:%SZ"), seq=previous["seq"] - 1)
            await self._send(late["series_id"].encode(), encode(late))
        elif kind == "unknown_instrument":
            unknown = dict(previous, series_id=f"TICK-{UNKNOWN_INSTRUMENT}", subject_class="Instrument",
                           subject_id=UNKNOWN_INSTRUMENT, kind="trade_price", walls=[])
            await self._send(unknown["series_id"].encode(), encode(unknown))
        elif kind == "malformed":
            await self._send(b"TICK-INS-GL-0001", MALFORMED)
        self.report.awkward[kind] += 1
        log_event("tick_replay.awkward", case=kind)

    async def run(self) -> Report:
        if self.rate <= 0:
            log_event("tick_replay.idle", rate=0)
            while self.limit == 0:
                await self._sleep(3600)
            return self.report
        try:
            await self._walk()
        finally:  # also when the task is cancelled at a stop: the last report is written
            log_event("tick_replay.report", final=True, **self.report.as_detail())
        return self.report

    async def _walk(self) -> None:
        start = self._monotonic()
        self._reported_at = start
        interval = 1.0 / self.rate
        number = 0
        while self.limit == 0 or self.report.walk < self.limit:
            due = start + number * interval
            wait = due - self._monotonic()
            if wait > 0:
                await self._sleep(wait)
            message = next(self.messages)
            number += 1
            await self._send(message["series_id"].encode(), encode(message))
            self.report.walk += 1
            if message["value"] == PLANTED_BAD_VALUE:
                self.report.planted_bad += 1
            self._previous = message
            self._last_of_series[message["series_id"]] = message
            if self.awkward and self.report.walk in AWKWARD_AT:
                await self._extra(AWKWARD_AT[self.report.walk])
            if self._monotonic() - self._reported_at >= REPORT_SECONDS:
                self._reported_at = self._monotonic()
                log_event("tick_replay.report", **self.report.as_detail())
            if self._monotonic() - due > 10 * interval + LONGEST_PAUSE:
                # after a long outage: go on from now, do not rush to catch up
                start, number = self._monotonic(), 0
