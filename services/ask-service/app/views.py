"""What the person may see before a question is typed (api/ask-service.md, 5.1 and 5.2), and the
small look-ups that POST /v1/turns shares with them: the person's contexts at session-service,
the live views at registry-api, the model route at llm-gateway, the receipt object.
"""

from __future__ import annotations

import asyncio
import datetime
import re

from ifp_common.errors import IfpError

from app.clients import error_code_of, json_of
from app.messages import message
from app.runtime import Runtime

ENGINE_OF_BACKEND = {"llama": "llama", "stub": "stub", "anthropic": "hosted_api"}
ENGINE_OF_STORED = {"local": "llama", "stub": "stub", "hosted": "hosted_api"}
_SCOPE_ID = re.compile(r"^(eu|us)-[a-z0-9_]{1,40}$")


def refuse(status: int, code: str, audit_ref: str | None = None) -> IfpError:
    return IfpError(status, code, message(code), audit_ref)


def parse_ts(value: str | None) -> datetime.datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(datetime.timezone.utc)


# ------------------------------------------------------------------ session-service


async def person_contexts(rt: Runtime, person_token: str) -> dict:
    """GET /v1/contexts at session-service with the person's token (section 4: the token is
    passed on, never judged here). An error of session-service is passed on unchanged; no
    answer at all: 503 session_service_unavailable."""
    try:
        response = await rt.neighbours.session.call("GET", "/v1/contexts", bearer=person_token)
    except IfpError:
        raise refuse(503, "session_service_unavailable") from None
    if response.status_code == 200:
        body = json_of(response)
        if body is not None and isinstance(body.get("items"), list):
            return body
        raise refuse(503, "session_service_unavailable")
    if response.status_code >= 500 and error_code_of(response) is None:
        raise refuse(503, "session_service_unavailable")
    rt.neighbours.session.pass_on(response)  # raises the callee's error unchanged
    raise refuse(503, "session_service_unavailable")


def context_item(contexts: dict, context_id: str) -> dict | None:
    for item in contexts.get("items") or []:
        if isinstance(item, dict) and item.get("context_id") == context_id:
            return item
    return None


# ------------------------------------------------------------------ registry-api


async def live_builds(rt: Runtime, scope_id: str, *, wait: float | None = None) -> dict[str, dict] | None:
    """projection -> live build of the scope (GET /v1/live-builds, api/registry-api.md 5.1);
    None when the registry cannot be asked."""
    if not _SCOPE_ID.fullmatch(scope_id):
        return None
    kw = {} if wait is None else {"wait": wait}
    try:
        response = await rt.neighbours.registry.call("GET", "/v1/live-builds", params={"wall_scope": scope_id}, **kw)
    except IfpError:
        return None
    body = json_of(response)
    if response.status_code != 200 or body is None or not isinstance(body.get("items"), list):
        return None
    out = {}
    for item in body["items"]:
        if isinstance(item, dict) and isinstance(item.get("projection"), str) and item.get("wall_scope") == scope_id:
            out.setdefault(item["projection"], item)
    return out


def stamps_of(build: dict | None) -> dict | None:
    if not build:
        return None
    if not isinstance(build.get("build_id"), str) or not isinstance(build.get("synthetic"), bool) \
            or not isinstance(build.get("resident"), bool):
        return None
    return {"build_id": build["build_id"], "synthetic": build["synthetic"], "resident": build["resident"]}


# ------------------------------------------------------------------ llm-gateway


async def preview(rt: Runtime, scope_id: str, stamps: dict | None) -> dict | None:
    """POST /v1/route-preview (api/llm-gateway.md 6.1); None when the gateway cannot answer."""
    try:
        response = await rt.neighbours.gateway.call("POST", "/v1/route-preview",
                                                    json={"wall_scope": scope_id, "build": stamps})
    except IfpError:
        return None
    body = json_of(response)
    if response.status_code != 200 or body is None or "route" not in body:
        return None
    return body


def model_route(answer: dict | None) -> dict:
    """The `model_route` object of 5.1 from a route preview (or none)."""
    if not answer or answer.get("route") not in ("local", "hosted"):
        return {"route": "none", "engine": None, "rule": (answer or {}).get("rule"),
                "hosted_configured": bool((answer or {}).get("hosted_configured", False))}
    return {"route": answer["route"], "engine": ENGINE_OF_BACKEND.get(answer.get("backend")),
            "rule": answer.get("rule"), "hosted_configured": bool(answer.get("hosted_configured"))}


def stored_route(route: dict) -> str | None:
    """ask.turn.model_route from a model_route object: local, hosted or stub (section 9)."""
    if route.get("route") == "hosted":
        return "hosted"
    if route.get("route") == "local":
        return "stub" if route.get("engine") == "stub" else "local"
    return None


def route_from_stored(stored: str | None) -> dict:
    """The model_route of a stored turn (5.6): rule and hosted_configured are null."""
    if stored is None:
        return {"route": "none", "engine": None, "rule": None, "hosted_configured": None}
    return {"route": "hosted" if stored == "hosted" else "local", "engine": ENGINE_OF_STORED.get(stored),
            "rule": None, "hosted_configured": None}


# ------------------------------------------------------------------ 5.1 and 5.2


def _agent_entry(rt: Runtime, agent: str, default: bool, build: dict | None, route_answer: dict | None) -> dict:
    contract = rt.release.agent(agent)
    return {
        "agent": agent,
        "display_name": contract.display_name if contract else agent,
        "description": contract.description if contract else "",
        "default": default,
        "view": {"state": "live" if build else "missing", "built_at": (build or {}).get("published_at"),
                 "max_age_hours": contract.max_age_hours if contract else None},
        "model_route": model_route(route_answer),
    }


async def context_view(rt: Runtime, item: dict) -> dict | None:
    scope = rt.release.scope(item.get("context_id"))
    if scope is None or scope.cell != rt.settings.ifp_cell:
        return None
    agents = [agent for agent in item.get("agents") or [] if rt.release.agent(agent) is not None]
    builds = await live_builds(rt, scope.id)
    found = {agent: (builds or {}).get(rt.release.agent(agent).projection) for agent in agents}
    answers = await asyncio.gather(*(preview(rt, scope.id, stamps_of(found[agent])) for agent in agents))
    entries = [_agent_entry(rt, agent, index == 0, found[agent], answer)
               for index, (agent, answer) in enumerate(zip(agents, answers))]
    routes = []
    for entry in entries:
        route = entry["model_route"]["route"]
        if route != "none" and route not in routes:
            routes.append(route)
    walls = [{"id": wall, "kind": rt.release.walls.get(wall, {}).get("kind") or "",
              "label": rt.release.walls.get(wall, {}).get("label") or wall} for wall in sorted(scope.walls)]
    kinds = sorted({wall["kind"] for wall in walls if wall["kind"]})
    return {
        "context_id": scope.id,
        "label": scope.label,
        "region": scope.region,
        "barrier": "none" if not walls else (kinds[0] if len(kinds) == 1 else ",".join(kinds)),
        "walls": walls,
        "agents": entries,
        "automatic_model_routes": routes,
        # Cross-region questions come with xregion-broker (branch 34): until then no pair is offered.
        "cross_region": [],
    }


async def contexts(rt: Runtime, person_token: str) -> dict:
    listed = await person_contexts(rt, person_token)
    views = await asyncio.gather(*(context_view(rt, item) for item in listed.get("items") or []
                                   if isinstance(item, dict)))
    return {"items": [view for view in views if view is not None], "next_cursor": None}


async def suggestions(rt: Runtime, person_token: str, context_id: str) -> dict:
    scope = rt.release.scope(context_id) if _SCOPE_ID.fullmatch(context_id or "") else None
    if scope is None or scope.cell != rt.settings.ifp_cell or scope.all_walls:
        raise refuse(404, "not_found")
    listed = await person_contexts(rt, person_token)
    item = context_item(listed, context_id)
    if item is None:
        raise refuse(403, "not_entitled")
    out = []
    for agent in item.get("agents") or []:
        contract = rt.release.agent(agent)
        if contract is None:
            continue
        for entry in contract.entries("suggestion", rt.settings.ifp_cell, scope.slug):
            out.append({"id": entry["id"], "agent": agent, "question": entry["question"]})
    return {"items": out, "next_cursor": None}


# ------------------------------------------------------------------ the receipt (5.6)


def receipt(rt: Runtime, *, answer_ref: str, filed_at: str | None, fields: dict, envelopes: list[dict]) -> dict:
    """The receipt object of 5.6, from what was filed: the audit service's receipt time, the
    `fields` given at filing and the stored envelopes (their bodies)."""
    filed = parse_ts(filed_at)
    agent = rt.release.agent(fields.get("agent") or "")
    max_age = agent.max_age_hours * 3600 if agent else None
    operations, builds, seen = [], [], set()
    versions = None
    for body in envelopes:
        operation = body.get("operation") or {}
        operations.append({"contract": operation.get("contract"), "name": operation.get("name"),
                           "template_version": operation.get("template_version"),
                           "surface": operation.get("surface"), "audit_ref": body.get("audit_ref")})
        build = body.get("build")
        if isinstance(build, dict) and build.get("build_id") not in seen:
            seen.add(build.get("build_id"))
            built = parse_ts(build.get("built_at"))
            age = int((filed - built).total_seconds()) if filed and built else None
            builds.append({"build_id": build.get("build_id"), "built_at": build.get("built_at"),
                           "age_seconds": age, "max_age_seconds": max_age})
        if versions is None and isinstance(body.get("versions"), dict):
            versions = {key: body["versions"].get(key) for key in ("contract", "ontology", "mapping", "policy",
                                                                    "release")}
    route = fields.get("model_route")
    region = rt.settings.ifp_region
    return {
        "audit_ref": answer_ref,
        "evidence_state": fields.get("evidence_state"),
        "dropped_items": int(fields.get("evidence_dropped") or 0) + int(fields.get("citations_dropped") or 0),
        "model": {"route": route, "engine": fields.get("engine"), "name": fields.get("model"),
                  "ran_in": "hosted API" if route == "hosted" else f"{region} cell",
                  "plan_mode": fields.get("plan_mode")},
        "operations": operations,
        "builds": builds,
        "versions": versions or {"contract": None, "ontology": None, "mapping": None, "policy": None,
                                 "release": None},
        "cross_region": None,
    }
