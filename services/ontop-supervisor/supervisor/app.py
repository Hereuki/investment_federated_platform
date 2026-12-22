"""The HTTP side of the supervisor (api/ontop-supervisor.md, section 6).

POST /v1/sparql   admission checks 1 to 11 in the contract's order; then the child
GET  /v1/status   the assertion only (an allowed caller of the mode)
GET  /healthz, GET /readyz   (ifp_common.health) with the checks "assignment" and "endpoint"

Every other path is 404 not_found: Ontop's own paths (the portal, /ontop/reformulate and the
other development endpoints) are never reachable through the supervisor, and the child itself
listens on the loopback address only.

Refusals are logged as "admission_refused" with the code and the caller, never with the query
text or a token (ifp_common logs refused credentials as "assertion_refused"/"session_refused").
"""

from __future__ import annotations

import json
import re

import fastapi
import httpx
from fastapi import Depends, Request
from fastapi.responses import Response

from ifp_common.app import create_app
from ifp_common.assertion import Caller
from ifp_common.deps import require_caller, require_session
from ifp_common.errors import IfpError
from ifp_common.logging import log_event
from ifp_common.session import SessionClaims

from .manager import IDLE, INVALID, READY, Manager
from .settings import Settings

RESULTS_JSON = "application/sparql-results+json"
_BODY_FIELDS = {"query", "build_id", "timeout_seconds"}
_BUILD_ID = re.compile(r"^b_[0-9a-f]{32}$")

MESSAGES = {
    "session_kind_not_allowed": "This kind of session is not accepted from this caller.",
    "slot_idle": "The slot serves no build.",
    "slot_not_ready": "The endpoint is not ready to serve.",
    "slot_assignment_mismatch": "The session does not match what this slot serves.",
    "build_identity_mismatch": "The slot serves another build.",
    "steward_session_required": "This endpoint needs a steward session.",
    "all_walls_not_approved": "This endpoint needs an approved all-walls session.",
    "validation_failed": "The request does not have the expected shape.",
    "sparql_rejected": "The query was not accepted.",
    "ontop_error": "The translator failed.",
    "query_timeout": "The query took too long.",
    "result_too_large": "The result is too large.",
}


def refuse(status: int, code: str, caller: Caller, **detail) -> IfpError:
    log_event("admission_refused", "warning", code=code, caller=caller.identity, **detail)
    return IfpError(status, code, MESSAGES[code])


async def read_body(request: Request, limit: int) -> bytes | None:
    """The body, or None when it is longer than `limit` bytes."""
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


_PROLOGUE_ITEM = re.compile(
    r"\s*(?:#[^\n]*(?:\n|$)|PREFIX\s+[A-Za-z0-9_.-]*:\s*<[^<>\s]*>|BASE\s*<[^<>\s]*>)", re.I)
_QUERY_FORM = re.compile(r"\s*(SELECT|ASK)\b", re.I)


def is_select_or_ask(query: str) -> bool:
    """True if the query form after the prologue is SELECT or ASK. Updates, CONSTRUCT and
    DESCRIBE never reach Ontop (decision D14: read-only, rows only)."""
    position = 0
    while True:
        match = _PROLOGUE_ITEM.match(query, position)
        if match is None or match.end() == position:
            break
        position = match.end()
    return _QUERY_FORM.match(query, position) is not None


def parse_body(raw: bytes | None, settings: Settings) -> tuple[dict | None, str | None, int]:
    """(the body as an object or None, the query or None when the shape is wrong, the timeout)."""
    maximum = settings.ontop_query_timeout_seconds
    if raw is None:
        return None, None, maximum
    try:
        body = json.loads(raw)
    except ValueError:
        return None, None, maximum
    if not isinstance(body, dict):
        return None, None, maximum
    if set(body) - _BODY_FIELDS:
        return body, None, maximum
    slot = settings.ontop_mode == "slot"
    build_id = body.get("build_id")
    if slot and not (isinstance(build_id, str) and _BUILD_ID.fullmatch(build_id)):
        return body, None, maximum
    if not slot and "build_id" in body:
        return body, None, maximum
    query, timeout = body.get("query"), body.get("timeout_seconds", maximum)
    if not isinstance(query, str) or not query.strip() or len(query.encode("utf-8")) > settings.ontop_max_query_bytes:
        return body, None, maximum
    if not isinstance(timeout, int) or isinstance(timeout, bool) or not 1 <= timeout <= maximum:
        return body, None, maximum
    return body, query, timeout


def build_app(settings: Settings, manager: Manager) -> fastapi.FastAPI:
    mode = settings.ontop_mode
    allowed = require_caller(*settings.allowed_callers)
    session_dep = require_session(settings.session_audience)

    async def assignment_ok() -> bool:
        return manager.snapshot()["state"] != INVALID

    async def endpoint_ok() -> bool:
        state = manager.snapshot()["state"]
        return state == READY or (mode == "slot" and state == IDLE)

    app = create_app(settings, ready_checks={"assignment": assignment_ok, "endpoint": endpoint_ok})
    app.state.manager = manager
    client = httpx.AsyncClient(timeout=settings.ontop_query_timeout_seconds, trust_env=False)
    app.state.child_client = client

    @app.get("/v1/status")
    async def status(caller: Caller = Depends(allowed)) -> dict:
        return manager.snapshot()

    @app.post("/v1/sparql")
    async def sparql(request: Request, caller: Caller = Depends(allowed),
                     session: SessionClaims = Depends(session_dep)) -> Response:
        # Checks 1 to 3 ran in the two dependencies: the assertion (audience = own identity, cell,
        # method and path, replay), the allowed caller of this mode, the session token
        # (signature, type, issuer, times, cell, audience of this mode, holder).
        if mode == "slot":
            # 4: a build-test session from the builder, and only from it
            if (session.kind == "build_test") != (caller.identity == "projection-builder"):
                raise refuse(403, "session_kind_not_allowed", caller, kind=session.kind)
            # 5: the slot serves a build
            snap = manager.snapshot()
            if snap["state"] != READY:
                raise refuse(503, "slot_idle" if snap["state"] == IDLE else "slot_not_ready", caller,
                             state=snap["state"])
            # 6: the session is for what this slot serves
            for field in ("projection", "wall_scope", "region"):
                if getattr(session, field) != snap[field]:
                    raise refuse(403, "slot_assignment_mismatch", caller, field=field)
            if session.kind == "steward":
                raise refuse(403, "slot_assignment_mismatch", caller, field="kind")
            raw = await read_body(request, settings.ontop_max_query_bytes * 2 + 4096)
            body, query, timeout = parse_body(raw, settings)
            # 7: the build the caller believes it asks
            if isinstance(body, dict) and isinstance(body.get("build_id"), str) and body["build_id"] != snap["build_id"]:
                raise refuse(409, "build_identity_mismatch", caller)
        else:
            # 8: a steward session
            if session.kind != "steward" or session.flags.get("steward") is not True:
                raise refuse(403, "steward_session_required", caller, kind=session.kind)
            # 9: the all-walls endpoint wants an approved all-walls session, still in force
            if mode == "steward-allwalls" and not all_walls_approved(session):
                raise refuse(403, "all_walls_not_approved", caller)
            # 10: the endpoint serves
            snap = manager.snapshot()
            if snap["state"] != READY:
                raise refuse(503, "slot_not_ready", caller, state=snap["state"])
            raw = await read_body(request, settings.ontop_max_query_bytes * 2 + 4096)
            body, query, timeout = parse_body(raw, settings)
        # 11: shape and sizes
        if query is None:
            raise refuse(422, "validation_failed", caller)
        if not is_select_or_ask(query):
            raise refuse(422, "sparql_rejected", caller, reason="not_select_or_ask")
        return await forward(client, settings, manager, snap, query, timeout, caller)

    return app


def all_walls_approved(session: SessionClaims) -> bool:
    from ifp_common import clock

    flags = session.flags
    expiry = flags.get("all_walls_exp")
    basis = flags.get("all_walls_basis")
    if session.all_walls is not True or basis not in ("approval", "compliance_role"):
        return False
    if not isinstance(expiry, int) or isinstance(expiry, bool) or expiry <= int(clock.now().timestamp()):
        return False
    if basis == "approval" and not flags.get("approval_id"):
        return False
    return True


async def forward(client: httpx.AsyncClient, settings: Settings, manager: Manager, snap: dict,
                  query: str, timeout: int, caller: Caller) -> Response:
    """Send the query to the child and pass its SPARQL JSON result back unchanged."""
    limit = settings.ontop_max_result_bytes
    size = 0
    try:
        async with client.stream(
            "POST", manager.child.url, content=query.encode("utf-8"), timeout=timeout,
            headers={"Content-Type": "application/sparql-query", "Accept": RESULTS_JSON},
        ) as answer:
            if 400 <= answer.status_code < 500:
                raise refuse(422, "sparql_rejected", caller, child_status=answer.status_code)
            if answer.status_code != 200:
                raise refuse(502, "ontop_error", caller, child_status=answer.status_code)
            if not answer.headers.get("content-type", "").startswith(RESULTS_JSON):
                raise refuse(422, "sparql_rejected", caller, reason="not_a_result_set")
            chunks = []
            async for chunk in answer.aiter_bytes():
                size += len(chunk)
                if size > limit:
                    raise refuse(413, "result_too_large", caller)
                chunks.append(chunk)
    except httpx.TimeoutException:
        raise refuse(504, "query_timeout", caller) from None
    except httpx.HTTPError:
        raise refuse(502, "ontop_error", caller, reason="connection") from None
    after = manager.snapshot()
    if after["state"] != READY or after["generation"] != snap["generation"]:
        # Re-pointed while the query ran: the result belongs to a build the slot no longer serves.
        raise refuse(503, "slot_not_ready", caller, state=after["state"])
    log_event("query_served", generation=snap["generation"], result_bytes=size, caller=caller.identity)
    headers = {"X-IFP-Slot-Generation": str(snap["generation"])} if settings.ontop_mode == "slot" else {}
    return Response(content=b"".join(chunks), media_type=RESULTS_JSON, headers=headers)
