"""Repeatable numbers for the generators.

A stream gives the same numbers for the same seed and names, on every machine
and every Python version. It does not use the module "random", whose methods
may change between Python versions. Each number comes from a SHA-256 hash of
the seed, the names and a counter.
"""

from __future__ import annotations

import hashlib
from decimal import Decimal

_SPAN = 1 << 64


class Stream:
    """One repeatable stream. Give it the seed and one or more names."""

    def __init__(self, seed: int, *names: str):
        if not isinstance(seed, int) or isinstance(seed, bool):
            raise TypeError("the seed must be a whole number")
        self._key = "|".join([str(seed), *names]).encode("utf-8")
        self._counter = 0

    def _next(self) -> int:
        block = hashlib.sha256(self._key + b"#" + str(self._counter).encode("ascii")).digest()
        self._counter += 1
        return int.from_bytes(block[:8], "big")

    def below(self, count: int) -> int:
        """A whole number from 0 to count - 1, each equally likely."""
        if count < 1:
            raise ValueError("count must be 1 or more")
        limit = _SPAN - (_SPAN % count)
        while True:
            value = self._next()
            if value < limit:
                return value % count

    def between(self, low: int, high: int) -> int:
        """A whole number from low to high, both included."""
        if high < low:
            raise ValueError("high is below low")
        return low + self.below(high - low + 1)

    def scaled(self, low: int, high: int, places: int) -> Decimal:
        """A decimal: a whole number from low to high, moved by `places` decimal places.

        scaled(5, 29, 1) gives a value from 0.5 to 2.9.
        """
        return Decimal(self.between(low, high)).scaleb(-places)

    def choice(self, items):
        items = list(items)
        return items[self.below(len(items))]

    def shuffled(self, items) -> list:
        """A new list with the items in a repeatable mixed order."""
        out = list(items)
        for index in range(len(out) - 1, 0, -1):
            other = self.below(index + 1)
            out[index], out[other] = out[other], out[index]
        return out

    def sample(self, items, count: int) -> list:
        """`count` different items, in a repeatable order."""
        out = self.shuffled(items)
        if count > len(out):
            raise ValueError("not enough items")
        return out[:count]
