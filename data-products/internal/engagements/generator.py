"""Synthetic generator of internal.engagements: six stewardship engagements of a cell.

The rows are resident in the cell's region and sit behind no wall, by the
named approval in product.yaml. The source does not say when a row became
available, so there is no availability column.

What an engagement is about is plain text in its summary. The stand-in ESG
framework (ontology/taxonomies/esg-standin.ttl) is not used: no data product
of the demo world loads its topics, so there is nothing to link to.
"""

from __future__ import annotations

import datetime
import pathlib

from seedlib import Stream, dates, landing, planted, world

PRODUCT = "internal.engagements"

ENGAGEMENTS = ("engagement_id", "issuer_id", "summary", "engagement_status", "engagement_date", "valid_from")

COUNT = 6

_TOPICS = (
    "board independence",
    "emissions reporting",
    "labour standards at suppliers",
    "executive pay",
    "water use",
    "data privacy",
    "lobbying disclosure",
    "workplace safety",
)

# An engagement starts on a weekday from 5 January to 2 November 2026.
_FIRST_DAY = datetime.date(2026, 1, 5)
_DAY_SPAN = 300


def generate(cell: str | None, region: str | None, seed: int, out_dir: pathlib.Path) -> None:
    """Write engagements.jsonl for one cell."""
    if cell not in planted.CELLS or planted.CELLS[cell] != region:
        raise ValueError(f"{PRODUCT} is generated per cell; got cell {cell!r}, region {region!r}")
    rng = Stream(seed, PRODUCT, cell)
    free = [issuer for issuer in world.issuers(seed) if issuer["id"] not in planted.ISSUERS]
    rows = []
    for number, (issuer, topic) in enumerate(zip(rng.sample(free, COUNT), rng.sample(_TOPICS, COUNT)), start=1):
        day = dates.iso(dates.next_weekday(dates.add_days(_FIRST_DAY, rng.between(0, _DAY_SPAN))))
        rows.append(
            {
                "engagement_id": f"ENG-{region}-{number:04d}",
                "issuer_id": issuer["id"],
                "summary": f"Dialogue with {issuer['name']} on {topic}.",
                "engagement_status": rng.choice(("open", "open", "closed")),
                "engagement_date": day,
                "valid_from": day,
            }
        )
    landing.write(out_dir, PRODUCT, "engagements.jsonl", ENGAGEMENTS, rows)
