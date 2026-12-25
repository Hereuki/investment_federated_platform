"""The HTTP side of the supervisor in steward mode.

POST /v1/cypher   one steward query: admission S1 to S6, then guards 1 to 4, in this order
GET  /v1/status   the instance's state and the stamp of the copy it serves (steward-query only)
GET  /healthz, GET /readyz   (ifp_common.health) with the check "copy"

Admission, in order; every refusal ends before any text reaches Neo4j:
    S1  service assertion, caller steward-query             (ifp_common.deps.require_caller)
    S2  session token, audience neo4j-steward[-allwalls]    (here: the Ontop name accepted until 54)
    S3  a steward session (kind steward, flags.steward)     403 steward_session_required
    S4  allwalls instances: an approved all-walls session   403 all_walls_not_approved
        still in force (basis approval or compliance_role, all_walls_exp ahead)
    S5  the instance serves a copy and admits queries       503 steward_not_ready
    S6  the body: query, timeout_seconds, row_cap; nothing  422 validation_failed
        else
then
    guard 1  the closed clause list (clauses.py)            422 cypher_rejected
    guard 2  EXPLAIN reports query type r                    422 cypher_rejected
    guard 3  READ transaction, database neo4j
    guard 4  timeout 504 query_timeout; memory or size 413 result_too_large; row cap (truncated)

Refusals are logged with their code and rule, never with the query text or a token: the text
goes to audit-service only (steward-query writes it into query.opened).
"""

from __future__ import annotations

import json
import time

import fastapi
from fastapi import Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from ifp_common import session as session_module
from ifp_common.app import create_app
from ifp_common.assertion import Caller
from ifp_common.deps import bearer_token, caller_of, keyset_of, require_caller
from ifp_common.errors import IfpError
from ifp_common.logging import log_event
from ifp_common.session import SessionClaims

from . import clauses
from .instance import READY, Instance
from .queries import GuardRefused, QueryFailed, run_read
from .settings import ALLOWED_CALLERS, Settings

_BODY_FIELDS = {"query", "timeout_seconds", "row_cap"}

MESSAGES = {
    "steward_session_required": "This endpoint needs a steward session.",
    "all_walls_not_approved": "This endpoint needs an approved all-walls session.",
    "steward_not_ready": "This steward copy is not ready to serve.",
    "validation_failed": "The request does not have the expected shape.",
    "cypher_rejected": ("Only one read-only query is allowed: MATCH, OPTIONAL MATCH, WHERE, WITH, UNWIND, RETURN, "
                        "ORDER BY, SKIP, LIMIT and EXISTS, COUNT or COLLECT subqueries."),
    "query_timeout": "The query took too long.",
    "result_too_large": "The result is too large.",
    "neo4j_error": "The steward copy failed to answer.",
}


def refuse(status: int, code: str, caller: Caller | None, **detail) -> IfpError:
    log_event("admission_refused", "warning", code=code, caller=caller.identity if caller else None, **detail)
    return IfpError(status, code, MESSAGES[code])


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


def require_steward_session(audiences: tuple[str, ...]):
    """Check S2: the session token, for the first of `audiences` it names (the new audience
    first; the Ontop audience is accepted only until branch 54)."""

    async def dependency(request: Request) -> SessionClaims:
        caller = await caller_of(request)
        token, well_formed = bearer_token(request)
        if not well_formed:
            raise refuse_session(caller, IfpError(401, "session_invalid", session_module.INVALID_MESSAGE))
        last: IfpError | None = None
        for audience in audiences:
            try:
                return session_module.verify_session_token(
                    token, audience, keyset_of(request.app), caller,
                    cell=request.app.state.settings.ifp_cell,
                    scopes=getattr(request.app.state, "wall_scopes", None))
            except IfpError as error:
                last = error
                if error.code != "session_wrong_audience":
                    break
        raise refuse_session(caller, last)

    return dependency


def refuse_session(caller: Caller, error: IfpError) -> IfpError:
    log_event("session_refused", "warning", code=error.code, caller=caller.identity)
    return error


def parse_body(raw: bytes, settings: Settings) -> tuple[str, int, int] | None:
    try:
        body = json.loads(raw)
    except (ValueError, UnicodeDecodeError, RecursionError):
        return None
    if not isinstance(body, dict) or "query" not in body or set(body) - _BODY_FIELDS:
        return None
    query = body["query"]
    timeout = body.get("timeout_seconds", settings.steward_query_timeout_seconds)
    row_cap = body.get("row_cap", settings.steward_row_cap)
    if not isinstance(query, str) or not query.strip() or len(query) > settings.steward_max_query_chars:
        return None
    for value, top in ((timeout, settings.steward_query_timeout_seconds), (row_cap, settings.steward_row_cap)):
        if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= top:
            return None
    return query, timeout, row_cap


def build_app(settings: Settings, instance: Instance, *, read_access: str = "READ") -> fastapi.FastAPI:
    allowed = require_caller(*ALLOWED_CALLERS)
    session_dep = require_steward_session(settings.session_audiences)

    async def copy_ok() -> bool:
        return instance.snapshot()["state"] == READY

    app = create_app(settings, ready_checks={"copy": copy_ok})
    app.state.instance = instance

    @app.get("/v1/status")
    async def status(caller: Caller = Depends(allowed)) -> dict:
        return instance.snapshot()

    @app.post("/v1/cypher")
    async def cypher(request: Request, caller: Caller = Depends(allowed),
                     session: SessionClaims = Depends(session_dep)):
        if session.kind != "steward" or session.flags.get("steward") is not True:             # S3
            raise refuse(403, "steward_session_required", caller, kind=session.kind)
        if settings.supervisor_mode == "steward-allwalls" and not all_walls_approved(session):  # S4
            raise refuse(403, "all_walls_not_approved", caller)
        snap = instance.snapshot()
        if snap["state"] != READY or not snap["accepting"]:                                     # S5
            raise refuse(503, "steward_not_ready", caller, state=snap["state"])
        raw = await read_limited(request, settings.steward_max_query_chars * 6 + 1024)
        parsed = parse_body(raw, settings) if raw is not None else None                        # S6
        if parsed is None:
            raise refuse(422, "validation_failed", caller)
        query, timeout, row_cap = parsed
        try:
            checked = clauses.check(query, max_chars=settings.steward_max_query_chars)       # guard 1
        except clauses.Refused as why:
            raise refuse(422, "cypher_rejected", caller, guard=1, rule=why.rule, word=why.word) from None
        started = time.monotonic()
        with instance.admitted() as held:
            if held is None:
                raise refuse(503, "steward_not_ready", caller, state=instance.snapshot()["state"])
            driver, generation = held
            try:                                                                              # guards 2 to 4
                answer = await run_in_threadpool(
                    run_read, driver, query, timeout_seconds=timeout, row_cap=row_cap,
                    max_bytes=settings.steward_max_result_bytes, read_access=read_access)
            except GuardRefused as why:
                raise refuse(422, "cypher_rejected", caller, guard=2, rule=why.rule) from None
            except QueryFailed as failed:
                if failed.kind == "timeout":
                    raise refuse(504, "query_timeout", caller, neo4j_code=failed.code) from None
                if failed.kind in ("memory", "too_large"):
                    raise refuse(413, "result_too_large", caller, neo4j_code=failed.code) from None
                if failed.kind == "client":
                    raise refuse(422, "cypher_rejected", caller, guard=3, neo4j_code=failed.code) from None
                raise refuse(502, "neo4j_error", caller, neo4j_code=failed.code) from None
        after = instance.snapshot()
        if after["generation"] != generation:
            raise refuse(503, "steward_not_ready", caller, state=after["state"])
        log_event("query_served", caller=caller.identity, rows=len(answer["rows"]), truncated=answer["truncated"],
                  result_bytes=answer["bytes"], ms=int((time.monotonic() - started) * 1000), guard1=checked.parser)
        return JSONResponse({
            "columns": answer["columns"], "rows": answer["rows"], "truncated": answer["truncated"],
            "query_type": "r", "instance": settings.instance, "load": after["load"],
        })

    return app


async def read_limited(request: Request, limit: int) -> bytes | None:
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            return None
        chunks.append(chunk)
    return b"".join(chunks)
