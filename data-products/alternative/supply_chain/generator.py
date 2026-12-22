"""Synthetic generator of alternative.supply_chain: 120 supplier links and 100 peer links.

Planted (docs/contracts/demo-world.md, 7.1): Halcyon Robotics AG has exactly
two suppliers, and Northwind Energy SE has exactly two peers. The six issuers
of those planted links take part in no generated link.

A peer link is written both ways: when A is a peer of B, B is a peer of A.
So each of the two peers of Northwind Energy SE has one link, back to it. A
supplier link runs from the supplier to the customer.
"""

from __future__ import annotations

import pathlib

from seedlib import Stream, dates, landing, planted, standin, world

PRODUCT = "alternative.supply_chain"

SUPPLIER_LINKS = ("supplier_id", "customer_id", "revenue_share_pct", "valid_from", "published_at")
PEER_LINKS = ("issuer_id", "peer_id", "valid_from", "published_at")

SUPPLIER_LINK_COUNT = 120
PEER_LINK_COUNT = 100


def _supplier_links(seed: int, free: list[dict]) -> list[tuple[str, str, str]]:
    rng = Stream(seed, PRODUCT, "suppliers")
    links = list(planted.SUPPLY_LINKS)
    ids = [issuer["id"] for issuer in free]
    customers = {supplier: rng.sample([other for other in ids if other != supplier], 3) for supplier in ids}
    # Two customers each; then a third customer for as many suppliers as the count needs.
    third = set(rng.sample(ids, SUPPLIER_LINK_COUNT - len(links) - 2 * len(ids)))
    for supplier in ids:
        for customer in customers[supplier][: 3 if supplier in third else 2]:
            # 1.0 to 30.0 percent each: three customers stay below 100 percent.
            links.append((supplier, customer, landing.text(rng.scaled(10, 300, 1), 1)))
    return sorted(links)


def _peer_links(seed: int, free: list[dict]) -> list[tuple[str, str]]:
    rng = Stream(seed, PRODUCT, "peers")
    pairs = list(planted.PEERS)
    wanted = PEER_LINK_COUNT // 2 - len(pairs)
    # Peers are in the same line of business: first the same group (the
    # letter and the digit of the sector code), then the same sector (the letter).
    chosen: list[tuple[str, str]] = []
    for level in (2, 1):
        length = standin.SECTOR_CODE_LENGTH[level]
        candidates = [
            (first["id"], second["id"])
            for index, first in enumerate(free)
            for second in free[index + 1:]
            if first["sector"][:length] == second["sector"][:length] and (first["id"], second["id"]) not in chosen
        ]
        chosen += rng.shuffled(candidates)[: wanted - len(chosen)]
    if len(chosen) != wanted:
        raise RuntimeError("not enough issuers in the same sector to make the peer links")
    pairs += chosen
    return sorted(pairs + [(second, first) for first, second in pairs])


def generate(cell: str | None, region: str | None, seed: int, out_dir: pathlib.Path) -> None:
    """Write supplier_links.jsonl and peer_links.jsonl. A global product: cell and region are not used."""
    times = {"valid_from": dates.REFERENCE_FROM, "published_at": dates.REFERENCE_PUBLISHED}
    free = [issuer for issuer in world.issuers(seed) if issuer["id"] not in planted.LINK_ANCHORS]

    suppliers = [
        {"supplier_id": supplier, "customer_id": customer, "revenue_share_pct": share, **times}
        for supplier, customer, share in _supplier_links(seed, free)
    ]
    landing.write(out_dir, PRODUCT, "supplier_links.jsonl", SUPPLIER_LINKS, suppliers)

    peers = [{"issuer_id": issuer, "peer_id": peer, **times} for issuer, peer in _peer_links(seed, free)]
    landing.write(out_dir, PRODUCT, "peer_links.jsonl", PEER_LINKS, peers)
