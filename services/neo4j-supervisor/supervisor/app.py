"""The HTTP side of the Neo4j supervisor, slot mode (drawing 07: "POST /v1/run by template id
only: admission checks 1 to 7 unchanged").

POST /v1/run      admission checks 1 to 7 in the order of the Ontop supervisor; then the template
GET  /v1/status   the assertion only (an allowed caller), for the builder and the registry
GET  /healthz, GET /readyz   (ifp_common.health) with the checks "assignment" and "endpoint"

Every other path is 404 not_found; Neo4j itself listens on the loopback address only.

After admission: the template id must be in the release (else 404 template_not_found); a body
that carries Cypher text, or any field but the four, is refused (422 validation_failed); the
parameters must fit the template (422 parameter_mismatch). Only the compiled Cypher baked into
the image runs, with every value bound as a parameter; $deny lives only inside this call.

The transaction ends at the budget: the server's own timeout ends it; if no answer has come by
the budget + margin + GDS lag, the supervisor terminates it itself and waits for the end; if
the end still cannot be confirmed, it kills the JVM. Only then does it answer, so the caller's
algorithm lock is released after the end: every answer of a call that started a transaction
carries "X-IFP-Transaction: ended". A per-request projection ($_graph) is dropped in finally;
the sweeper drops any that is left.

Refusals are logged as "admission_refused" with the code and the caller, never with the
parameters, the deny list, a token or Cypher text.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
import re
import secrets

import fastapi
from fastapi import Depends, Request
from fastapi.responses import JSONResponse

from ifp_common import deps
from ifp_common import session as session_module
from ifp_common.app import create_app
from ifp_common.assertion import Caller
from ifp_common.deps import require_caller
from ifp_common.errors import IfpError, error_body
from ifp_common.logging import log_event
from ifp_common.session import SessionClaims

from . import graph as graph_module
from .manager import IDLE, INVALID, READY, Manager
from .settings import Settings
from .templates import PLATFORM_CONTRACT, Release, check_parameters

_BODY_FIELDS = {"template_id", "parameters", "build_id", "timeout_seconds"}
# A body naming one of these carries query text: refused, whatever else it holds.
_TEXT_FIELDS = {"query", "cypher", "statement", "statements", "text"}
_BUILD_ID = re.compile(r"^b_[0-9a-f]{32}$")
ENDED = {"X-IFP-Transaction": "ended"}

MESSAGES = {
    "session_kind_not_allowed": "This kind of session is not accepted from this caller.",
    "slot_idle": "The slot serves no build.",
    "slot_not_ready": "The slot is not ready to serve.",
    "slot_assignment_mismatch": "The session does not match what this slot serves.",
    "build_identity_mismatch": "The slot serves another build.",
    "validation_failed": "The request does not have the expected shape.",
    "template_not_found": "No such template in this release.",
    "parameter_mismatch": "The parameters do not fit the template.",
    "cypher_rejected": "The query was not accepted.",
    "neo4j_error": "The graph engine failed.",
    "query_timeout": "The query took too long.",
    "result_too_large": "The result is too large.",
}


def refuse(status: int, code: str, caller: Caller, **detail) -> IfpError:
    log_event("admission_refused", "warning", code=code, caller=caller.identity, **detail)
    return IfpError(status, code, MESSAGES[code])


def after_run(status: int, code: str, caller: Caller, **detail) -> JSONResponse:
    """An error of a call that started a transaction: the end is confirmed in the header."""
    log_event("run_refused", "warning", code=code, caller=caller.identity, **detail)
    return JSONResponse(status_code=status, content=error_body(code, MESSAGES[code]), headers=dict(ENDED))


async def read_body(request: Request, limit: int) -> bytes | None:
    """The body, or None when it is longer than `limit` bytes."""
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


def parse_body(raw: bytes | None, settings: Settings) -> tuple[dict | None, str | None, int]:
    """(the body as an object or None, the reason it is refused or None, the timeout)."""
    maximum = settings.neo4j_query_timeout_seconds
    if raw is None:
        return None, "too_large", maximum
    try:
        body = json.loads(raw)
    except ValueError:
        return None, "not_json", maximum
    if not isinstance(body, dict):
        return None, "not_an_object", maximum
    if set(body) & _TEXT_FIELDS:
        return body, "cypher_text", maximum
    if set(body) - _BODY_FIELDS:
        return body, "unknown_field", maximum
    if not (isinstance(body.get("build_id"), str) and _BUILD_ID.fullmatch(body["build_id"])):
        return body, "build_id", maximum
    if not isinstance(body.get("template_id"), str):
        return body, "template_id", maximum
    if not isinstance(body.get("parameters", {}), dict):
        return body, "parameters", maximum
    timeout = body.get("timeout_seconds", maximum)
    if not isinstance(timeout, int) or isinstance(timeout, bool) or not 1 <= timeout <= maximum:
        return body, "timeout_seconds", maximum
    return body, None, timeout


def require_session_any(audiences: tuple[str, ...]):
    """Checks 1 to 6 of tokens.md 3.3 with any of the slot's session audiences (the cut-over
    from "ontop-slot" to "graph-slot", drawing 07 note 3)."""
    if len(audiences) == 1:
        return deps.require_session(audiences[0])

    async def dependency(request: Request) -> SessionClaims:
        caller = await deps.caller_of(request)
        if not deps._route_has_allow_list(request):
            error = IfpError(403, "caller_not_allowed", "The caller is not allowed.")
            await deps._refused(request, "assertion", error, caller=caller)
            raise error
        token, well_formed = deps.bearer_token(request)
        _, cell = deps._identity_and_cell(request.app)
        last: IfpError | None = None
        try:
            if not well_formed:
                raise IfpError(401, "session_invalid", session_module.INVALID_MESSAGE)
            for audience in audiences:
                try:
                    return session_module.verify_session_token(
                        token, audience, deps.keyset_of(request.app), caller, cell=cell,
                        scopes=getattr(request.app.state, "wall_scopes", None))
                except IfpError as error:
                    if error.code != "session_wrong_audience":
                        raise
                    last = error
            raise last
        except IfpError as error:
            await deps._refused(request, "session", error, caller=caller)
            raise

    return dependency


def build_app(settings: Settings, manager: Manager, release: Release | None = None) -> fastapi.FastAPI:
    allowed = require_caller(*settings.allowed_callers)
    session_dep = require_session_any(settings.session_audiences)
    release = release if release is not None else Release(settings.templates_dir)
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=settings.neo4j_pool_max, thread_name_prefix="run")

    async def assignment_ok() -> bool:
        return manager.snapshot()["state"] != INVALID

    async def endpoint_ok() -> bool:
        return manager.snapshot()["state"] in (READY, IDLE)

    app = create_app(settings, ready_checks={"assignment": assignment_ok, "endpoint": endpoint_ok})
    app.state.manager = manager
    app.state.release = release
    app.state.executor = executor

    @app.get("/v1/status")
    async def status(caller: Caller = Depends(allowed)) -> dict:
        return manager.snapshot()

    @app.post("/v1/run")
    async def run(request: Request, caller: Caller = Depends(allowed),
                  session: SessionClaims = Depends(session_dep)):
        # Checks 1 to 3 ran in the two dependencies: the assertion (audience = own identity, cell,
        # method and path, replay), the allowed caller, the session token (signature, type,
        # issuer, times, cell, audience, holder).
        # 4: a build-test session from the builder, and only from it
        if (session.kind == "build_test") != (caller.identity == "projection-builder"):
            raise refuse(403, "session_kind_not_allowed", caller, kind=session.kind)
        # 5: the slot serves a build: its load reached step 7
        snap = manager.snapshot()
        if snap["state"] != READY:
            raise refuse(503, "slot_idle" if snap["state"] == IDLE else "slot_not_ready", caller, state=snap["state"])
        # 6: the session is for what this slot serves
        for field in ("projection", "wall_scope", "region"):
            if getattr(session, field) != snap[field]:
                raise refuse(403, "slot_assignment_mismatch", caller, field=field)
        if session.kind == "steward":
            raise refuse(403, "slot_assignment_mismatch", caller, field="kind")
        raw = await read_body(request, settings.neo4j_max_request_bytes)
        body, problem, timeout = parse_body(raw, settings)
        # 7: the build the caller believes it asks
        claimed = body.get("build_id") if isinstance(body, dict) else None
        if isinstance(claimed, str) and _BUILD_ID.fullmatch(claimed) and claimed != snap["build_id"]:
            raise refuse(409, "build_identity_mismatch", caller)
        # the shape: no Cypher text, only the four fields
        if problem is not None:
            raise refuse(422, "validation_failed", caller, reason=problem)
        template = release.get(body["template_id"])
        if template is None:
            raise refuse(404, "template_not_found", caller, reason="not_in_release")
        # a build test runs platform templates only; every other session its own contract's
        expected = PLATFORM_CONTRACT if session.kind == "build_test" else session.contract
        if template.contract != expected:
            raise refuse(404, "template_not_found", caller, reason="other_contract")
        parameters = body.get("parameters", {})
        reason = check_parameters(template, parameters, settings.neo4j_max_deny)
        if reason is not None:
            raise refuse(422, "parameter_mismatch", caller, reason=reason, template=template.template_id)
        return await execute(template, parameters, timeout, snap, caller)

    async def execute(template, parameters: dict, timeout: int, snap: dict, caller: Caller):
        graph = manager.serving(snap["generation"])
        if graph is None:
            raise refuse(503, "slot_not_ready", caller, state="changed")
        run_id = "run_" + secrets.token_hex(16)
        graph_name = ("g_" + secrets.token_hex(16)) if template.uses_graph else None
        bound = dict(parameters)
        bound.update(_build_id=snap["build_id"], _projection=snap["projection"], _wall_scope=snap["wall_scope"],
                     _region=snap["region"], _graph=graph_name)
        if graph_name:
            manager.track(graph_name)
        future = executor.submit(graph.run, template.statements, bound, timeout=float(timeout), run_id=run_id,
                                 max_bytes=settings.neo4j_max_result_bytes)
        try:
            wait = timeout + settings.neo4j_timeout_margin_seconds + settings.neo4j_gds_lag_seconds
            try:
                columns, rows = await asyncio.wait_for(asyncio.wrap_future(future), wait)
            except asyncio.TimeoutError:
                await asyncio.to_thread(end_transaction, graph, run_id, future)
                return after_run(504, "query_timeout", caller, ended_by="supervisor", template=template.template_id)
            except graph_module.RunTimeout:
                return after_run(504, "query_timeout", caller, ended_by="server", template=template.template_id)
            except graph_module.RunRejected as error:
                return after_run(422, "cypher_rejected", caller, neo4j_code=error.code, template=template.template_id)
            except graph_module.ResultTooLarge:
                return after_run(413, "result_too_large", caller, template=template.template_id)
            except graph_module.ResultNotScalar:
                return after_run(502, "neo4j_error", caller, reason="result_not_scalar", template=template.template_id)
            except graph_module.RunFailed as error:
                return after_run(502, "neo4j_error", caller, neo4j_code=error.code, template=template.template_id)
        finally:
            if graph_name:
                await asyncio.to_thread(manager.drop, graph, graph_name)
        after = manager.snapshot()
        if after["state"] != READY or after["generation"] != snap["generation"]:
            # Re-pointed while the call ran: the rows belong to a build the slot no longer serves.
            return after_run(503, "slot_not_ready", caller, state=after["state"])
        log_event("run_served", template=template.template_id, rows=len(rows), generation=snap["generation"],
                  caller=caller.identity)
        return JSONResponse(
            content={"columns": columns, "rows": rows, "row_count": len(rows),
                     "build_id": snap["build_id"], "generation": snap["generation"]},
            headers=dict(ENDED, **{"X-IFP-Slot-Generation": str(snap["generation"])}))

    def end_transaction(graph, run_id: str, future: concurrent.futures.Future) -> None:
        """No answer by the budget + margin + lag: end the transaction and confirm it."""
        if future.cancel():
            return                     # it never started (queued behind the pool)
        try:
            graph.terminate(run_id)
        except Exception as exc:
            log_event("terminate_failed", "warning", exception=type(exc).__name__)
        try:
            future.result(timeout=settings.neo4j_confirm_seconds)
            return
        except concurrent.futures.TimeoutError:
            pass
        except Exception:
            return                     # it ended with an error: ended
        # Not confirmed: kill the JVM, which ends every transaction it holds.
        manager.kill_child("transaction_not_ended")
        try:
            future.result(timeout=settings.neo4j_confirm_seconds)
        except Exception:
            pass

    return app
