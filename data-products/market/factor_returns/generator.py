"""Synthetic generator of market.factor_returns: daily returns of the eight stand-in risk factors."""

from __future__ import annotations

import pathlib

from seedlib import Stream, dates, landing, standin

PRODUCT = "market.factor_returns"

RETURNS = ("factor_id", "return_date", "return_pct", "published_at")

DAYS = 30


def generate(cell: str | None, region: str | None, seed: int, out_dir: pathlib.Path) -> None:
    """Write returns.jsonl. A global product: cell and region are not used."""
    days = dates.trading_days(DAYS)
    rows = []
    for code, _name in standin.RISK_FACTORS:
        rng = Stream(seed, PRODUCT, code)
        for day in days:
            rows.append(
                {
                    "factor_id": standin.factor_id(code),
                    "return_date": dates.iso(day),
                    "return_pct": landing.text(rng.scaled(-150, 150, 2), 2),
                    "published_at": dates.stamp(day, 18),
                }
            )
    landing.write(out_dir, PRODUCT, "returns.jsonl", RETURNS, rows)
