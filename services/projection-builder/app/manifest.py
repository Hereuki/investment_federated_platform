"""Step 5 of a build without the database: source stamps, the synthetic and resident stamps,
the manifest and its hash (api/projection-builder.md, 5; data-model.md, 3.3 and 3.4).

The synthetic stamp is true only if EVERY source stamp says synthetic. One product that is not
registered synthetic makes the whole build "not synthetic"; the builder never guesses.
"""

from __future__ import annotations

import datetime
import decimal
import hashlib

from ifp_common import clock
from ifp_common.envelope import canonical_json

EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"
EMBEDDING_DIMENSIONS = 384
STRUCTURAL_TESTS = ("S1", "S2", "S3", "S4", "S5", "S6")  # on staging; S1n to S8n through the slot (graph.py)


def sha256_of(document: dict) -> str:
    """The SHA-256 of the canonical JSON of a manifest, as 64 hex (registry-api.md, 5.11)."""
    return hashlib.sha256(canonical_json(document)).hexdigest()


def _timestamp(value):
    if value is None:
        return None
    if isinstance(value, datetime.datetime):
        return value
    return datetime.datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def stamp_rows(items: list[dict]) -> list[dict]:
    """The rows of `source_stamp` from the catalog's source stamps (catalog-api.md, 5.6)."""
    rows = []
    for item in sorted(items, key=lambda i: i["data_product"]):
        score = item.get("quality_score")
        rows.append({
            "data_product": item["data_product"],
            "owner": item["owner"],
            "quality_score": decimal.Decimal(score) if score is not None else None,
            "freshness_target_seconds": int(item["freshness_target_seconds"]),
            "last_loaded_at": _timestamp(item.get("last_loaded_at")),
            "freshness_ok": bool(item.get("freshness_ok")) if item.get("last_loaded_at") is not None else False,
            "synthetic": item.get("synthetic") is True,
            "records_availability": item.get("records_availability") is True,
        })
    return rows


def synthetic_stamp(stamps: list[dict]) -> bool:
    """True only if there is at least one source and every one is synthetic."""
    return bool(stamps) and all(row["synthetic"] is True for row in stamps)


def resident_stamp(rows) -> bool:
    """True if any business row of the build is resident (residency other than GLOBAL)."""
    return any(row.get("residency", "GLOBAL") != "GLOBAL" for row in rows)


def manifest(*, ctx, plan: dict, contract_version: str, release: dict, stamps: list[dict], used: list[str],
             left_out: list[str], items: list[dict], counts: dict, synthetic: bool, resident: bool,
             outside: int, tests_mode: str, tests_planned: int, built_at: datetime.datetime) -> dict:
    """The manifest document of data-model.md, 3.4."""
    batches = {item["data_product"]: item.get("last_batch_id") for item in items}
    return {
        "build_id": ctx.build_id,
        "projection": ctx.projection,
        "wall_scope": ctx.wall_scope,
        "walls": sorted(ctx.walls),
        "region": ctx.region,
        "kind": ctx.kind,
        "time_pair": {"mode": ctx.time_mode, "as_of": ctx.as_of.isoformat(), "known_at": clock.ts(ctx.known_at)},
        "data_cutoff": clock.ts(ctx.cutoff),
        "spec_version": plan["version"],
        "contract_version": contract_version,
        "ontology_version": release.get("ontology_version"),
        "mapping_version": release.get("parts", {}).get("graph"),  # versions.mapping quotes graph (generated-layout.md 7.9)
        "policy_version": release.get("parts", {}).get("policy"),
        "release": release.get("release"),
        "embedding_model": EMBEDDING_MODEL,
        "embedding_dimensions": EMBEDDING_DIMENSIONS,
        "sources": [
            {"data_product": row["data_product"], "last_batch_id": batches.get(row["data_product"]),
             "synthetic": row["synthetic"], "records_availability": row["records_availability"]}
            for row in stamps if row["data_product"] in used
        ],
        "sources_left_out": sorted(left_out),
        "row_counts": counts,
        "synthetic": synthetic,
        "resident": resident,
        "items_outside_view": int(outside),
        "publish_tests": {"mode": tests_mode, "passed": int(tests_planned), "failed": 0},
        "built_at": clock.ts(built_at),
    }
