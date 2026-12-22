"""Synthetic generator of internal.deal_events: the two deal events of a cell.

Inside information: every row sits behind the wall of the cell's restricted
list (column restricted_list_id). The first deal event carries the text
marker of that wall in its headline and the number marker as its indicative
value (docs/contracts/demo-world.md, 7.3). The second one carries no marker.
"""

from __future__ import annotations

import pathlib

from seedlib import landing, planted, world

PRODUCT = "internal.deal_events"

DEAL_EVENTS = (
    "deal_id",
    "restricted_list_id",
    "issuer_id",
    "headline",
    "deal_status",
    "indicative_value",
    "currency",
    "valid_from",
    "reported_at",
)

VALID_FROM = "2026-12-01"
REPORTED_AT = "2026-12-01T09:00:00Z"

# The second deal event of each cell: a made-up project name and a size that
# is no marker.
_SECOND = {
    "eu": ("Project Kestrel", "412500.00"),
    "us": ("Project Osprey", "538750.00"),
}


def generate(cell: str | None, region: str | None, seed: int, out_dir: pathlib.Path) -> None:
    """Write deal_events.jsonl for one cell."""
    if cell not in planted.CELLS:
        raise ValueError(f"{PRODUCT} is generated per cell; got cell {cell!r}")
    deals = planted.DEALS[cell]
    first, second = deals["first"], deals["second"]
    project, size = _SECOND[cell]
    target_name = world.issuer(seed, second["target"])["name"]
    common = {
        "restricted_list_id": deals["wall"],
        "currency": deals["currency"],
        "valid_from": VALID_FROM,
        "reported_at": REPORTED_AT,
    }
    rows = [
        {
            "deal_id": first["deal"],
            "issuer_id": first["target"],
            "headline": first["headline"],
            "deal_status": first["status"],
            "indicative_value": first["indicative_value"],
            **common,
        },
        {
            "deal_id": second["deal"],
            "issuer_id": second["target"],
            "headline": f"{project}: possible merger involving {target_name}",
            "deal_status": second["status"],
            "indicative_value": size,
            **common,
        },
    ]
    landing.write(out_dir, PRODUCT, "deal_events.jsonl", DEAL_EVENTS, rows)
