"""Synthetic generator of market.macro_series: twelve monthly values of the eight stand-in macro indicators.

The months are December 2025 to November 2026. A value is dated on the last
day of its month and is made available fifteen days later, or on the Monday
after when that day is a Saturday or a Sunday.
"""

from __future__ import annotations

import pathlib
from decimal import Decimal

from seedlib import Stream, dates, landing, standin

PRODUCT = "market.macro_series"

OBSERVATIONS = ("indicator_id", "period_end", "value", "unit", "published_at")

MONTHS = 12
PUBLISHED_AFTER_DAYS = 15

# Where a series starts and how far it may move in a month, in hundredths.
_START = {"pct": (150, 600), "index": (9000, 11000)}
_STEP = {"pct": 25, "index": 150}


def generate(cell: str | None, region: str | None, seed: int, out_dir: pathlib.Path) -> None:
    """Write observations.jsonl. A global product: cell and region are not used."""
    month_ends = dates.month_ends(MONTHS)
    rows = []
    for code, _name, unit in standin.MACRO_INDICATORS:
        rng = Stream(seed, PRODUCT, code)
        low, high = _START[unit]
        level = rng.between(low, high)
        for period_end in month_ends:
            rows.append(
                {
                    "indicator_id": standin.indicator_id(code),
                    "period_end": dates.iso(period_end),
                    "value": landing.text(Decimal(level).scaleb(-2), 2),
                    "unit": unit,
                    "published_at": dates.stamp(dates.next_weekday(dates.add_days(period_end, PUBLISHED_AFTER_DAYS)), 9),
                }
            )
            level = max(10, level + rng.between(-_STEP[unit], _STEP[unit]))
    landing.write(out_dir, PRODUCT, "observations.jsonl", OBSERVATIONS, rows)
