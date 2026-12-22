"""Synthetic generator of derived.factor_exposures: eight factor exposures per mandate portfolio.

A derived product: its declared inputs are internal.holdings,
internal.mandates, reference.security_master and market.factor_returns. Every
row sits behind the wall of the mandate whose holdings it comes from (column
mandate_id), so its wall rule is as strong as the rule of its walled inputs.

All sixteen values are planted (docs/contracts/demo-world.md, 7.3) and are
the same in both cells. Nothing is computed here: the demo needs exact values.
"""

from __future__ import annotations

import pathlib

from seedlib import landing, planted, standin

PRODUCT = "derived.factor_exposures"

EXPOSURES = (
    "exposure_id",
    "mandate_id",
    "portfolio_id",
    "factor_id",
    "exposure_value",
    "valid_from",
    "computed_at",
)

VALID_FROM = "2026-12-18"
COMPUTED_AT = "2026-12-18T06:00:00Z"


def generate(cell: str | None, region: str | None, seed: int, out_dir: pathlib.Path) -> None:
    """Write exposures.jsonl for one cell."""
    if cell not in planted.CELLS:
        raise ValueError(f"{PRODUCT} is generated per cell; got cell {cell!r}")
    known = {code for code, _name in standin.RISK_FACTORS}
    rows = []
    for number, mandate in enumerate(planted.MANDATES[cell], start=1):
        for code, value in planted.EXPOSURES[number]:
            if code not in known:
                raise ValueError(f"{code} is not a factor of the stand-in scheme")
            factor = standin.factor_id(code)
            rows.append(
                {
                    "exposure_id": f"FEX-{mandate['portfolio']}-{factor}",
                    "mandate_id": mandate["wall"],
                    "portfolio_id": mandate["portfolio"],
                    "factor_id": factor,
                    "exposure_value": value,
                    "valid_from": VALID_FROM,
                    "computed_at": COMPUTED_AT,
                }
            )
    landing.write(out_dir, PRODUCT, "exposures.jsonl", EXPOSURES, rows)
