"""Rows of the registry as the API returns them, and the strict reading of times.

Every field of an answer is always present; null when not set (README of the contracts, 4.1).
"""

from __future__ import annotations

import base64
import datetime
import json
import re

from ifp_common import clock

_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
UTC = datetime.timezone.utc


def parse_timestamp(text: object) -> datetime.datetime:
    """"2026-12-21T09:15:02Z" -> a time in UTC. Any other form is a ValueError."""
    if not isinstance(text, str) or not _TIMESTAMP.fullmatch(text):
        raise ValueError("a timestamp is written like 2026-12-21T09:15:02Z")
    return datetime.datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def parse_date(text: object) -> datetime.date:
    """"2026-12-21" -> a date. Any other form is a ValueError."""
    if not isinstance(text, str) or not _DATE.fullmatch(text):
        raise ValueError("a date is written like 2026-12-21")
    return datetime.date.fromisoformat(text)


def ts(value: datetime.datetime | None) -> str | None:
    return None if value is None else clock.ts(value)


def day(value: datetime.date | None) -> str | None:
    return None if value is None else value.isoformat()


SLOT_PREFIX = {"ontop": "ontop-slot", "neo4j": "neo4j-slot"}


def slot_identity(slot_no: int | None, pool: str = "ontop") -> str | None:
    """The audience of the assertion a caller sends to that slot."""
    return None if slot_no is None else f"{SLOT_PREFIX[pool]}-{slot_no:02d}"


def build_view(row: dict) -> dict:
    """A build as every route returns it (api/registry-api.md, section 4)."""
    return {
        "build_id": row["build_id"],
        "projection": row["projection"],
        "wall_scope": row["wall_scope"],
        "walls": sorted(row["walls"]),
        "region": row["region"],
        "kind": row["kind"],
        "time_mode": row["time_mode"],
        "as_of": day(row["as_of"]),
        "known_at": ts(row["known_at"]),
        "cutoff": ts(row["cutoff"]),
        "status": row["status"],
        "slot_no": row["slot_no"],
        "slot_identity": slot_identity(row["slot_no"]),
        "manifest_sha256": row["manifest_sha256"],
        "synthetic": row["synthetic"],
        "resident": row["resident"],
        "items_outside_view": row["items_outside_view"],
        "sources_left_out": list(row["sources_left_out"] or []),
        "request_id": row["request_id"],
        "created_at": ts(row["created_at"]),
        "published_at": ts(row["published_at"]),
        "live_at": ts(row["live_at"]),
        "retired_at": ts(row["retired_at"]),
        "expires_at": ts(row["expires_at"]),
        "failure_code": row["failure_code"],
        # Drawing 07, from branch 44 (goes in 54): the build's slot in the Neo4j pool.
        "graph_slot_no": row.get("graph_slot_no"),
        "graph_slot_identity": slot_identity(row.get("graph_slot_no"), "neo4j"),
    }


def live_build_view(row: dict) -> dict:
    """One entry of GET /v1/live-builds (5.1)."""
    return {
        "projection": row["projection"],
        "build_id": row["build_id"],
        "wall_scope": row["wall_scope"],
        "published_at": ts(row["published_at"]),
        "live_at": ts(row["live_at"]),
        "synthetic": row["synthetic"],
        "resident": row["resident"],
    }


def request_view(row: dict) -> dict:
    """A build request (5.6, 5.7). The row carries build_status and failure_code of its build."""
    return {
        "request_id": row["request_id"],
        "projection": row["projection"],
        "wall_scope": row["wall_scope"],
        "kind": row["kind"],
        "time_mode": row["time_mode"],
        "as_of": day(row["as_of"]),
        "known_at": ts(row["known_at"]),
        "requested_by": row["requested_by"],
        "reason": row["reason"],
        "requested_at": ts(row["requested_at"]),
        "status": row["status"],
        "claimed_at": ts(row["claimed_at"]),
        "finished_at": ts(row["finished_at"]),
        "build_id": row["build_id"],
        "build_status": row["build_status"],
        "refusal_code": row["refusal_code"],
        "failure_code": row["failure_code"],
    }


def claimed_request_view(row: dict) -> dict:
    """The request inside a claim answer (5.8)."""
    view = request_view(row)
    return {name: view[name] for name in (
        "request_id", "projection", "wall_scope", "kind", "time_mode", "as_of", "known_at",
        "requested_by", "reason", "requested_at",
    )}


def slot_view(row: dict, *, show_build: bool = True) -> dict:
    pool = row.get("pool", "ontop")
    return {
        "pool": pool,
        "slot_no": row["slot_no"],
        "slot_identity": slot_identity(row["slot_no"], pool),
        "state": row["state"],
        "build_id": row["build_id"] if show_build else None,
        "generation": row["generation"],
        "updated_at": ts(row["updated_at"]),
    }


def restriction_view(row: dict) -> dict:
    return {
        "restriction_id": row["restriction_id"],
        "entities": list(row["entities"]),
        "reason_code": row["reason_code"],
        "added_at": ts(row["added_at"]),
        "added_by": row["added_by"],
        "add_approved_by": row["add_approved_by"],
        "removed_at": ts(row["removed_at"]),
        "removed_by": row["removed_by"],
        "remove_approved_by": row["remove_approved_by"],
    }


def restricted_entities(rows: list[dict]) -> list[dict]:
    """Every entity of every restriction given, without duplicates, in a stable order."""
    seen: set[tuple[str, str]] = set()
    out = []
    for row in rows:
        for entity in row["entities"]:
            key = (entity["class"], entity["id"])
            if key not in seen:
                seen.add(key)
                out.append({"class": entity["class"], "id": entity["id"]})
    return out


# ------------------------------------------------------------------ cursors of lists


def make_cursor(moment: datetime.datetime, item_id: str) -> str:
    """The place after the last item of a page: its time (to the microsecond) and its id."""
    raw = json.dumps([moment.astimezone(UTC).isoformat(), item_id]).encode("ascii")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def read_cursor(text: str) -> tuple[datetime.datetime, str]:
    """ValueError for anything this service did not make."""
    if not isinstance(text, str) or not 1 <= len(text) <= 200 or not re.fullmatch(r"[A-Za-z0-9_-]+", text):
        raise ValueError("not a cursor")
    try:
        moment, item_id = json.loads(base64.urlsafe_b64decode(text + "=" * (-len(text) % 4)))
        parsed = datetime.datetime.fromisoformat(moment)
    except Exception:
        raise ValueError("not a cursor") from None
    if parsed.tzinfo is None or not isinstance(item_id, str) or not re.fullmatch(r"[a-z]+_[0-9a-f]{32}", item_id):
        raise ValueError("not a cursor")
    return parsed, item_id
