"""The HTTP side of the supervisor (api/ontop-supervisor.md, section 6).

POST /v1/sparql   admission checks 1 to 11 in the contract's order, then the child
GET  /v1/status   assertion only
GET  /healthz, GET /readyz   (ifp_common.health) with the checks "assignment" and "endpoint"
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

from . import child as child_module
from .manager import IDLE, INVALID, READY, Manager
from .settings import ALLOWED_CALLERS, SESSION_AUDIENCE, Settings

RESULTS_JSON = "application/sparql-results+json"
_BODY_FIELDS = {"query", "build_id", "timeout_seconds"}


def _refuse(status: int, code: str, message: str, caller: Caller) -> IfpError:
    log_event("admission_refused", "warning", code=code, caller=caller.identity)
    return IfpError(status, code, message)


async def _read_body(request: Request, limit: int) -> bytes | None:
    """The body, or None when it is longer than `limit`."""
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


def build_app(settings: Settings, manager: Manager) -> fastapi.FastAPI:
    mode = settings.ontop_mode
    allowed = require_caller(*ALLOWED_CALLERS[mode])
    session_dep = require_session(SESSION_AUDIENCE[mode])

    async def assignment_ok() -> bool:
        return manager.snapshot()["state"] != INVALID

    async def endpoint_ok() -> bool:
        return manager.snapshot()["state"] in (IDLE, READY)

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
        # Checks 1 to 3 ran in the dependencies (assertion, allowed caller, session token).
        if mode != "slot":
            raise IfpError(501, "not_implemented", "The steward endpoints are not built in this branch.")
        # 4: a build-test session from the builder, and only from it
        if (session.kind == "build_test") != (caller.identity == "projection-builder"):
            raise _refuse(403, "session_kind_not_allowed", "This kind of session is not accepted from this caller.", caller)
        # 5: the slot serves a build
        snap = manager.snapshot()
        if snap["state"] != READY:
            code = "slot_idle" if snap["state"] == IDLE else "slot_not_ready"
            raise _refuse(503, code, "The slot does not serve a build now.", caller)
        # 6: the session is for what this slot serves
        if (session.kind == "steward" or session.projection != snap["projection"]
                or session.wall_scope != snap["wall_scope"] or session.region != snap["region"]):
            raise _refuse(403, "slot_assignment_mismatch", "The session does not match what this slot serves.", caller)
        raw = await _read_body(request, settings.ontop_max_query_bytes * 2 + 4096)
        body = None
        if raw is not None:
            try:
                body = json.loads(raw)
            except ValueError:
                body = None
        # 7: the build the caller believes it asks
        if isinstance(body, dict) and isinstance(body.get("build_id"), str) and body["build_id"] != snap["build_id"]:
            raise _refuse(409, "build_identity_mismatch", "The slot serves another build.", caller)
        # 11: shape and sizes
        query, timeout = _validated(body, settings)
        if query is None:
            raise _refuse(422, "validation_failed", "The request body is not valid.", caller)
        if not is_select_or_ask(query):
            raise _refuse(422, "sparql_rejected", "Only SELECT and ASK queries are served.", caller)
        return await _forward(client, settings, manager, snap, query, timeout)

    return app


_PROLOGUE_ITEM = re.compile(r"\s*(?:#[^\n]*(?:\n|$)|PREFIX\s+[A-Za-z0-9_.-]*:\s*<[^<>\s]*>|BASE\s*<[^<>\s]*>)", re.I)
_QUERY_FORM = re.compile(r"\s*(SELECT|ASK)\b", re.I)


def is_select_or_ask(query: str) -> bool:
    """True if the query form after the prologue is SELECT or ASK. Ontop itself answers
    CONSTRUCT and DESCRIBE, and fails on updates with a server error; neither reaches it."""
    position = 0
    while True:
        match = _PROLOGUE_ITEM.match(query, position)
        if match is None or match.end() == position:
            break
        position = match.end()
    return _QUERY_FORM.match(query, position) is not None


def _validated(body: object, settings: Settings) -> tuple[str | None, int]:
    maximum = settings.ontop_query_timeout_seconds
    if not isinstance(body, dict) or set(body) - _BODY_FIELDS or "build_id" not in body:
        return None, maximum
    query, timeout = body.get("query"), body.get("timeout_seconds", maximum)
    if not isinstance(query, str) or not query.strip() or len(query.encode("utf-8")) > settings.ontop_max_query_bytes:
        return None, maximum
    if not isinstance(timeout, int) or isinstance(timeout, bool) or not 1 <= timeout <= maximum:
        return None, maximum
    return query, timeout


async def _forward(client: httpx.AsyncClient, settings: Settings, manager: Manager, snap: dict,
                   query: str, timeout: int) -> Response:
    limit = settings.ontop_max_result_bytes
    try:
        async with client.stream(
            "POST", child_module.child_url(), content=query.encode("utf-8"), timeout=timeout,
            headers={"Content-Type": "application/sparql-query", "Accept": RESULTS_JSON},
        ) as answer:
            if 400 <= answer.status_code < 500:
                raise IfpError(422, "sparql_rejected", "The query was not accepted.")
            if answer.status_code != 200:
                raise IfpError(502, "ontop_error", "The translator failed.")
            if not answer.headers.get("content-type", "").startswith(RESULTS_JSON):
                raise IfpError(422, "sparql_rejected", "Only SELECT and ASK queries are served.")
            chunks, size = [], 0
            async for chunk in answer.aiter_bytes():
                size += len(chunk)
                if size > limit:
                    raise IfpError(413, "result_too_large", "The result is too large.")
                chunks.append(chunk)
    except httpx.TimeoutException:
        raise IfpError(504, "query_timeout", "The query took too long.") from None
    except httpx.HTTPError:
        raise IfpError(502, "ontop_error", "The translator failed.") from None
    after = manager.snapshot()
    if after["state"] != READY or after["generation"] != snap["generation"]:
        raise IfpError(503, "slot_not_ready", "The slot changed while the query ran.")
    log_event("query_served", generation=snap["generation"], result_bytes=size)
    return Response(content=b"".join(chunks), media_type=RESULTS_JSON,
                    headers={"X-IFP-Slot-Generation": str(snap["generation"])})
