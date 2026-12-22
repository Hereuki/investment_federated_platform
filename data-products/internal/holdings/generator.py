"""Synthetic generator of internal.holdings: twenty holdings per mandate portfolio.

Planted (docs/contracts/demo-world.md, 7.3 and 7.5):

- The first portfolio holds INS-GL-0001 and INS-GL-0042 with fixed quantity
  and weight, and never INS-GL-0003. The second never holds INS-GL-0001 or
  INS-GL-0042.
- Weight bands: the first portfolio has 3 holdings with a weight of 3.0 or
  more and 17 below; the second has 6 and 14. No weight is above 5.0.
- Four more rows must be rejected by ingestion, each for one reason:
  no wall, an unknown wall, a negative weight, an unknown instrument. They
  are the last four lines of holdings.jsonl.

A generated holding respects the mandate's restrictions: no instrument of an
issuer in the excluded sector.

The twenty weights of a portfolio do not add up to 100 percent, and they
cannot: none may be above 5.0 and most must be below 3.0. The rows are a part
of the portfolio. A quantity is drawn on its own; it does not follow from the
weight, the price and the portfolio value (the planted rows do not either).
"""

from __future__ import annotations

import pathlib
from decimal import Decimal

from seedlib import Stream, landing, planted, world

PRODUCT = "internal.holdings"

HOLDINGS = (
    "holding_id",
    "mandate_id",
    "portfolio_id",
    "instrument_id",
    "quantity",
    "weight_pct",
    "valid_from",
    "reported_at",
)

VALID_FROM = "2026-09-30"
REPORTED_AT = "2026-09-30T18:00:00Z"


def holding_id(portfolio: str, instrument: str) -> str:
    return f"HLD-{portfolio}-{instrument}"


def _allowed(seed: int, pool, mandate: dict, never: set[str]) -> list[str]:
    excluded_sector = mandate["excluded_sector"].removeprefix("SEC-")
    return [
        row["id"]
        for row in pool
        if row["id"] not in never and world.sector_of_instrument(seed, row["id"]) != excluded_sector
    ]


def generate(cell: str | None, region: str | None, seed: int, out_dir: pathlib.Path) -> None:
    """Write holdings.jsonl for one cell."""
    if cell not in planted.CELLS:
        raise ValueError(f"{PRODUCT} is generated per cell; got cell {cell!r}")
    times = {"valid_from": VALID_FROM, "reported_at": REPORTED_AT}
    rows = []
    for number, mandate in enumerate(planted.MANDATES[cell], start=1):
        rng = Stream(seed, PRODUCT, cell, mandate["wall"])
        portfolio = mandate["portfolio"]
        if number == 1:
            fixed = list(planted.MANDATE_1_HOLDINGS)
            never = set(planted.MANDATE_1_NEVER) | set(planted.REJECT_INSTRUMENTS) | {row[0] for row in fixed}
            picks = rng.sample(_allowed(seed, world.shares(seed), mandate, never), planted.HOLDINGS_PER_MANDATE - len(fixed))
        else:
            fixed = []
            never = set(planted.MANDATE_2_NEVER) | set(planted.REJECT_INSTRUMENTS)
            half = planted.HOLDINGS_PER_MANDATE // 2
            picks = rng.sample(_allowed(seed, world.shares(seed), mandate, never), half)
            picks += rng.sample(_allowed(seed, world.bonds(seed), mandate, never), planted.HOLDINGS_PER_MANDATE - half)
        for instrument, quantity, weight in fixed:
            rows.append(
                {
                    "holding_id": holding_id(portfolio, instrument),
                    "mandate_id": mandate["wall"],
                    "portfolio_id": portfolio,
                    "instrument_id": instrument,
                    "quantity": quantity,
                    "weight_pct": weight,
                    **times,
                }
            )
        band_limit = Decimal(planted.BAND_LIMIT)
        large_fixed = sum(1 for _instrument, _quantity, weight in fixed if Decimal(weight) >= band_limit)
        large_left = planted.LARGE_HOLDINGS[number] - large_fixed
        for index, instrument in enumerate(picks):
            # The first picks are the large ones: 3.0 to 5.0. The others: 0.5 to 2.9.
            weight = rng.scaled(30, 50, 1) if index < large_left else rng.scaled(5, 29, 1)
            rows.append(
                {
                    "holding_id": holding_id(portfolio, instrument),
                    "mandate_id": mandate["wall"],
                    "portfolio_id": portfolio,
                    "instrument_id": instrument,
                    "quantity": rng.between(2, 60) * 500,
                    "weight_pct": landing.text(weight, 1),
                    **times,
                }
            )
    rows.sort(key=lambda row: row["holding_id"])
    for bad in planted.rejected_holdings(cell):
        rows.append({key: bad[key] for key in HOLDINGS if key in bad} | times)
    landing.write(out_dir, PRODUCT, "holdings.jsonl", HOLDINGS, rows)
