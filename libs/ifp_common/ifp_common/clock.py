"""The clock every service uses (tokens.md, section 8.3).

Code never calls datetime.now() itself. It calls now(), so that tests can freeze the time.
"""

from __future__ import annotations

import contextlib
import datetime
from collections.abc import Iterator

_frozen: datetime.datetime | None = None


def now() -> datetime.datetime:
    """The current time, timezone-aware, in UTC. Returns the frozen time while frozen."""
    if _frozen is not None:
        return _frozen
    return datetime.datetime.now(datetime.timezone.utc)


def ts(dt: datetime.datetime) -> str:
    """A time as the contracts write it: UTC, whole seconds, "2026-12-21T09:15:02Z"."""
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("ts() needs a timezone-aware time")
    return dt.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def freeze(dt: datetime.datetime) -> None:
    """Tests only: make now() return dt until unfreeze() is called."""
    global _frozen
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("freeze() needs a timezone-aware time")
    _frozen = dt.astimezone(datetime.timezone.utc)


def unfreeze() -> None:
    """Tests only: let the clock run again."""
    global _frozen
    _frozen = None


@contextlib.contextmanager
def frozen(dt: datetime.datetime) -> Iterator[None]:
    """Tests only: freeze the clock inside a "with" block."""
    freeze(dt)
    try:
        yield
    finally:
        unfreeze()
