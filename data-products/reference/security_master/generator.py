"""Synthetic generator of reference.security_master: four venues and ninety instruments.

INS-GL-0001 to 0060 are the ordinary shares of the issuer with the same
number. INS-GL-0101 to 0130 are bonds. Each instrument is listed on one venue.
"""

from __future__ import annotations

import pathlib

from seedlib import dates, landing, world

PRODUCT = "reference.security_master"

VENUES = ("venue_id", "name", "country_code", "mic", "valid_from", "published_at")
INSTRUMENTS = (
    "instrument_id",
    "name",
    "instrument_type",
    "currency",
    "isin",
    "issuer_id",
    "venue_id",
    "valid_from",
    "published_at",
)


def generate(cell: str | None, region: str | None, seed: int, out_dir: pathlib.Path) -> None:
    """Write venues.jsonl and instruments.jsonl. A global product: cell and region are not used."""
    venues = [
        {
            "venue_id": venue_id,
            "name": name,
            "country_code": country,
            "mic": mic,
            "valid_from": dates.REFERENCE_FROM,
            "published_at": dates.REFERENCE_PUBLISHED,
        }
        for venue_id, name, country, mic in world.VENUES
    ]
    landing.write(out_dir, PRODUCT, "venues.jsonl", VENUES, venues)

    instruments = [
        {
            "instrument_id": instrument["id"],
            "name": instrument["name"],
            "instrument_type": instrument["type"],
            "currency": instrument["currency"],
            "isin": instrument["isin"],
            "issuer_id": instrument["issuer"],
            "venue_id": instrument["venue"],
            "valid_from": dates.REFERENCE_FROM,
            "published_at": dates.REFERENCE_PUBLISHED,
        }
        for instrument in world.instruments(seed)
    ]
    landing.write(out_dir, PRODUCT, "instruments.jsonl", INSTRUMENTS, instruments)
