"""Synthetic generator of internal.mandates: two mandates, their portfolios and their restrictions.

Every row sits behind its mandate's wall (column mandate_id). The objective of
a mandate holds the text marker of its wall, and the value of its portfolio
is the number marker (docs/contracts/demo-world.md, 7.3). A marker appears
nowhere else.
"""

from __future__ import annotations

import pathlib

from seedlib import landing, planted

PRODUCT = "internal.mandates"

MANDATES = (
    "mandate_entity_id",
    "mandate_id",
    "name",
    "objective",
    "currency",
    "client_id",
    "portfolio_id",
    "portfolio_name",
    "nav_amount",
    "benchmark_id",
    "regulation_id",
    "valid_from",
    "reported_at",
)
RESTRICTIONS = (
    "restriction_id",
    "mandate_id",
    "mandate_entity_id",
    "restriction_text",
    "restriction_type",
    "limit_pct",
    "valid_from",
    "reported_at",
)
RESTRICTION_SECTORS = ("restriction_id", "mandate_id", "sector_id", "valid_from", "reported_at")

VALID_FROM = "2025-07-01"
REPORTED_AT = "2025-07-01T09:00:00Z"


def restriction_id(mandate: dict, number: int) -> str:
    """RST-<R>-M00n-NN, from the portfolio id PRT-<R>-M00n."""
    return f"RST-{mandate['portfolio'][4:]}-{number:02d}"


def generate(cell: str | None, region: str | None, seed: int, out_dir: pathlib.Path) -> None:
    """Write mandates.jsonl, restrictions.jsonl and restriction_sectors.jsonl for one cell."""
    if cell not in planted.CELLS:
        raise ValueError(f"{PRODUCT} is generated per cell; got cell {cell!r}")
    times = {"valid_from": VALID_FROM, "reported_at": REPORTED_AT}
    mandates, restrictions, sectors = [], [], []
    for mandate in planted.MANDATES[cell]:
        mandates.append(
            {
                "mandate_entity_id": mandate["mandate"],
                "mandate_id": mandate["wall"],
                "name": mandate["name"],
                "objective": mandate["objective"],
                "currency": mandate["currency"],
                "client_id": mandate["client"],
                "portfolio_id": mandate["portfolio"],
                "portfolio_name": f"{mandate['name']} portfolio",
                "nav_amount": mandate["nav_amount"],
                "benchmark_id": mandate["benchmark"],
                "regulation_id": mandate["regulation"],
                **times,
            }
        )
        exclusion, limit = restriction_id(mandate, 1), restriction_id(mandate, 2)
        restrictions.append(
            {
                "restriction_id": exclusion,
                "mandate_id": mandate["wall"],
                "mandate_entity_id": mandate["mandate"],
                "restriction_text": mandate["exclusion_text"],
                "restriction_type": "sector_exclusion",
                "limit_pct": None,
                **times,
            }
        )
        restrictions.append(
            {
                "restriction_id": limit,
                "mandate_id": mandate["wall"],
                "mandate_entity_id": mandate["mandate"],
                "restriction_text": mandate["limit_text"],
                "restriction_type": "issuer_limit",
                "limit_pct": mandate["issuer_limit"],
                **times,
            }
        )
        sectors.append(
            {
                "restriction_id": exclusion,
                "mandate_id": mandate["wall"],
                "sector_id": mandate["excluded_sector"],
                **times,
            }
        )
    landing.write(out_dir, PRODUCT, "mandates.jsonl", MANDATES, mandates)
    landing.write(out_dir, PRODUCT, "restrictions.jsonl", RESTRICTIONS, restrictions)
    landing.write(out_dir, PRODUCT, "restriction_sectors.jsonl", RESTRICTION_SECTORS, sectors)
