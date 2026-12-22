"""Synthetic generator of reference.risk_factors: the eight invented stand-in risk factors."""

from __future__ import annotations

import pathlib

from seedlib import dates, landing, standin

PRODUCT = "reference.risk_factors"

RISK_FACTORS = ("factor_id", "code", "name", "valid_from", "published_at")


def generate(cell: str | None, region: str | None, seed: int, out_dir: pathlib.Path) -> None:
    """Write risk_factors.jsonl. A global product: cell and region are not used."""
    rows = [
        {
            "factor_id": standin.factor_id(code),
            "code": code,
            "name": name,
            "valid_from": dates.REFERENCE_FROM,
            "published_at": dates.REFERENCE_PUBLISHED,
        }
        for code, name in standin.RISK_FACTORS
    ]
    landing.write(out_dir, PRODUCT, "risk_factors.jsonl", RISK_FACTORS, rows)
