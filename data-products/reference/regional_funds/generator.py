"""Synthetic generator of reference.regional_funds: the three funds of the cell's region.

Case P3 of docs/contracts/demo-world.md, 7.4. The rows are resident in the
cell's region and sit behind no wall. The registration number of each fund is
the residency marker: it must never appear in the other cell.
"""

from __future__ import annotations

import pathlib

from seedlib import dates, landing, planted, world

PRODUCT = "reference.regional_funds"

FUNDS = (
    "fund_id",
    "name",
    "registration_number",
    "currency",
    "portfolio_id",
    "portfolio_name",
    "domicile_id",
    "regulation_id",
    "valid_from",
    "published_at",
)


def generate(cell: str | None, region: str | None, seed: int, out_dir: pathlib.Path) -> None:
    """Write funds.jsonl for one cell."""
    if cell not in planted.CELLS:
        raise ValueError(f"{PRODUCT} is generated per cell; got cell {cell!r}")
    rows = [
        {
            "fund_id": fund_id,
            "name": name,
            "registration_number": marker,
            "currency": currency,
            "portfolio_id": world.fund_portfolio_id(fund_id),
            "portfolio_name": f"{name} portfolio",
            "domicile_id": domicile,
            "regulation_id": regulation,
            "valid_from": dates.REFERENCE_FROM,
            "published_at": dates.REFERENCE_PUBLISHED,
        }
        for fund_id, name, marker, domicile, regulation, currency in planted.REGIONAL_FUNDS[cell]
    ]
    landing.write(out_dir, PRODUCT, "funds.jsonl", FUNDS, rows)
