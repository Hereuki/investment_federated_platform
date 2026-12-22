"""Synthetic generator of internal.clients: the two clients of a cell and their contact persons.

Every row sits behind its mandate's wall (column mandate_id) and is resident
in the cell's region (column domicile_region).

Planted (docs/contracts/demo-world.md, 7.5, row 3): one more client row names
the other region as its residency. Ingestion must reject it as
wrong_residency. It is the last line of clients.jsonl.

Every name is invented. No real client or person is meant.
"""

from __future__ import annotations

import pathlib

from seedlib import landing, planted

PRODUCT = "internal.clients"

CLIENTS = ("client_id", "mandate_id", "domicile_region", "name", "client_type", "valid_from", "reported_at")
CONTACTS = (
    "contact_id",
    "client_id",
    "mandate_id",
    "domicile_region",
    "name",
    "job_title",
    "valid_from",
    "reported_at",
)

VALID_FROM = "2025-07-01"
REPORTED_AT = "2025-07-01T09:00:00Z"

_JOB_TITLES = ("Chief Investment Officer", "Managing Director")

# The made-up client of the planted bad row.
_REJECTED_NAME = "Farside Foundation"
_REJECTED_TYPE = "foundation"


def generate(cell: str | None, region: str | None, seed: int, out_dir: pathlib.Path) -> None:
    """Write clients.jsonl and contacts.jsonl for one cell."""
    if cell not in planted.CELLS or planted.CELLS[cell] != region:
        raise ValueError(f"{PRODUCT} is generated per cell; got cell {cell!r}, region {region!r}")
    times = {"valid_from": VALID_FROM, "reported_at": REPORTED_AT}

    clients = [
        {
            "client_id": mandate["client"],
            "mandate_id": mandate["wall"],
            "domicile_region": region,
            "name": mandate["client_name"],
            "client_type": mandate["client_type"],
            **times,
        }
        for mandate in planted.MANDATES[cell]
    ]
    rejected = planted.rejected_client(cell)
    clients.append(
        {
            "client_id": rejected["client_id"],
            "mandate_id": rejected["mandate_id"],
            "domicile_region": rejected["domicile_region"],
            "name": _REJECTED_NAME,
            "client_type": _REJECTED_TYPE,
            **times,
        }
    )
    landing.write(out_dir, PRODUCT, "clients.jsonl", CLIENTS, clients)

    contacts = [
        {
            "contact_id": mandate["contact"],
            "client_id": mandate["client"],
            "mandate_id": mandate["wall"],
            "domicile_region": region,
            "name": mandate["contact_name"],
            "job_title": _JOB_TITLES[index],
            **times,
        }
        for index, mandate in enumerate(planted.MANDATES[cell])
    ]
    landing.write(out_dir, PRODUCT, "contacts.jsonl", CONTACTS, contacts)
