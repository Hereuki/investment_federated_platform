"""The ticks to publish: the generator of market.ticks (data-products/market/ticks/generator.py) and
its helper package seedlib, baked into the image (docs/contracts/api/stream.md, 5.1 and 5.2).

    messages = tick_messages("eu", "EU", seed=20261221, start_ms=...)   # an endless iterator

The generator owns the six series, the round-robin order, the bounded walk, the sequence numbers
(start time in milliseconds plus the count of the series) and the planted bad tick (the 50th).
"""

from __future__ import annotations

import importlib.util
import os
import sys
from collections.abc import Callable, Iterator

DATA_PRODUCTS = "/app/data-products"
GENERATOR = "market/ticks/generator.py"

# The fields of a message, in the order of stream.md section 4.
FIELDS = ("schema_version", "series_id", "subject_class", "subject_id", "kind", "ts", "seq", "value", "unit",
          "walls")


class SourceProblem(Exception):
    """The generator is missing from the image."""


def load_generator(folder: str = DATA_PRODUCTS):
    lib = os.path.join(folder, "_lib")
    path = os.path.join(folder, GENERATOR)
    if not os.path.isfile(os.path.join(lib, "seedlib", "__init__.py")) or not os.path.isfile(path):
        raise SourceProblem(f"the generator of market.ticks is missing under {folder}")
    if lib not in sys.path:
        sys.path.insert(0, lib)
    spec = importlib.util.spec_from_file_location("market_ticks_generator", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def tick_messages(cell: str, region: str, *, seed: int, start_ms: int, clock: Callable[[], str] | None = None,
                  folder: str = DATA_PRODUCTS) -> Iterator[dict]:
    generator = load_generator(folder)
    if clock is None:
        return generator.messages(cell, region, seed, start_ms)
    return generator.messages(cell, region, seed, start_ms, clock=clock)


def series(cell: str, region: str, seed: int, folder: str = DATA_PRODUCTS) -> list[dict]:
    """The six series with the middle and band of each walk (for the bounds of the tests)."""
    return load_generator(folder).series(cell, region, seed)
