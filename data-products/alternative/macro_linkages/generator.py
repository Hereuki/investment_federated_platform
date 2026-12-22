"""Synthetic generator of alternative.macro_linkages.

The eight indicators of the invented stand-in macro list, and for every issuer
one link to the indicator its business moves with most, with a strength.

Planted (docs/contracts/demo-world.md, 7.1): Northwind Energy SE has exactly
one sensitivity, to the Stand-in Energy Price Index, with the strength 0.75.
"""

from __future__ import annotations

import pathlib

from seedlib import Stream, dates, landing, planted, standin, world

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
    planted_issuer, planted_indicator, planted_beta = planted.MACRO_SENSITIVITY
    if planted_indicator not in {row["indicator_id"] for row in indicators}:
        raise ValueError(f"{planted_indicator} is not an indicator of the stand-in list")
    sensitivities = []
    for issuer in world.issuers(seed):
        # The two numbers are drawn for every issuer, so that a planted row
        # changes no other row.
        indicator = standin.indicator_id(rng.choice(codes))
        beta = landing.text(rng.scaled(-150, 150, 2), 2)
        if issuer["id"] == planted_issuer:
            indicator, beta = planted_indicator, planted_beta
        sensitivities.append({"issuer_id": issuer["id"], "indicator_id": indicator, "sensitivity_beta": beta, **times})
    if [row["issuer_id"] for row in sensitivities].count(planted_issuer) != 1:
        raise RuntimeError(f"{planted_issuer} must have exactly one sensitivity")
    landing.write(out_dir, PRODUCT, "sensitivities.jsonl", SENSITIVITIES, sensitivities)
