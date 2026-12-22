"""Synthetic generator of reference.sector_classification.

The forty nodes of the invented stand-in sector hierarchy, the parent of each
node below level 1, and the dated sector of every issuer. Five issuers moved
to another node on one day: each of them has two rows, and the old one is
closed on the day the new one starts.
"""

from __future__ import annotations

import pathlib

from seedlib import dates, landing, standin, world

PRODUCT = "reference.sector_classification"

SECTOR_NODES = ("sector_id", "code", "name", "hierarchy_level", "valid_from", "published_at")
SECTOR_HIERARCHY = ("sector_id", "parent_sector_id", "valid_from", "published_at")
ISSUER_SECTORS = ("issuer_id", "sector_id", "valid_from", "valid_to", "published_at")


def generate(cell: str | None, region: str | None, seed: int, out_dir: pathlib.Path) -> None:
    """Write the three landing files. A global product: cell and region are not used."""
    nodes = [
        {
            "sector_id": standin.sector_id(node["code"]),
            "code": node["code"],
            "name": node["name"],
            "hierarchy_level": node["level"],
            "valid_from": dates.REFERENCE_FROM,
            "published_at": dates.REFERENCE_PUBLISHED,
        }
        for node in standin.SECTOR_NODES
    ]
    landing.write(out_dir, PRODUCT, "sector_nodes.jsonl", SECTOR_NODES, nodes)

    hierarchy = [
        {
            "sector_id": standin.sector_id(node["code"]),
            "parent_sector_id": standin.sector_id(node["parent"]),
            "valid_from": dates.REFERENCE_FROM,
            "published_at": dates.REFERENCE_PUBLISHED,
        }
        for node in standin.SECTOR_NODES
        if node["parent"] is not None
    ]
    landing.write(out_dir, PRODUCT, "sector_hierarchy.jsonl", SECTOR_HIERARCHY, hierarchy)

    move_day = world.SECTOR_MOVE_DAY
    move_published = f"{move_day}T09:00:00Z"
    memberships = []
    for issuer in world.issuers(seed):
        if issuer["previous_sector"] is None:
            memberships.append(
                {
                    "issuer_id": issuer["id"],
                    "sector_id": standin.sector_id(issuer["sector"]),
                    "valid_from": dates.REFERENCE_FROM,
                    "valid_to": None,
                    "published_at": dates.REFERENCE_PUBLISHED,
                }
            )
            continue
        # The source told us about the move on the day of the move: it closed
        # the old membership and opened the new one.
        memberships.append(
            {
                "issuer_id": issuer["id"],
                "sector_id": standin.sector_id(issuer["previous_sector"]),
                "valid_from": dates.REFERENCE_FROM,
                "valid_to": move_day,
                "published_at": move_published,
            }
        )
        memberships.append(
            {
                "issuer_id": issuer["id"],
                "sector_id": standin.sector_id(issuer["sector"]),
                "valid_from": move_day,
                "valid_to": None,
                "published_at": move_published,
            }
        )
    landing.write(out_dir, PRODUCT, "issuer_sectors.jsonl", ISSUER_SECTORS, memberships)
