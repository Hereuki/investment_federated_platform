"""A stand-in of session-service for the portal's Compose test (api/session-service.md, 5.1-5.3).

It keeps the shapes, the callers and the refusals of the contract for the three paths
ask-service uses on the demo path. The rules are a small fixed table of the EU cell, not the
policy data; the session token it returns is a placeholder that nothing verifies.

    python -m ifp_common.serve fakes.session:app
"""

import os

import httpx
from fastapi import Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from ifp_common.app import create_app
from ifp_common.assertion import Caller
from ifp_common.deps import require_caller
from ifp_common.errors import IfpError
from ifp_common.ids import new_id

from fakes.common import KeycloakKeys, check_person, entitlements, settings_from_env

KEYCLOAK = os.environ.get("KEYCLOAK_INTERNAL_URL", "http://keycloak:8080")
CELL = os.environ.get("IFP_CELL", "eu")

# wall scope -> (label, walls); a scope without walls is public.
SCOPES = {
    "eu-m001": ("Mandate M-EU-001 (EU)", ["M-EU-001"]),
    "eu-m002": ("Mandate M-EU-002 (EU)", ["M-EU-002"]),
    "eu-public": ("Public (EU)", []),
}
ROLE_AGENTS = {
    "risk-analyst": ["risk"],
    "client-manager": ["client"],
    "research-analyst": ["research"],
    "trader": ["trading"],
    "ops-analyst": ["ops"],
}
STANDING = {("risk", "eu-m001"), ("risk", "eu-m002"), ("client", "eu-m001"), ("client", "eu-m002"),
            ("trading", "eu-m001"), ("research", "eu-public"), ("ops", "eu-public")}

app = create_app(settings_from_env())


async def _jwks() -> dict:
    async with httpx.AsyncClient(timeout=5) as client:
        response = await client.get(f"{KEYCLOAK}/realms/ifp/protocol/openid-connect/certs")
        response.raise_for_status()
        return response.json()


keys = KeycloakKeys(_jwks)


def contexts_of(claims: dict) -> list[dict]:
    held = entitlements(claims)
    agents = [a for role in held["roles"] for a in ROLE_AGENTS.get(role, [])]
    items = []
    for scope, (label, walls) in SCOPES.items():
        if "EU" not in held["regions"] or not set(walls) <= set(held["walls"]):
            continue
        usable = [a for a in agents if (a, scope) in STANDING]
        if usable:
            items.append({"context_id": scope, "label": label, "region": "EU", "walls": sorted(walls),
                          "walled": bool(walls), "agents": usable, "default_agent": usable[0]})
    return items


@app.get("/v1/keycloak/jwks")
async def jwks(caller: Caller = Depends(require_caller("ask-service", "oversight-service"))):
    try:
        document = await _jwks()
    except httpx.HTTPError as exc:
        raise IfpError(503, "identity_unavailable", "Keycloak cannot be reached.") from exc
    return JSONResponse(document, headers={"Cache-Control": "max-age=600"})


@app.get("/v1/contexts")
async def contexts(request: Request, caller: Caller = Depends(require_caller("ask-service"))):
    claims = await check_person(request, keys, CELL)
    held = entitlements(claims)
    return {
        "person": {"sub": claims["sub"], "preferred_username": claims.get("preferred_username"),
                   "name": claims.get("name"), "roles": held["roles"], "regions": held["regions"],
                   "steward": False, "oversight": False, "all_walls": False,
                   "auth_time": claims.get("auth_time")},
        "items": contexts_of(claims),
        "other_cell_contexts": [],
        "next_cursor": None,
    }


class SessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    context_id: str
    agent: str
    time_pair: dict
    conversation_id: str | None
    turn_id: str | None
    run_id: str | None
    question_hash: str | None


@app.post("/v1/sessions", status_code=201)
async def open_session(body: SessionRequest, request: Request,
                       caller: Caller = Depends(require_caller("ask-service"))):
    claims = await check_person(request, keys, CELL)
    item = next((i for i in contexts_of(claims) if i["context_id"] == body.context_id), None)
    if item is None or body.agent not in item["agents"]:
        raise IfpError(403, "not_entitled", "You do not hold this working context for this agent.")
    sid = new_id("ses")
    return {
        "session_token": "fake-session-token." + sid,
        "session": {"sid": sid, "kind": "agent", "sub": "person:" + claims["sub"], "agent": body.agent,
                    "wall_scope": body.context_id, "walls": item["walls"], "all_walls": False, "region": "EU",
                    "run_id": body.run_id, "conversation_id": body.conversation_id, "turn_id": body.turn_id,
                    "time_pair": body.time_pair},
        "audit_ref": new_id("evt"),
    }
