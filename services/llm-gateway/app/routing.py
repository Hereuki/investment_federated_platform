"""The routing rule (api/llm-gateway.md, 5.3) through opa: decision point ifp/model/routes
(api/opa-policy.md, sections 4 and 7).

    decision = await router.decide(session=..., resident=..., synthetic=...)

One HTTP call per decision: POST <OPA_URL>/v1/data/ifp/model with {"input": {...}}. The input
holds EXACTLY the fields of section 7.1; the rules refuse any other field (input_invalid).
How the answer is read (section 4):

    200 and result.routes.chosen is a route name   that route
    200 and anything else (chosen null, no result)  no route: 403 no_model_permitted
    any other status                                no route: 403 no_model_permitted
    no connection, no answer within 2 seconds       503 policy_unavailable

A decision is never cached and a "no" is never asked again. The decision id is opa's
decision_id, or a new UUID when opa does not send one (its decision log is off); the log line
decision_id_made says so.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

import httpx

from ifp_common.errors import IfpError
from ifp_common.http import ServiceClient
from ifp_common.logging import log_event

AUDIENCE = "opa"
PATH = "/v1/data/ifp/model"
TIMEOUT_SECONDS = 2.0
ROUTES = ("local", "hosted")
UNAVAILABLE_MESSAGE = "The policy engine cannot be reached at the moment."
NO_MODEL_MESSAGE = "No model is permitted for this data in this region."

LOCAL_MODEL_NAME = "Qwen3-4B-Q4_K_M"
STUB_MODEL_NAME = "stub"


@dataclass(frozen=True)
class Decision:
    rule: str | None
    permitted: list[str]
    chosen: str | None
    facts: dict
    decision_id: str

    def permits(self, route: str) -> bool:
        return route in self.permitted


def no_model(audit_ref: str | None = None) -> IfpError:
    return IfpError(403, "no_model_permitted", NO_MODEL_MESSAGE, audit_ref)


def model_input(*, cell: str, region: str, sid: str | None, wall_scope: str, walls: list[str], all_walls: bool,
                resident: bool, synthetic: bool, cell_synthetic_demo: bool, hosted: bool, local: bool = True) -> dict:
    """The input of section 7.1, exactly its fields."""
    return {
        "cell": cell,
        "region": region,
        "caller": "llm-gateway",
        "session": {"sid": sid, "wall_scope": wall_scope, "walls": sorted(walls), "all_walls": all_walls},
        "data": {"resident": resident, "synthetic": synthetic},
        "cell_synthetic_demo": cell_synthetic_demo,
        "available": {"local": local, "hosted": hosted},
    }


def _route_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in ROUTES if item in value]


class Router:
    """Asks opa-<cell>. Make one at start and keep it."""

    def __init__(self, base_url: str, *, transport: httpx.AsyncBaseTransport | None = None):
        self._client = ServiceClient(AUDIENCE, base_url, timeout=TIMEOUT_SECONDS, transport=transport)
        self._health = httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=TIMEOUT_SECONDS,
                                         follow_redirects=False, trust_env=False, transport=transport)

    async def decide(self, document: dict) -> Decision:
        try:
            response = await self._client.request("POST", PATH, json={"input": document})
        except IfpError:
            log_event("policy_unreachable", "error")
            raise IfpError(503, "policy_unavailable", UNAVAILABLE_MESSAGE) from None
        body = None
        if response.status_code == 200:
            try:
                body = response.json()
            except ValueError:
                body = None
        decision_id = body.get("decision_id") if isinstance(body, dict) else None
        if not (isinstance(decision_id, str) and 0 < len(decision_id) <= 64
                and all(ch.isalnum() or ch == "-" for ch in decision_id)):
            decision_id = str(uuid.uuid4())
            log_event("decision_id_made", ids={"decision_id": decision_id})
        result = body.get("result") if isinstance(body, dict) else None
        routes = result.get("routes") if isinstance(result, dict) else None
        if response.status_code != 200 or not isinstance(routes, dict):
            log_event("policy_no_decision", "warning", status=response.status_code)
            return Decision(rule=None, permitted=[], chosen=None, facts={}, decision_id=decision_id)
        permitted = _route_list(routes.get("permitted"))
        chosen = routes.get("chosen")
        if chosen not in permitted:
            chosen = None
        rule = routes.get("rule")
        facts = routes.get("facts")
        return Decision(rule=rule if isinstance(rule, str) else None, permitted=permitted, chosen=chosen,
                        facts=facts if isinstance(facts, dict) else {}, decision_id=decision_id)

    async def ready(self) -> bool:
        """For /readyz: GET /health on opa."""
        try:
            return (await self._health.get("/health")).status_code == 200
        except httpx.HTTPError:
            return False

    async def aclose(self) -> None:
        await self._client.aclose()
        await self._health.aclose()
