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

The twenty holdings are a part of a portfolio: the rest of its value is in
assets the demo does not list. Their weights add up to between 30.0 and 65.0
percent, not to 100.

Quantity, price, portfolio value and weight fit each other:

    quantity = weight / 100 x portfolio value / value of one unit

rounded half up, and at least 1. The value of one unit is the close of the
demo date in the currency of the portfolio, through the fixed demo rates of
seedlib.planted. One unit is one share, or 100 of face value of a bond. The
division is exact and rounded once. The planted quantities (457 and 182)
come out of the same rule; the generator stops when they do not. Every
quantity is sized with the close and the rates of the demo date, whatever
the date of the holding row: the demo has one price date for this rule.

The four rows that ingestion must reject keep their planted values; they
never become holdings.
"""

from __future__ import annotations

import pathlib
from decimal import Decimal
from fractions import Fraction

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


def unit_value(seed: int, instrument: str, portfolio_currency: str) -> Fraction:
    """The value of one unit of an instrument on the demo date, in the currency of a portfolio.

    One unit is one share. For a bond it is 100 of face value in the bond's
    currency: its close is a percent of the face value, so the close is the
    value of that unit. The result is an exact fraction; nothing is rounded.
    """
    close = Fraction(world.last_close(seed, instrument))
    currency = world.instrument(seed, instrument)["currency"]
    usd_per_eur = Fraction(Decimal(planted.USD_PER_EUR))
    if currency == "USD":
        in_eur = close / usd_per_eur
    else:
        in_eur = close * Fraction(Decimal(planted.EUR_VALUE_OF_ONE[currency]))
    if portfolio_currency == "EUR":
        return in_eur
    if portfolio_currency == "USD":
        return in_eur * usd_per_eur
    raise ValueError(f"no demo rate for a portfolio in {portfolio_currency}")


def quantity_for(seed: int, instrument: str, weight: Decimal, nav: Decimal, portfolio_currency: str) -> int:
    """weight / 100 x portfolio value / value of one unit, rounded half up, at least 1."""
    if not isinstance(weight, Decimal) or not isinstance(nav, Decimal):
        raise TypeError("give the weight and the portfolio value as Decimal; a float would lose digits")
    exact = Fraction(weight) / 100 * Fraction(nav) / unit_value(seed, instrument, portfolio_currency)
    if exact <= 0:
        raise ValueError(f"{instrument}: weight and portfolio value must be above zero")
    # Half up, in whole numbers: the only rounding of the rule.
    rounded = (2 * exact.numerator + exact.denominator) // (2 * exact.denominator)
    return max(rounded, 1)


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
    band_limit = Decimal(planted.BAND_LIMIT)
    lowest_sum, highest_sum = (Decimal(text) for text in planted.WEIGHT_SUM_RANGE)
    rows = []
    for number, mandate in enumerate(planted.MANDATES[cell], start=1):
        rng = Stream(seed, PRODUCT, cell, mandate["wall"])
        portfolio = mandate["portfolio"]
        nav = Decimal(mandate["nav_amount"])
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
        # (instrument, weight); the planted positions first.
        positions = [(instrument, Decimal(weight)) for instrument, _quantity, weight in fixed]
        large_fixed = sum(1 for _instrument, weight in positions if weight >= band_limit)
        large_left = planted.LARGE_HOLDINGS[number] - large_fixed
        for index, instrument in enumerate(picks):
            # The first picks are the large ones: 3.0 to 5.0. The others: 0.5 to 2.9.
            positions.append((instrument, rng.scaled(30, 50, 1) if index < large_left else rng.scaled(5, 29, 1)))
        total = sum(weight for _instrument, weight in positions)
        if not lowest_sum <= total <= highest_sum:
            raise RuntimeError(f"{portfolio}: the weights add up to {total}, outside {planted.WEIGHT_SUM_RANGE}")
        planted_quantity = {instrument: quantity for instrument, quantity, _weight in fixed}
        for instrument, weight in positions:
            quantity = quantity_for(seed, instrument, weight, nav, mandate["currency"])
            if planted_quantity.get(instrument, quantity) != quantity:
                raise RuntimeError(
                    f"{portfolio}/{instrument}: the rule gives the quantity {quantity}, "
                    f"the demo world plants {planted_quantity[instrument]}"
                )
            rows.append(
                {
                    "holding_id": holding_id(portfolio, instrument),
                    "mandate_id": mandate["wall"],
                    "portfolio_id": portfolio,
                    "instrument_id": instrument,
                    "quantity": quantity,
                    "weight_pct": landing.text(weight, 1),
                    **times,
                }
            )
    rows.sort(key=lambda row: row["holding_id"])
    for bad in planted.rejected_holdings(cell):
        rows.append({key: bad[key] for key in HOLDINGS if key in bad} | times)
    landing.write(out_dir, PRODUCT, "holdings.jsonl", HOLDINGS, rows)
