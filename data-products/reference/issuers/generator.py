"""Synthetic generator of reference.issuers: the sixty invented issuers."""

from __future__ import annotations

import pathlib

from seedlib import dates, landing, world

PRODUCT = "reference.issuers"

ISSUERS = ("issuer_id", "name", "country_code", "lei", "valid_from", "published_at")


def generate(cell: str | None, region: str | None, seed: int, out_dir: pathlib.Path) -> None:
    """Write issuers.jsonl. A global product: cell and region are not used."""
    rows = [
        {
            "issuer_id": issuer["id"],
            "name": issuer["name"],
            "country_code": issuer["country"],
            "lei": issuer["lei"],
            "valid_from": dates.REFERENCE_FROM,
            "published_at": dates.REFERENCE_PUBLISHED,
        }
        for issuer in world.issuers(seed)
    ]
    landing.write(out_dir, PRODUCT, "issuers.jsonl", ISSUERS, rows)
