"""Synthetic generator of alternative.macro_linkages.

The eight indicators of the invented stand-in macro list, and for every issuer
one link to the indicator its business moves with most, with a strength.
"""

from __future__ import annotations

import pathlib

from seedlib import Stream, dates, landing, standin, world

PRODUCT = "alternative.macro_linkages"

INDICATORS = ("indicator_id", "code", "name", "unit", "valid_from", "published_at")
SENSITIVITIES = ("issuer_id", "indicator_id", "sensitivity_beta", "valid_from", "published_at")


def generate(cell: str | None, region: str | None, seed: int, out_dir: pathlib.Path) -> None:
    """Write indicators.jsonl and sensitivities.jsonl. A global product: cell and region are not used."""
    times = {"valid_from": dates.REFERENCE_FROM, "published_at": dates.REFERENCE_PUBLISHED}

    indicators = [
        {"indicator_id": standin.indicator_id(code), "code": code, "name": name, "unit": unit, **times}
        for code, name, unit in standin.MACRO_INDICATORS
    ]
    landing.write(out_dir, PRODUCT, "indicators.jsonl", INDICATORS, indicators)

    rng = Stream(seed, PRODUCT)
    codes = [code for code, _name, _unit in standin.MACRO_INDICATORS]
    sensitivities = [
        {
            "issuer_id": issuer["id"],
            "indicator_id": standin.indicator_id(rng.choice(codes)),
            "sensitivity_beta": landing.text(rng.scaled(-150, 150, 2), 2),
            **times,
        }
        for issuer in world.issuers(seed)
    ]
    landing.write(out_dir, PRODUCT, "sensitivities.jsonl", SENSITIVITIES, sensitivities)
