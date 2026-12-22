"""Synthetic generator of alternative.esg_scores: one ESG assessment per issuer.

Planted (docs/contracts/demo-world.md, 7.1 and 7.6): the assessment of
Northwind Energy SE has the total score 62 and is valid from 2026-11-30;
three assessments are dated far in the future (2099-12-31), as a source with
a typing error would send them. Those three fail the check "not in the
future", which lowers the quality score to 57 of 60 and rejects nothing. They
are valid only from that future date, so no build holds them, on whatever day
the stack runs.
"""

from __future__ import annotations

import datetime
import pathlib

from seedlib import Stream, dates, landing, planted, world

PRODUCT = "alternative.esg_scores"

ASSESSMENTS = (
    "assessment_id",
    "issuer_id",
    "total_score",
    "environment_score",
    "social_score",
    "governance_score",
    "assessed_on",
    "valid_from",
    "published_at",
)

# Ordinary assessments are made on a weekday from 1 July to 27 November 2026.
_FIRST_DAY = datetime.date(2026, 7, 1)
_DAY_SPAN = 149

# The three pillar scores of the planted assessment; their mean is the planted total.
_NORTHWIND_PILLARS = (58, 66, 62)

# The moment the source delivered the three assessments dated in the future.
_FUTURE_PUBLISHED = "2026-12-10T09:00:00Z"


def assessment_id(number: int) -> str:
    return f"ESG-GL-{number:04d}"


def generate(cell: str | None, region: str | None, seed: int, out_dir: pathlib.Path) -> None:
    """Write assessments.jsonl. A global product: cell and region are not used."""
    rows = []
    for issuer in world.issuers(seed):
        ident = assessment_id(issuer["number"])
        rng = Stream(seed, PRODUCT, ident)
        pillars = tuple(rng.between(25, 95) for _ in range(3))
        day = dates.next_weekday(dates.add_days(_FIRST_DAY, rng.between(0, _DAY_SPAN)))
        assessed_on, published_at = dates.iso(day), dates.stamp(day, 18)
        total = str((sum(pillars) * 2 + 3) // 6)  # the mean, rounded half up
        if ident == planted.ESG_NORTHWIND["assessment"]:
            pillars = _NORTHWIND_PILLARS
            total = planted.ESG_NORTHWIND["total_score"]
            assessed_on = planted.ESG_NORTHWIND["valid_from"]
            published_at = f"{assessed_on}T18:00:00Z"
        elif ident in planted.ESG_FUTURE:
            assessed_on = planted.ESG_FUTURE_DATE
            published_at = _FUTURE_PUBLISHED
        rows.append(
            {
                "assessment_id": ident,
                "issuer_id": issuer["id"],
                "total_score": total,
                "environment_score": str(pillars[0]),
                "social_score": str(pillars[1]),
                "governance_score": str(pillars[2]),
                "assessed_on": assessed_on,
                "valid_from": assessed_on,
                "published_at": published_at,
            }
        )
    landing.write(out_dir, PRODUCT, "assessments.jsonl", ASSESSMENTS, rows)
