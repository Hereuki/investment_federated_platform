"""Synthetic generator of derived.factor_exposures: eight factor exposures per mandate portfolio.

A derived product: its declared inputs are internal.holdings,
internal.mandates, reference.security_master and market.factor_returns. Every
row sits behind the wall of the mandate whose holdings it comes from (column
mandate_id), so its wall rule is as strong as the rule of its walled inputs.

Every exposure has two dated versions (docs/contracts/demo-world.md, 7.3):
the value of 11 December 2026, and the value of the demo date, 18 December.
The later version also carries the earlier value and the change over the
week. A standing build holds the later version only, so the slice question
("which factor exposures moved most this week") reads the change as a value
of its own.

All values are planted and are the same in both cells. Only the change is
computed: the value of 18 December minus the value of 11 December, in exact
decimal arithmetic, written with two decimals.
"""

from __future__ import annotations

import pathlib
from decimal import Decimal

from seedlib import landing, planted, standin

PRODUCT = "derived.factor_exposures"

EXPOSURES = (
    "exposure_id",
    "mandate_id",
    "portfolio_id",
    "factor_id",
    "exposure_value",
    "previous_exposure_value",
    "weekly_change",
    "valid_from",
    "computed_at",
)

# The number of decimals of the three values (ifp:scale of the properties).
PLACES = 2


def two_places(value: str) -> str:
    """A planted value in its written form: exactly two decimals, no minus sign on a zero."""
    number = Decimal(value)
    if number.as_tuple().exponent != -PLACES:
        raise ValueError(f"{value} is not written with {PLACES} decimals")
    return landing.text(number, PLACES)


def weekly_change(earlier: str, later: str) -> str:
    """The later value minus the earlier one, with two decimals. A zero has no minus sign."""
    change = Decimal(later) - Decimal(earlier)
    return landing.text(change + 0, PLACES)


def generate(cell: str | None, region: str | None, seed: int, out_dir: pathlib.Path) -> None:
    """Write exposures.jsonl for one cell: the 16 lines of 11 December, then the 16 of 18 December."""
    if cell not in planted.CELLS:
        raise ValueError(f"{PRODUCT} is generated per cell; got cell {cell!r}")
    known = {code for code, _name in standin.RISK_FACTORS}
    week_before, demo_date = [], []
    for number, mandate in enumerate(planted.MANDATES[cell], start=1):
        codes = [code for code, _earlier, _later in planted.EXPOSURES[number]]
        if sorted(codes) != sorted(known):
            raise ValueError(f"mandate {number}: the exposures must name each factor of the stand-in scheme once")
        for code, earlier, later in planted.EXPOSURES[number]:
            factor = standin.factor_id(code)
            common = {
                "exposure_id": f"FEX-{mandate['portfolio']}-{factor}",
                "mandate_id": mandate["wall"],
                "portfolio_id": mandate["portfolio"],
                "factor_id": factor,
            }
            valid_from, computed_at = planted.EXPOSURE_WEEK_BEFORE
            week_before.append(
                {
                    **common,
                    "exposure_value": two_places(earlier),
                    "previous_exposure_value": None,
                    "weekly_change": None,
                    "valid_from": valid_from,
                    "computed_at": computed_at,
                }
            )
            valid_from, computed_at = planted.EXPOSURE_DEMO_DATE
            demo_date.append(
                {
                    **common,
                    "exposure_value": two_places(later),
                    "previous_exposure_value": two_places(earlier),
                    "weekly_change": weekly_change(earlier, later),
                    "valid_from": valid_from,
                    "computed_at": computed_at,
                }
            )
    landing.write(out_dir, PRODUCT, "exposures.jsonl", EXPOSURES, week_before + demo_date)
