"""The second check through opa: decision point ifp/session/allow (api/opa-policy.md, 4 and 5).

    decision = await policy_engine.decide(session_input(...))

One HTTP call per decision: POST <OPA_URL>/v1/data/ifp/session with {"input": {...}}. The input
holds EXACTLY the fields of section 5.1; the rules refuse any other field (input_invalid). How
the answer is read (section 4):

    200 and result.allow is exactly true        allowed
    200 and anything else                       refused: 403 policy_denied
    any other status                            refused: 403 policy_denied
    no connection, no answer within 2 seconds   refused: 503 policy_unavailable

A decision is never cached and a "no" is never asked again. The decision id is OPA's
decision_id, or a new UUID when OPA does not send one (its decision log is off); the log line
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
PATH = "/v1/data/ifp/session"
TIMEOUT_SECONDS = 2.0
UNAVAILABLE_MESSAGE = "The policy engine cannot be reached at the moment."
_CODE_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_")


@dataclass(frozen=True)
class Decision:
    allow: bool
    deny: list[str]  # the policy's reason codes, for the audit trail only
    decision_id: str


def session_input(*, cell: str, region: str, caller: str, kind: str, subject_type: str, subject_id: str,
                  auth_time: int | None, entitlements: dict, wall_scope: str, agent: str | None, contract: str,
                  purpose: str, all_walls: bool = False, all_walls_basis: str | None = None,
                  aggregate_only: bool = False, approval: dict | None = None) -> dict:
    """The input of section 5.1, exactly its fields."""
    return {
        "cell": cell,
        "region": region,
        "caller": caller,
        "kind": kind,
        "subject": {"type": subject_type, "id": subject_id, "auth_time": auth_time},
        "entitlements": {key: list(entitlements.get(key, [])) for key in
                         ("roles", "regions", "mandates", "restricted_lists", "walls")},
        "requested": {"wall_scope": wall_scope, "agent": agent, "contract": contract, "purpose": purpose,
                      "all_walls": all_walls, "all_walls_basis": all_walls_basis, "aggregate_only": aggregate_only},
        "approval": approval,
    }


def _codes(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return sorted({item for item in value if isinstance(item, str) and item and set(item) <= _CODE_CHARS
                   and len(item) <= 64})


class PolicyEngine:
    """Asks opa-<cell>. Make one at start and keep it."""

    def __init__(self, base_url: str, *, client: ServiceClient | None = None,
                 transport: httpx.AsyncBaseTransport | None = None):
        self._client = client or ServiceClient(AUDIENCE, base_url, timeout=TIMEOUT_SECONDS, transport=transport)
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
        if response.status_code != 200 or not isinstance(result, dict):
            log_event("policy_no_decision", "warning", status=response.status_code)
            return Decision(allow=False, deny=[], decision_id=decision_id)
        allow = result.get("allow") is True
        return Decision(allow=allow, deny=[] if allow else _codes(result.get("deny")), decision_id=decision_id)

    async def ready(self) -> bool:
        """For /readyz: GET /health on opa."""
        try:
            return (await self._health.get("/health")).status_code == 200
        except httpx.HTTPError:
            return False

    async def provenance(self) -> str | None:
        """The bundle revision opa serves (POST ...?provenance), for the log at start."""
        try:
            response = await self._client.request("POST", PATH, json={"input": {}}, params={"provenance": "true"})
            bundles = response.json()["provenance"]["bundles"]
            revisions = [entry.get("revision") for entry in bundles.values() if isinstance(entry, dict)]
            return revisions[0] if len(revisions) == 1 and isinstance(revisions[0], str) else None
        except Exception:
            return None

    async def aclose(self) -> None:
        await self._client.aclose()
        await self._health.aclose()
