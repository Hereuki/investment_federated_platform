"""Synthetic generator of market.eod_prices: closing prices of ninety instruments on thirty trading days.

The last day is the demo date. The last price of each instrument is its last
close (seedlib.world.last_close); three of them are planted. Earlier prices
are a walk backwards from it, so the planted values stay exact. A price has
two decimals; a share quoted in whole units (seedlib.world.price_step) ends
in .00.
"""

from __future__ import annotations

import pathlib
from decimal import ROUND_HALF_EVEN, Decimal

from seedlib import Stream, dates, landing, world

PRODUCT = "market.eod_prices"

PRICES = ("instrument_id", "price_date", "close", "currency", "published_at")

DAYS = 30


def closes(seed: int, instrument_id: str, days: int = DAYS) -> list[Decimal]:
    """The closing prices of one instrument, oldest first. The last one is its last close."""
    rng = Stream(seed, PRODUCT, instrument_id)
    smallest = world.price_step(seed, instrument_id)
    prices = [world.last_close(seed, instrument_id)]
    for _ in range(days - 1):
        step = rng.scaled(-200, 200, 4)  # at most 2 percent a day
        earlier = (prices[0] / (1 + step)).quantize(smallest, rounding=ROUND_HALF_EVEN)
        prices.insert(0, max(earlier, smallest))
    return prices


def generate(cell: str | None, region: str | None, seed: int, out_dir: pathlib.Path) -> None:
    """Write prices.jsonl. A global product: cell and region are not used."""
    days = dates.trading_days(DAYS)
    rows = []
    for instrument in world.instruments(seed):
        for day, close in zip(days, closes(seed, instrument["id"])):
            rows.append(
                {
                    "instrument_id": instrument["id"],
                    "price_date": dates.iso(day),
                    "close": landing.text(close, 2),
                    "currency": instrument["currency"],
                    "published_at": dates.stamp(day, 18),
                }
            )
    landing.write(out_dir, PRODUCT, "prices.jsonl", PRICES, rows)
