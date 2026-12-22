"""The demo catalog as ingestion registers it (generated-layout.md, 7.11; api/catalog-api.md, 5.1
and 5.2): the request bodies made from generated/catalog/products.json and glossary.json.

ingest-batch (branch 12) makes the same bodies: residency {kind: global} -> GLOBAL, {kind: cell}
and {kind: column} -> the cell's region; walls = every wall of this cell the rule can produce
(none -> [], constant -> its set, column -> the cell's walls of that wall_key, rows -> every wall
of the cell). Shared by the unit tests (tests/) and the database tests (l2/tests/).
"""

from __future__ import annotations

import copy
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURES = os.environ.get("CATALOG_FIXTURES", os.path.join(HERE, "fixtures"))
PRODUCTS_FILE = os.path.join(FIXTURES, "catalog", "products.json")
GLOSSARY_FILE = os.path.join(FIXTURES, "catalog", "glossary.json")
POLICY_FILE = os.path.join(FIXTURES, "policy", "data.json")

REGION = {"eu": "EU", "us": "US"}
# The products that feed the Risk contract (generated/builder/risk.plan.json, "sources").
RISK_SOURCES = (
    "alternative.macro_linkages", "derived.factor_exposures", "internal.holdings", "internal.mandates",
    "market.factor_returns", "market.macro_series", "reference.fund_holdings", "reference.funds",
    "reference.issuers", "reference.regional_funds", "reference.risk_factors", "reference.security_master",
)


def _load(path: str) -> dict:
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def catalog_list() -> dict:
    return _load(PRODUCTS_FILE)


def glossary_body() -> dict:
    return _load(GLOSSARY_FILE)


def owners_body() -> dict:
    return {"owners": catalog_list()["owners"]}


def walls_of_cell(cell: str) -> dict[str, list[str]]:
    """wall kind -> the walls of that kind registered for the cell (generated/policy/data.json)."""
    data = _load(POLICY_FILE)
    walls = data.get("ifp", data)["walls"]
    out: dict[str, list[str]] = {}
    for wall_id, wall in walls.items():
        if wall["cell"] == cell:
            out.setdefault(wall["kind"], []).append(wall_id)
    return {kind: sorted(ids) for kind, ids in out.items()}


def walls_for(rule: dict, cell: str) -> list[str]:
    by_kind = walls_of_cell(cell)
    if rule["kind"] == "none":
        return []
    if rule["kind"] == "constant":
        return sorted(rule["walls"])
    if rule["kind"] == "column":
        return by_kind.get(rule["wall_key"], [])
    return sorted(wall for ids in by_kind.values() for wall in ids)


def body_of(entry: dict, cell: str = "eu") -> dict:
    """The body of PUT /v1/products/{id} for one entry of products.json."""
    residency = {"global": "GLOBAL"}.get(entry["residency"]["kind"], REGION[cell])
    return {
        "family": entry["family"], "name": entry["name"], "owner": entry["owner"],
        "contract": copy.deepcopy(entry["contract"]), "contract_version": entry["contract_version"],
        "residency": residency, "synthetic": entry["synthetic"], "records_availability": entry["records_availability"],
        "wall_rule": copy.deepcopy(entry["wall_rule"]), "walls": walls_for(entry["wall_rule"], cell),
        "core_graphs": list(entry["core_graphs"]), "lineage_inputs": list(entry["lineage_inputs"]),
        "public_approved_by": entry["public_approved_by"],
        "freshness_target_seconds": entry["freshness_target_seconds"],
    }


def in_lineage_order(cell: str = "eu") -> list[tuple[str, dict]]:
    """(product id, body) for every demo product, each after the products it is derived from."""
    entries = {entry["product"]: entry for entry in catalog_list()["products"]}
    done: list[str] = []
    while len(done) < len(entries):
        for pid in sorted(entries):
            if pid not in done and all(name in done for name in entries[pid]["lineage_inputs"]):
                done.append(pid)
    return [(pid, body_of(entries[pid], cell)) for pid in done]


def quality_target(product_id: str) -> str:
    for entry in catalog_list()["products"]:
        if entry["product"] == product_id:
            return entry["quality_target"]
    raise KeyError(product_id)
