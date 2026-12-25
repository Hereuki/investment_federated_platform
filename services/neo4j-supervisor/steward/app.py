"""The HTTP side of the supervisor in steward mode (api/neo4j-supervisor.md, sections 6.2 to 6.4).

POST /v1/cypher   one steward query: admission checks 1 to 3 and 8 to 11, then guards 1 to 4
GET  /v1/status   the instance's state and the stamp of the copy it serves (assertion only)
GET  /healthz, GET /readyz   (ifp_common.health) with the checks "assignment" and "endpoint"

Admission, in order; every refusal ends before any text reaches Neo4j:
    1-2  service assertion, caller steward-query            (ifp_common.deps.require_caller)
    3    session token, audience neo4j-steward[-allwalls]   (ifp_common.deps.require_session)
    8    kind steward and flags.steward                     403 steward_session_required
    9    steward-allwalls: an approved all-walls session    403 all_walls_not_approved
    10   the state is ready                                  503 slot_idle, slot_loading, slot_not_ready
    11   body shape and sizes                                422 validation_failed
then, each refusing 422 cypher_rejected (the reason logged as a code, never the text):
    guard 1  the closed clause list (clauses.py)            clause_not_allowed, parse_failed
    guard 2  EXPLAIN reports query type r                    explain_failed, query_type_not_read
    guard 3  READ transaction, database neo4j
    guard 4  timeout 504 query_timeout; row_limit (truncated); answer size 413 result_too_large;
             the transaction memory limit (Neo4j refuses: 502 neo4j_error)
"""

from __future__ import annotations

import json
import time

import fastapi
from fastapi import Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from ifp_common.app import create_app
from ifp_common.assertion import Caller
from ifp_common.deps import require_caller, require_session
from ifp_common.errors import IfpError
from ifp_common.logging import log_event
from ifp_common.session import SessionClaims

from . import clauses
from .instance import DRAINING, FAILED, IDLE, LOADING, READY, Instance
from .queries import GuardRefused, QueryFailed, run_read
from .settings import ALLOWED_CALLERS, Settings

_BODY_FIELDS = {"query", "timeout_seconds", "row_limit"}
DEFAULT_ROW_LIMIT = 200
MAX_QUERY_CHARS = 8000

MESSAGES = {
    "steward_session_required": "This endpoint needs a steward session.",
    "all_walls_not_approved": "This endpoint needs an approved all-walls session.",
    "slot_idle": "This steward instance holds no copy yet.",
    "slot_loading": "This steward instance is loading a copy.",
    "slot_not_ready": "This steward instance is not ready to serve.",
    "validation_failed": "The request does not have the expected shape.",
    "cypher_rejected": ("Only one read-only query is allowed: MATCH, OPTIONAL MATCH, WHERE, WITH, UNWIND, RETURN, "
                        "ORDER BY, SKIP, LIMIT and EXISTS, COUNT or COLLECT subqueries."),
    "query_timeout": "The query took too long.",
    "result_too_large": "The result is too large.",
    "neo4j_error": "The steward copy failed to answer.",
}
NOT_SERVING = {IDLE: "slot_idle", LOADING: "slot_loading", DRAINING: "slot_not_ready", FAILED: "slot_not_ready"}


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


def parse_body(raw: bytes, settings: Settings) -> tuple[str, int, int] | None:
    try:
        body = json.loads(raw)
    except (ValueError, UnicodeDecodeError, RecursionError):
        return None
    if not isinstance(body, dict) or "query" not in body or set(body) - _BODY_FIELDS:
        return None
    query = body["query"]
    timeout = body.get("timeout_seconds", settings.query_timeout_seconds)
    row_limit = body.get("row_limit", min(DEFAULT_ROW_LIMIT, settings.steward_row_limit))
    if not isinstance(query, str) or not query.strip() or len(query) > MAX_QUERY_CHARS:
        return None
    for value, top in ((timeout, settings.query_timeout_seconds), (row_limit, settings.steward_row_limit)):
        if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= top:
            return None
    return query, timeout, row_limit


def build_app(settings: Settings, instance: Instance, *, read_access: str = "READ") -> fastapi.FastAPI:
    allowed = require_caller(*ALLOWED_CALLERS)
    session_dep = require_session(settings.session_audience)

    async def assignment_ok() -> bool:
        snap = instance.snapshot()
        return not (snap["state"] == FAILED and snap["reason"] == "copy_role_mismatch")

    async def endpoint_ok() -> bool:
        return instance.snapshot()["state"] in (IDLE, LOADING, DRAINING, READY)

    app = create_app(settings, ready_checks={"assignment": assignment_ok, "endpoint": endpoint_ok})
    app.state.instance = instance

    @app.get("/v1/status")
    async def status(caller: Caller = Depends(allowed)) -> dict:
        return instance.snapshot()

    @app.post("/v1/cypher")
    async def cypher(request: Request, caller: Caller = Depends(allowed),
                     session: SessionClaims = Depends(session_dep)):
        if session.kind != "steward" or session.flags.get("steward") is not True:              # 8
            raise refuse(403, "steward_session_required", caller, kind=session.kind)
        if settings.neo4j_mode == "steward-allwalls" and not all_walls_approved(session):      # 9
            raise refuse(403, "all_walls_not_approved", caller)
        state = instance.snapshot()["state"]
        if state != READY:                                                                       # 10
            raise refuse(503, NOT_SERVING.get(state, "slot_not_ready"), caller, state=state)
        raw = await read_limited(request, settings.run_max_body_bytes)
        parsed = parse_body(raw, settings) if raw is not None else None                        # 11
        if parsed is None:
            raise refuse(422, "validation_failed", caller)
        query, timeout, row_limit = parsed
        try:
            checked = clauses.check(query, max_chars=MAX_QUERY_CHARS)                          # guard 1
        except clauses.Refused as why:
            raise refuse(422, "cypher_rejected", caller, guard=1, reason=why.reason, rule=why.rule,
                         word=why.word) from None
        started = time.monotonic()
        with instance.admitted() as held:
            if held is None:
                raise refuse(503, "slot_not_ready", caller, state=instance.snapshot()["state"])
            driver, loaded_at = held
            try:                                                                              # guards 2 to 4
                answer = await run_in_threadpool(
                    run_read, driver, query, timeout_seconds=timeout, row_limit=row_limit,
                    max_bytes=settings.run_max_result_bytes, read_access=read_access)
            except GuardRefused as why:
                raise refuse(422, "cypher_rejected", caller, guard=2, reason=why.rule) from None
            except QueryFailed as failed:
                if failed.kind == "timeout":
                    raise refuse(504, "query_timeout", caller, neo4j_code=failed.code) from None
                if failed.kind == "too_large":
                    raise refuse(413, "result_too_large", caller) from None
                if failed.kind == "client":
                    raise refuse(422, "cypher_rejected", caller, guard=3, reason="neo4j_refused",
                                 neo4j_code=failed.code) from None
                raise refuse(502, "neo4j_error", caller, neo4j_code=failed.code) from None
        after = instance.snapshot()
        stamp = after["load_stamp"]
        if after["state"] not in (READY, DRAINING) or stamp is None or stamp["loaded_at"] != loaded_at:
            # Reloaded while the query ran: the rows belong to a copy this instance no longer holds.
            raise refuse(503, "slot_not_ready", caller, state=after["state"])
        log_event("query_served", caller=caller.identity, rows=len(answer["rows"]), truncated=answer["truncated"],
                  result_bytes=answer["bytes"], ms=int((time.monotonic() - started) * 1000), guard1=checked.parser)
        return JSONResponse({"columns": answer["columns"], "rows": answer["rows"], "truncated": answer["truncated"],
                             "load_stamp": stamp})

    return app


async def read_limited(request: Request, limit: int) -> bytes | None:
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            return None
        chunks.append(chunk)
    return b"".join(chunks)
