"""Shared fixtures (level L1: no network, no broker).

The environment is that of docs/contracts/topology.yaml (tick-replay-<cell>, cell eu). The
replay runs on a fake clock (sleep moves it) against FakeSink, a broker that can be "down" for a
while; the generator of market.ticks is the real one from the image.
"""

from __future__ import annotations

import datetime
import importlib
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

ENV = {
    "IFP_CELL": "eu",
    "IFP_REGION": "EU",
    "IFP_SERVICE": "tick-replay",
    "KAFKA_BOOTSTRAP": "kafka-eu:9092",
    "TICK_TOPIC": "ifp.eu.ticks.v1",
    "TICK_RATE_PER_SECOND": "5",
    "SEED_VALUE": "20261221",
}

# Variables Python and pytest need themselves; everything else is removed before a test.
_KEEP = ("PATH", "HOME", "LANG", "LC_ALL", "PYTHON", "PIP_", "GPG_KEY", "PYTEST_")

SEED = 20261221
START_MS = 1798103700000
BASE = datetime.datetime(2026, 12, 21, 9, 15, 0, tzinfo=datetime.timezone.utc)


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


class Clock:
    """A monotonic clock in seconds that sleep() moves; ts() is the event time it stands for."""

    def __init__(self):
        self.t = 0.0

    def __call__(self) -> float:
        return self.t

    async def sleep(self, seconds: float) -> None:
        self.t += max(0.0, seconds)

    def ts(self) -> str:
        return (BASE + datetime.timedelta(seconds=int(self.t))).strftime("%Y-%m-%dT%H:%M:%SZ")


class FakeSink:
    """The broker as the replay sees it. Down while the clock is before `down_until`."""

    def __init__(self, clock: Clock, down_until: float = 0.0):
        self.clock = clock
        self.down_until = down_until
        self.sent: list[tuple[bytes, bytes, float]] = []
        self.healthy = False
        self.health_seen: list[tuple[float, bool]] = []
        self.topic_tries = 0
        self.topic_down = 0

    async def send(self, key: bytes, value: bytes) -> None:
        from app.replay import SinkDown

        if self.clock.t < self.down_until:
            self.healthy = False
            self.health_seen.append((self.clock.t, False))
            raise SinkDown("down")
        self.healthy = True
        self.health_seen.append((self.clock.t, True))
        self.sent.append((key, value, self.clock.t))

    async def ensure_topic(self) -> None:
        from app.replay import SinkDown

        self.topic_tries += 1
        if self.topic_down:
            self.topic_down -= 1
            raise SinkDown("down")

    def close(self) -> None:
        pass


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def replay_of(clock):
    """replay_of(rate=5, limit=60, awkward=False, down_until=0, start_ms=START_MS) -> (replay, sink)."""
    fresh_app_modules()

    def make(*, rate=5, limit=60, awkward=False, down_until=0.0, start_ms=START_MS, cell="eu", region="EU"):
        from app.replay import Replay
        from app.source import tick_messages

        sink = FakeSink(clock, down_until)
        messages = tick_messages(cell, region, seed=SEED, start_ms=start_ms, clock=clock.ts)
        return Replay(sink=sink, messages=messages, rate=rate, awkward=awkward, limit=limit, sleep=clock.sleep,
                      monotonic=clock), sink

    return make


def reload_main():
    fresh_app_modules()
    return importlib.import_module("app.main")
