"""The HTTP side of the Neo4j supervisor, slot mode (api/neo4j-supervisor.md, section 6).

POST /v1/run      admission checks 1 to 10 in the contract's order; then the compiled template
POST /v1/plan     checks 1 to 7 alike, then a query plan compiled here (docs/contracts/query-plans.md,
                  api/neo4j-supervisor.md 6.4): the plan is data, the Cypher is written by this
                  service from the release's vocabulary and checked by the parser and EXPLAIN
GET  /v1/status   the assertion only (an allowed caller), for the builder and the registry
GET  /healthz, GET /readyz   (ifp_common.health) with the checks "assignment" and "endpoint"

Every other path is 404 not_found; Neo4j itself listens on the loopback address only.

Ending a call and confirming it: every transaction of a call has a server-side timeout (the
call's time). The supervisor waits for the worker that runs the call; if it has not returned
shortly after the call's time, it terminates the call's transactions itself; if it still has
not returned RUN_CONFIRM_SECONDS later, it stops Neo4j (every transaction then ends) and
answers 503 run_unconfirmed. So an answer is never given while a transaction of the call runs:
`ended_confirmed: true`. A per-request projection ($_graph) is dropped in finally; the sweeper
drops any that is left.

Refusals are logged as "admission_refused" with the code and the caller, never with the
parameters, the deny list, a token or query text.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
import re
import secrets
import time

import fastapi
from fastapi import Depends, Request
from fastapi.responses import JSONResponse

from ifp_common.app import create_app
from ifp_common.assertion import Caller
from ifp_common.deps import require_caller, require_session
from ifp_common.errors import IfpError
from ifp_common.logging import log_event
from ifp_common.session import SessionClaims, slot_audience_check

from . import runner
from .manager import IDLE, INVALID, LOADING, READY, Manager
from .release import PLATFORM_OPEN, Release, Template, check_parameters
from .settings import Settings

_BODY_FIELDS = {"template_id", "build_id", "parameters", "deny", "timeout_seconds"}
_PLAN_FIELDS = {"build_id", "plan", "deny", "timeout_seconds"}
_TEXT_FIELDS = {"query", "cypher", "statement"}
_BUILD_ID = re.compile(r"^b_[0-9a-f]{32}$")
STARTED_EPSILON_SECONDS = 1.0   # after the call's time, before the supervisor terminates it itself
WORKERS = 8

MESSAGES = {
    "session_kind_not_allowed": "This kind of session is not accepted from this caller.",
    "session_wrong_audience": "The session was not issued for this service.",
    "slot_idle": "The slot serves no build.",
    "slot_loading": "The slot is loading a build.",
    "slot_not_ready": "The slot is not ready to serve.",
    "slot_assignment_mismatch": "The session does not match what this slot serves.",
    "build_identity_mismatch": "The slot serves another build.",
    "cypher_not_accepted": "A slot runs compiled templates only.",
    "validation_failed": "The request does not have the expected shape.",
    "template_not_found": "No such template in this release.",
    "caller_not_allowed": "The caller is not allowed.",
    "query_timeout": "The query took too long.",
    "operation_budget_spent": "The operation did not finish within its budget.",
    "algorithm_too_large": "The algorithm's input is larger than its size rule allows.",
    "result_too_large": "The result is too large.",
    "neo4j_error": "The graph engine failed.",
    "run_unconfirmed": "The graph engine did not confirm the end of the call; it was stopped.",
    "internal_error": "An internal error occurred.",
    "not_found": "This contract has no query plans in this release.",
    "plan_invalid": "The query plan is not valid for this contract.",
    "plan_not_compiled": "The query plan could not be compiled to a read-only query.",
}


def refuse(status: int, code: str, caller: Caller, **detail) -> IfpError:
    log_event("admission_refused", "warning", code=code, caller=caller.identity, **detail)
    return IfpError(status, code, MESSAGES[code])


async def read_body(request: Request, limit: int) -> bytes | None:
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


def parse_body(raw: bytes | None) -> tuple[dict | None, str | None]:
    """(the body as an object or None, the problem or None)."""
    if raw is None:
        return None, "too_large"
    try:
        body = json.loads(raw)
    except ValueError:
        return None, "not_json"
    if not isinstance(body, dict):
        return None, "not_an_object"
    if set(body) & _TEXT_FIELDS:
        return body, "cypher_text"
    if set(body) - _BODY_FIELDS:
        return body, "unknown_field"
    if not (isinstance(body.get("build_id"), str) and _BUILD_ID.fullmatch(body["build_id"])):
        return body, "build_id"
    if not isinstance(body.get("template_id"), str) or not isinstance(body.get("parameters"), dict):
        return body, "shape"
    return body, None


def build_app(settings: Settings, manager: Manager, release: Release,
              started_at: float | None = None) -> fastapi.FastAPI:
    allowed = require_caller(*settings.allowed_callers)
    session_dep = require_session(settings.session_audience)
    # The supervisor's own start: a token of the former slot audience "ontop-slot" is accepted
    # only if it expires at most 900 s after it (tokens.md 3.2). No setting holds a date.
    started = time.time() if started_at is None else started_at
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="run")

    async def assignment_ok() -> bool:
        return manager.snapshot()["state"] != INVALID

    async def endpoint_ok() -> bool:
        return manager.snapshot()["state"] in (IDLE, LOADING, READY)

    app = create_app(settings, ready_checks={"assignment": assignment_ok, "endpoint": endpoint_ok})
    app.state.manager = manager
    app.state.release = release
    app.state.executor = executor

    @app.get("/v1/status")
    async def status(caller: Caller = Depends(allowed)) -> dict:
        return manager.snapshot()

    def admit(caller: Caller, session: SessionClaims) -> dict:
        """Checks 3 to 6 of both routes; the slot's snapshot."""
        # 3, the audience: "graph-slot"; "ontop-slot" alone only within its window
        try:
            slot_audience_check(session, started)
        except IfpError:
            raise refuse(403, "session_wrong_audience", caller) from None
        # 4: a build-test session from the builder, and only from it
        if (session.kind == "build_test") != (caller.identity == "projection-builder"):
            raise refuse(403, "session_kind_not_allowed", caller, kind=session.kind)
        # 5: the slot serves a build (its load reached step 7)
        snap = manager.snapshot()
        if snap["state"] != READY:
            code = {IDLE: "slot_idle", LOADING: "slot_loading"}.get(snap["state"], "slot_not_ready")
            raise refuse(503, code, caller, state=snap["state"])
        # 6: the session is for what this slot serves
        for field in ("projection", "wall_scope", "region"):
            if getattr(session, field) != snap[field]:
                raise refuse(403, "slot_assignment_mismatch", caller, field=field)
        if session.kind == "steward":
            raise refuse(403, "slot_assignment_mismatch", caller, field="kind")
        return snap

    @app.post("/v1/run")
    async def run(request: Request, caller: Caller = Depends(allowed),
                  session: SessionClaims = Depends(session_dep)):
        # Checks 1 to 3 ran in the two dependencies: the assertion (audience = own identity, cell,
        # method and path, replay), the allowed caller, the session token.
        snap = admit(caller, session)
        raw = await read_body(request, settings.run_max_body_bytes)
        body, problem = parse_body(raw)
        # 7: the build the caller believes it asks
        claimed = body.get("build_id") if isinstance(body, dict) else None
        if isinstance(claimed, str) and _BUILD_ID.fullmatch(claimed) and claimed != snap["build_id"]:
            raise refuse(409, "build_identity_mismatch", caller)
        # 8: no Cypher text; no key the contract does not name
        if problem == "cypher_text":
            raise refuse(422, "cypher_not_accepted", caller)
        if problem is not None:
            raise refuse(422, "validation_failed", caller, reason=problem)
        # 9: a compiled template of the release with neo4j in engines; _platform rules
        template = release.get(body["template_id"])
        if template is None:
            raise refuse(404, "template_not_found", caller)
        if template.platform and template.template_id not in PLATFORM_OPEN and session.kind != "build_test":
            raise refuse(403, "caller_not_allowed", caller, template=template.template_id)
        # 10: parameters, deny and the timeout
        reason = check_parameters(template, body["parameters"])
        if reason is None and ("deny" in body) != template.deny:
            reason = "deny"
        if reason is None and template.deny and not (
                isinstance(body["deny"], list) and all(isinstance(d, str) and 0 < len(d) <= 256 for d in body["deny"])):
            reason = "deny"
        maximum = settings.query_timeout_seconds if template.kind == "graph" else release.budget
        timeout = body.get("timeout_seconds", maximum)
        if reason is None and (not isinstance(timeout, int) or isinstance(timeout, bool) or not 1 <= timeout <= maximum):
            reason = "timeout_seconds"
        if reason is not None:
            raise refuse(422, "validation_failed", caller, reason=reason, template=template.template_id)
        return await execute(template, body, session, timeout, snap, caller)

    @app.post("/v1/plan")
    async def plan(request: Request, caller: Caller = Depends(allowed),
                   session: SessionClaims = Depends(session_dep)):
        """A query plan (docs/contracts/query-plans.md): checks 1 to 7 as /v1/run, then the plan
        checked and compiled with this release's vocabulary, the text checked by the parser
        (in compile_plan) and by EXPLAIN, then run as a compiled graph template."""
        from ifp_common import query_plan

        snap = admit(caller, session)
        if session.kind == "build_test":
            raise refuse(403, "session_kind_not_allowed", caller, kind=session.kind)
        raw = await read_body(request, settings.run_max_body_bytes)
        body, problem = None, None
        if raw is None:
            problem = "too_large"
        else:
            try:
                body = json.loads(raw)
            except ValueError:
                problem = "not_json"
        if problem is None and not isinstance(body, dict):
            problem = "not_an_object"
        claimed = body.get("build_id") if isinstance(body, dict) else None
        if isinstance(claimed, str) and _BUILD_ID.fullmatch(claimed) and claimed != snap["build_id"]:
            raise refuse(409, "build_identity_mismatch", caller)
        if problem is None and set(body) & _TEXT_FIELDS:
            raise refuse(422, "cypher_not_accepted", caller)
        if problem is None and (set(body) - _PLAN_FIELDS or not {"build_id", "plan", "deny"} <= set(body)):
            problem = "shape"
        if problem is None and not (isinstance(claimed, str) and _BUILD_ID.fullmatch(claimed)):
            problem = "build_id"
        if problem is None and not (isinstance(body["deny"], list) and len(body["deny"]) <= 100000
                                    and all(isinstance(d, str) and 0 < len(d) <= 256 for d in body["deny"])):
            problem = "deny"
        timeout = body.get("timeout_seconds", settings.query_timeout_seconds) if problem is None else None
        if problem is None and (not isinstance(timeout, int) or isinstance(timeout, bool)
                                or not 1 <= timeout <= settings.query_timeout_seconds):
            problem = "timeout_seconds"
        if problem is not None:
            raise refuse(422, "validation_failed", caller, reason=problem)
        vocab = release.vocabularies.get(session.contract or "")
        if vocab is None:
            raise refuse(404, "not_found", caller)
        try:
            canonical = query_plan.check(body["plan"], vocab)
        except query_plan.PlanInvalid as error:
            log_event("admission_refused", "warning", code="plan_invalid", caller=caller.identity, reason=error.reason)
            content = IfpError(422, "plan_invalid", MESSAGES["plan_invalid"]).body()
            content["error"]["detail"] = {"reason": error.reason}
            return JSONResponse(status_code=422, content=content)
        try:
            compiled, bound = query_plan.compile_plan(canonical, vocab)
        except ValueError:
            raise refuse(422, "plan_not_compiled", caller, reason="guard") from None
        graph = manager.serving(snap["generation"])
        if graph is None:
            raise refuse(503, "slot_not_ready", caller, state="changed")
        explain_bound = dict(bound, _build_id=body["build_id"], _projection=session.projection,
                             _wall_scope=session.wall_scope, _region=session.region, deny=body["deny"])
        from . import graph as graph_module

        try:
            await asyncio.to_thread(graph.explain_read_only, compiled["cypher"], explain_bound)
        except graph_module.NotReadOnly:
            raise refuse(422, "plan_not_compiled", caller, reason="explain") from None
        template = Template(template_id=f"{vocab['contract']}/query_plan", contract=vocab["contract"], kind="graph",
                            deny=True, cypher=compiled["cypher"], parameters=tuple((n, "plan") for n in sorted(bound)),
                            node_cap=None, size_rule=None, traversal=None, algorithm=None)
        response = await execute(template, {"build_id": body["build_id"], "parameters": bound, "deny": body["deny"]},
                                 session, timeout, snap, caller)
        if response.status_code == 200:
            content = json.loads(response.body)
            content["plan"] = {"sha256": compiled["plan_sha256"], "cypher_sha256": compiled["cypher_sha256"],
                               "cypher": compiled["cypher"]}
            # Only the generation header: the inner response's content-length is that of the smaller body.
            return JSONResponse(content=content,
                                headers={"X-IFP-Slot-Generation": response.headers["x-ifp-slot-generation"]})
        return response

    async def execute(template, body: dict, session: SessionClaims, timeout: int, snap: dict, caller: Caller):
        graph = manager.serving(snap["generation"])
        if graph is None:
            raise refuse(503, "slot_not_ready", caller, state="changed")
        if template.template_id == "_platform/write_probe":
            return await write_probe(graph, template, body, snap, caller)
        run_id = "run_" + secrets.token_hex(16)
        graph_name = "g_" + secrets.token_hex(16)
        bound = dict(body["parameters"])
        bound.update(_build_id=body["build_id"], _projection=session.projection, _wall_scope=session.wall_scope,
                     _region=session.region, deny=body.get("deny", []))
        if template.kind != "algorithm" or template.projects:
            bound["_graph"] = graph_name
        if template.projects:   # a stream-only similarity projects nothing: no $_graph, nothing to drop
            manager.track(graph_name)
        future = executor.submit(runner.run, graph, template, bound, timeout=float(timeout), run_id=run_id,
                                 max_bytes=settings.run_max_result_bytes)
        try:
            try:
                result = await asyncio.wait_for(asyncio.shield(asyncio.wrap_future(future)),
                                                timeout + STARTED_EPSILON_SECONDS)
            except asyncio.TimeoutError:
                confirmed = await asyncio.to_thread(end_and_confirm, graph, run_id, future)
                if not confirmed:
                    return answer_error(503, "run_unconfirmed", caller, template)
                try:
                    result = future.result(0)
                except concurrent.futures.CancelledError:
                    return answer_error(504 if template.kind == "graph" else 409,
                                        "query_timeout" if template.kind == "graph" else "operation_budget_spent",
                                        caller, template)
        except runner.RunError as error:
            return answer_error(error.status, error.code, caller, template, **error.detail)
        except Exception as error:
            from . import graph as graph_module

            if isinstance(error, graph_module.ResultTooLarge):
                return answer_error(413, "result_too_large", caller, template)
            if isinstance(error, graph_module.TooLarge):
                return answer_error(413, "algorithm_too_large", caller, template, reason="memory")
            if isinstance(error, graph_module.RunTimeout):
                return answer_error(504 if template.kind == "graph" else 409,
                                    "query_timeout" if template.kind == "graph" else "operation_budget_spent",
                                    caller, template)
            return answer_error(502, "neo4j_error", caller, template, neo4j_code=getattr(error, "code", type(error).__name__))
        finally:
            if template.projects and manager.serving(snap["generation"]) is graph:
                await asyncio.to_thread(manager.drop, graph, graph_name)
        after = manager.snapshot()
        if after["state"] != READY or after["generation"] != snap["generation"]:
            return answer_error(503, "slot_not_ready", caller, template, state=after["state"])
        log_event("run_served", template=template.template_id, kind=template.kind, rows=len(result["rows"]),
                  generation=snap["generation"], caller=caller.identity)
        seed = (template.algorithm or {}).get("random_seed", 42)
        return JSONResponse(
            content={"columns": result["columns"], "rows": result["rows"], "completion": result["completion"],
                     "engine": dict(runner.ENGINE, slot=settings.ifp_service, seed=seed),
                     "generation": snap["generation"], "ended_confirmed": True},
            headers={"X-IFP-Slot-Generation": str(snap["generation"])})

    def answer_error(status: int, code: str, caller: Caller, template, **detail) -> JSONResponse:
        log_event("run_refused", "warning", code=code, caller=caller.identity, template=template.template_id, **detail)
        return JSONResponse(status_code=status, content=IfpError(status, code, MESSAGES[code]).body())

    async def write_probe(graph, template, body: dict, snap: dict, caller: Caller):
        """_platform/write_probe: one CREATE that the read-only database must refuse."""
        bound = dict(body["parameters"], _build_id=body["build_id"], _projection=snap["projection"],
                     _wall_scope=snap["wall_scope"], _region=snap["region"])
        try:
            refused = await asyncio.to_thread(graph.write_refused, template.cypher, bound)
        except Exception as exc:
            return answer_error(502, "neo4j_error", caller, template, exception=type(exc).__name__)
        if refused:
            log_event("run_served", template=template.template_id, kind="write_probe", generation=snap["generation"],
                      caller=caller.identity)
            return JSONResponse(content={"write_refused": True})
        manager._fail("build_check_failed", restart=False)
        return answer_error(500, "internal_error", caller, template, reason="write_accepted")

    def end_and_confirm(graph, run_id: str, future: concurrent.futures.Future) -> bool:
        """The call ran past its time: terminate its transactions, wait RUN_CONFIRM_SECONDS for
        the worker; still running: stop Neo4j (run_unconfirmed). True when the end is confirmed."""
        if future.cancel():
            return True                # it never started
        try:
            graph.terminate(run_id)
        except Exception as exc:
            log_event("terminate_failed", "warning", exception=type(exc).__name__)
        try:
            future.exception(timeout=settings.run_confirm_seconds)
            return True
        except concurrent.futures.TimeoutError:
            pass
        manager.run_unconfirmed()
        try:
            future.exception(timeout=settings.run_confirm_seconds)
        except concurrent.futures.TimeoutError:
            pass
        return False

    return app
