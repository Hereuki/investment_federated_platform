"""What ingestion tells catalog-api (docs/contracts/api/catalog-api.md, 5.1 to 5.5; api/ingest.md, A10).

Every call carries the assertion of ingest-batch (audience catalog-api) and nothing else.

The registration body has exactly the 14 fields of 5.2. It is made the way
services/catalog-api/tests/demo.py makes it: residency {kind: global} -> GLOBAL, {kind: cell}
and {kind: column} -> this cell's region; walls = every wall of this cell the rule can produce
(none -> [], constant -> its set, column -> this cell's walls of that wall_key, rows -> every
wall of this cell). The plan decides the facts ingestion loads by (family, contract version,
synthetic, records availability, residency, wall rule, lineage inputs); products.json gives
name, owner, contract, core graphs, approval and freshness target.
"""

from __future__ import annotations

import copy
import uuid

from ifp_common.errors import IfpError
from ifp_common.http import ServiceClient

from app.audit import retrying
from app.generated import Generated, Plan

AUDIENCE = "catalog-api"
PRODUCER = "https://ifp.example/services/ingest-batch"
SCHEMA_URL = "https://openlineage.io/spec/2-0-2/OpenLineage.json#/$defs/RunEvent"
BODY_FIELDS = ("family", "name", "owner", "contract", "contract_version", "residency", "synthetic",
               "records_availability", "wall_rule", "walls", "core_graphs", "lineage_inputs", "public_approved_by",
               "freshness_target_seconds")


class CatalogDown(Exception):
    """catalog-api could not be reached, or answered 5xx, for INGEST_WAIT_SECONDS."""


def walls_for(rule: dict, cell_walls: dict) -> list[str]:
    if rule["kind"] == "none":
        return []
    if rule["kind"] == "constant":
        return sorted(set(rule["walls"]))
    if rule["kind"] == "column":
        return sorted(w for w, wall in cell_walls.items() if wall["kind"] == rule["wall_key"])
    return sorted(cell_walls)


def registration_body(plan: Plan, entry: dict, cell_walls: dict, region: str) -> dict:
    return {
        "family": plan.family, "name": entry["name"], "owner": entry["owner"],
        "contract": copy.deepcopy(entry["contract"]), "contract_version": plan.contract_version,
        "residency": "GLOBAL" if plan.residency["kind"] == "global" else region,
        "synthetic": plan.synthetic, "records_availability": plan.records_availability,
        "wall_rule": copy.deepcopy(plan.walls), "walls": walls_for(plan.walls, cell_walls),
        "core_graphs": list(entry["core_graphs"]), "lineage_inputs": list(plan.lineage_inputs),
        "public_approved_by": entry.get("public_approved_by"),
        "freshness_target_seconds": entry["freshness_target_seconds"],
    }


def run_id(batch_id: str) -> str:
    """The 32 hex of a batch id written as a UUID."""
    return str(uuid.UUID(hex=batch_id.split("_", 1)[1]))


def lineage_event(event_type: str, *, cell: str, plan: Plan, landing_file: str, batch_id: str, event_time: str) -> dict:
    namespace = f"ifp.{cell}"
    inputs = [{"namespace": namespace, "name": f"landing:{plan.product}/{landing_file}"}]
    inputs += [{"namespace": namespace, "name": f"product:{name}"} for name in plan.lineage_inputs]
    return {
        "eventType": event_type, "eventTime": event_time,
        "run": {"runId": run_id(batch_id), "facets": {}},
        "job": {"namespace": namespace, "name": f"ingest.{plan.product}"},
        "inputs": inputs,
        "outputs": [{"namespace": namespace, "name": f"product:{plan.product}"}],
        "producer": PRODUCER, "schemaURL": SCHEMA_URL,
    }


def error_code(response) -> str | None:
    try:
        return response.json()["error"]["code"]
    except Exception:
        return None


class Catalog:
    """Every call is tried again, with a short growing pause, while catalog-api cannot be reached,
    does not answer in time or answers 5xx (it answers 503 until its own release.loaded is
    recorded), until `wait_seconds` have passed since the call began. A 4xx is final."""

    def __init__(self, base_url: str, *, wait_seconds: float, client: ServiceClient | None = None,
                 timeout: float = 30.0):
        self._client = client or ServiceClient(AUDIENCE, base_url, timeout=timeout)
        self._wait = wait_seconds

    async def _call(self, method: str, path: str, body: dict):
        async def call():
            return await self._client.request(method, path, json=body)

        def again(outcome) -> bool:
            return isinstance(outcome, IfpError) or (not isinstance(outcome, Exception) and outcome.status_code >= 500)

        outcome = await retrying(call, what=f"catalog {method} {path}", wait_seconds=self._wait, retry=again)
        if isinstance(outcome, IfpError):
            raise CatalogDown(f"{method} {path}: catalog-api could not be reached within {int(self._wait)} seconds")
        if isinstance(outcome, Exception):
            raise outcome
        if outcome.status_code >= 500:
            raise CatalogDown(f"{method} {path}: catalog-api answered {outcome.status_code} for {int(self._wait)} seconds")
        return outcome

    async def put_owners(self, generated: Generated):
        return await self._call("PUT", "/v1/owners", {"owners": generated.owners})

    async def put_glossary(self, generated: Generated):
        return await self._call("PUT", "/v1/glossary", generated.glossary)

    async def register(self, product: str, body: dict):
        return await self._call("PUT", f"/v1/products/{product}", body)

    async def lineage(self, event: dict):
        return await self._call("POST", "/v1/lineage", event)

    async def quality(self, product: str, body: dict):
        return await self._call("POST", f"/v1/products/{product}/quality", body)

    async def freshness(self, product: str, body: dict):
        return await self._call("PUT", f"/v1/products/{product}/freshness", body)

    async def aclose(self) -> None:
        await self._client.aclose()
