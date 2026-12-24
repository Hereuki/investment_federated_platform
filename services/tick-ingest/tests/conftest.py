"""Shared fixtures of the unit tests (level L1: no network, no database, no broker).

The environment is that of docs/contracts/topology.yaml (tick-ingest-<cell>, cell eu). The
stream loop is driven with stand-ins for its five parts, each as strict as the real one where
it matters here:
- FakeSource: the broker; hands out prepared windows, records committed offsets;
- FakeRecord: ts.tick with its primary key and quarantine.rejected_record, with one open
  transaction that only commit() makes visible (rollback() drops it);
- FakeLive: live.latest_value with the rule "a row is replaced only by a later (ts, seq)";
- FakeAudit: audit-service; can refuse a number of writes; keeps the idempotency keys;
- FakeCatalog: catalog-api's freshness path.
"""

from __future__ import annotations

import datetime
import importlib
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

ENV = {
    "IFP_CELL": "eu",
    "IFP_REGION": "EU",
    "IFP_SERVICE": "tick-ingest",
    "KAFKA_BOOTSTRAP": "kafka-eu:9092",
    "TICK_TOPIC": "ifp.eu.ticks.v1",
    "TICK_GROUP_ID": "tick-ingest-eu",
    "RECORD_DB_HOST": "record-db-eu",
    "RECORD_DB_NAME": "record",
    "IFP_PW_TICK_WRITER": "demo-eu-tick-writer",
    "LIVE_DB_HOST": "live-db-eu",
    "LIVE_DB_NAME": "live",
    "IFP_PW_LIVE_OWNER": "demo-eu-live-owner",
    "IFP_PW_LIVE_WRITER": "demo-eu-live-writer",
    "AUDIT_URL": "http://audit-service-eu:8000",
    "CATALOG_URL": "http://catalog-api-eu:8000",
}

# Variables Python and pytest need themselves; everything else is removed before a test.
_KEEP = ("PATH", "HOME", "LANG", "LC_ALL", "PYTHON", "PIP_", "GPG_KEY", "PYTEST_")

NOW = datetime.datetime(2026, 12, 21, 9, 15, 30, tzinfo=datetime.timezone.utc)
SERIES = ("TICK-INS-GL-0001", "TICK-INS-GL-0002", "TICK-INS-GL-0003", "TICK-INS-GL-0004", "TICK-INS-GL-0005",
          "MARK-PRT-EU-M001")


@pytest.fixture
def env(monkeypatch):
    """Exactly the environment above, and nothing else of ours."""
    for name in list(os.environ):
        if not name.startswith(_KEEP):
            monkeypatch.delenv(name)
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    return dict(ENV)


def fresh_app_modules() -> None:
    for name in [name for name in sys.modules if name == "app" or name.startswith("app.")]:
        del sys.modules[name]


@pytest.fixture
def settings(env):
    fresh_app_modules()
    from app.config import load_settings

    return load_settings()


@pytest.fixture(scope="session")
def generated():
    from app.generated import load

    return load("/app/generated", cell="eu", lib="/app/data-products/_lib")


# ------------------------------------------------------------------ messages


def tick(number: int, series: str = "TICK-INS-GL-0001", *, ts: str = "2026-12-21T09:15:02Z", seq: int | None = None,
         value: str = "48.37", **changes) -> dict:
    """One message of stream.md section 4."""
    mark = series.startswith("MARK-")
    subject = series.split("-", 1)[1]
    body = {
        "schema_version": 1, "series_id": series, "subject_class": "Portfolio" if mark else "Instrument",
        "subject_id": subject, "kind": "mandate_mark" if mark else "trade_price", "ts": ts,
        "seq": 1798103702000 + number if seq is None else seq, "value": "710412.56" if mark else value,
        "unit": "EUR", "walls": ["M-EU-001"] if mark else [],
    }
    body.update(changes)
    return body


def message(offset: int, body, *, partition: int = 0, received: datetime.datetime | None = None):
    from app.messages import Message

    if isinstance(body, (bytes, bytearray)):
        raw = bytes(body)
    elif isinstance(body, str):
        raw = body.encode("utf-8")
    else:
        raw = json.dumps(body, separators=(",", ":")).encode("utf-8")
    key = body.get("series_id", "").encode() if isinstance(body, dict) and isinstance(body.get("series_id"), str) else None
    return Message(partition=partition, offset=offset, key=key, value=raw,
                   received_at=received or (NOW - datetime.timedelta(seconds=1)))


def good_window(count: int = 25, first_offset: int = 1200, first_seq: int = 0) -> list:
    """`count` good ticks over the six series, round-robin, event times one second apart."""
    out = []
    for n in range(count):
        series = SERIES[n % len(SERIES)]
        ts = (NOW - datetime.timedelta(seconds=count - n + 2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        out.append(message(first_offset + n, tick(n, series, ts=ts, seq=1798103702000 + first_seq + n)))
    return out


# ------------------------------------------------------------------ stand-ins


class FakeSource:
    def __init__(self, windows: list[list] | None = None):
        self.windows = list(windows or [])
        self.reads = 0
        self.committed: list[list[int]] = []
        self.healthy = True
        self.refuse_commits = 0

    def read_window(self, seconds, most):
        self.reads += 1
        if not self.windows:
            return []
        window = self.windows.pop(0)
        return window[:most]

    def commit(self, batch):
        if self.refuse_commits:
            self.refuse_commits -= 1
            raise RuntimeError("broker refused the commit")
        self.committed.append([m.offset for m in batch])

    def ping(self):
        return self.healthy

    def close(self):
        pass


class FakeRecord:
    """ts.tick (primary key series_id, ts, seq), quarantine.rejected_record; one transaction."""

    def __init__(self, walls=("M-EU-001", "M-EU-002", "RL-EU-01")):
        self._walls = frozenset(walls)
        self.ticks: dict[tuple, object] = {}
        self.quarantine: list = []
        self.pending_ticks: dict[tuple, object] = {}
        self.pending_quarantine: list = []
        self.down = 0  # the next n calls of store() fail
        self.commits = 0
        self.rollbacks = 0
        self.refuse_residency = False

    def walls(self):
        from app.stores import StoreDown

        if self.down:
            raise StoreDown("record-db")
        return self._walls

    def store(self, ticks, rejects, *, window_id):
        from app.messages import Reject
        from app.stores import StoreDown

        self.pending_ticks, self.pending_quarantine = {}, []
        if self.down:
            self.down -= 1
            raise StoreDown("record-db")
        stored, refused = 0, []
        for t in ticks:
            if self.refuse_residency and t.residency != "EU":
                refused.append(Reject("wrong_residency", "ifp:wrong_residency", t.partition, t.offset, t.payload))
                continue
            if t.key in self.ticks or t.key in self.pending_ticks:
                continue
            self.pending_ticks[t.key] = t
            stored += 1
        self.pending_quarantine = [(window_id, r) for r in list(rejects) + refused]
        return stored, len(ticks) - stored - len(refused), refused

    def commit(self):
        self.ticks.update(self.pending_ticks)
        self.quarantine += self.pending_quarantine
        self.pending_ticks, self.pending_quarantine = {}, []
        self.commits += 1

    def rollback(self):
        self.pending_ticks, self.pending_quarantine = {}, []
        self.rollbacks += 1

    def ping(self):
        return not self.down

    def close(self):
        pass


class FakeLive:
    def __init__(self):
        self.rows: dict[str, object] = {}
        self.down = 0
        self.writes = 0

    def upsert(self, ticks):
        from app.stores import StoreDown

        if self.down:
            self.down -= 1
            raise StoreDown("live-db")
        for t in ticks:
            held = self.rows.get(t.series_id)
            if held is None or (t.ts, t.seq) > (held.ts, held.seq):
                self.rows[t.series_id] = t
        self.writes += 1

    def ping(self):
        return not self.down

    def close(self):
        pass


class FakeAudit:
    def __init__(self):
        self.events: list[dict] = []
        self.keys: list[str] = []
        self.refuse = 0  # the next n writes fail
        self.released = 0

    async def tick_window(self, fields):
        from ifp_common.audit import build_event
        from ifp_common.errors import IfpError

        key = fields["window_id"].split("_", 1)[1]
        body = build_event("tick.window", fields=fields, idempotency_key=key)  # the real checks
        self.keys.append(key)
        if self.refuse:
            self.refuse -= 1
            raise IfpError(503, "audit_unavailable", "x")
        if key not in [e["idempotency_key"] for e in self.events]:
            self.events.append(body)
        return "evt_" + "0" * 32

    async def release_loaded(self, release):
        from ifp_common.errors import IfpError

        if self.refuse:
            self.refuse -= 1
            raise IfpError(503, "audit_unavailable", "x")
        self.released += 1
        return "evt_" + "1" * 32

    async def aclose(self):
        pass


class FakeCatalog:
    def __init__(self):
        self.calls: list[tuple] = []
        self.ok = True

    async def freshness(self, last_loaded_at, last_known_at):
        self.calls.append((last_loaded_at, last_known_at))
        return self.ok

    async def aclose(self):
        pass


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


async def direct(fn, *args, **kw):
    return fn(*args, **kw)


@pytest.fixture
def parts():
    return {"source": FakeSource(), "record": FakeRecord(), "live": FakeLive(), "audit": FakeAudit(),
            "catalog": FakeCatalog()}


@pytest.fixture
def make_stream(settings, generated, parts):
    """A Stream with the stand-ins; returns (stream, pauses, clock)."""
    from app.stream import Stream

    def make(windows=None, **changes):
        parts["source"].windows = list(windows or [])
        pauses: list[float] = []
        clock = Clock()

        async def sleep(seconds):
            pauses.append(seconds)
            clock.t += seconds

        stream = Stream(settings=changes.pop("settings", settings), generated=generated, walls=parts["record"].walls(),
                        to_thread=direct, sleep=sleep, now=lambda: NOW, monotonic=clock, **parts)
        return stream, pauses, clock

    return make


def reload_main():
    fresh_app_modules()
    return importlib.import_module("app.main")
