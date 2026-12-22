"""llm-gateway, demo-branch depth (api/llm-gateway.md).

Built: 6.1 route preview, 6.2 open, 6.3 next step and 6.4 hand-back in `guided` mode, 6.5 the
answer of record, 6.6 close; the routing rule through opa; the `stub` backend (7.1); the audit
events of section 9 except `release.loaded`. Every other path answers 501 (README).
"""

from __future__ import annotations

import hashlib
import os
import time
import uuid
from typing import Annotated, Literal

from fastapi import Depends, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from ifp_common.app import create_app
from ifp_common.assertion import Caller
from ifp_common.audit import AuditClient
from ifp_common.deps import bearer_token, keyset_of, require_caller
from ifp_common.envelope import verify_envelope
from ifp_common.errors import IfpError
from ifp_common.hashes import question_hash, same
from ifp_common.http import service_client
from ifp_common.keys import KeySet, load_secret
from ifp_common.logging import log_event
from ifp_common.session import SessionClaims, require_session
from ifp_common.stub import NOT_IMPLEMENTED_MESSAGE
from ifp_common.walls import default_scopes

from app import stub
from app.config import load_settings

settings = load_settings()
INSTRUCTIONS_DIR = os.environ.get("IFP_INSTRUCTIONS_DIR", "/app/generated/instructions")
AGENTS = ("research", "risk", "client", "trading", "ops")
ANSWER_RULES = ("\n\nAnswer rules of the platform: cite every statement with its fact reference; "
                "use only the facts shown; say so when nothing was found.")
QUERY_CODES = {
    "not_found", "validation_failed", "live_needs_latest", "no_build_for_time_pair", "build_too_stale",
    "build_identity_mismatch", "build_unavailable", "live_db_unavailable", "embedding_unavailable",
    "catalog_api_unavailable", "registry_api_unavailable", "query_timeout", "query_api_unavailable",
    "policy_denied", "policy_unavailable", "session_closed", "session_expired", "session_state_unavailable",
    "xregion_leg_unknown", "transcript_too_large", "audit_unavailable",
}

opa = service_client("opa", settings.opa_url, timeout=2.0)
audit = AuditClient(settings.audit_url)


async def _keys_ok() -> bool:
    KeySet.load()
    return os.path.exists(os.path.join(settings.ifp_keys_dir, "own", "assertion.key"))


async def _generated_ok() -> bool:
    return all(os.path.exists(os.path.join(INSTRUCTIONS_DIR, a + ".md")) for a in AGENTS)


async def _local_route_ok() -> bool:
    return settings.local_route == "stub"  # the llama backend is not built in the demo branch


app = create_app(settings, ready_checks={"keys": _keys_ok, "generated": _generated_ok,
                                         "local_route": _local_route_ok})
app.state.session_client = service_client("session-service", settings.session_url)
app.state.audit = audit
runs: dict[str, "Run"] = {}


# ------------------------------------------------------------------ routing (5.3)


def describe(route: str | None) -> dict:
    if route == "local":
        backend = settings.local_route
        return {"route": "local", "backend": backend, "model": "stub" if backend == "stub" else "Qwen3-4B-Q4_K_M",
                "location": "in_cell", "plan_mode": settings.local_plan_mode}
    if route == "hosted":
        return {"route": "hosted", "backend": "anthropic", "model": settings.hosted_model,
                "location": "outside", "plan_mode": settings.hosted_plan_mode}
    return {"route": None, "backend": None, "model": None, "location": None, "plan_mode": None}


async def decide(*, sid: str | None, wall_scope: str, walls: list, all_walls: bool,
                 resident: bool, synthetic: bool) -> tuple[dict, str]:
    """Ask opa (ifp/model/routes). Returns (routes, decision_id). The hosted route is not built
    in the demo branch, so it is never stated as available."""
    opa_input = {
        "cell": settings.ifp_cell, "region": settings.ifp_region, "caller": "llm-gateway",
        "session": {"sid": sid, "wall_scope": wall_scope, "walls": sorted(walls), "all_walls": all_walls},
        "data": {"resident": resident, "synthetic": synthetic},
        "cell_synthetic_demo": settings.cell_synthetic_demo,
        "available": {"local": True, "hosted": False},
    }
    unavailable = IfpError(503, "policy_unavailable", "The policy engine cannot be reached.")
    try:
        response = await opa.request("POST", "/v1/data/ifp/model", json={"input": opa_input})
    except IfpError:
        raise unavailable from None
    if response.status_code != 200:
        raise unavailable
    try:
        body = response.json()
        routes = body["result"]["routes"]
        if not isinstance(routes.get("permitted"), list):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise unavailable from None
    decision_id = body.get("decision_id")
    if not isinstance(decision_id, str) or not decision_id:
        decision_id = str(uuid.uuid4())
    return routes, decision_id


# ------------------------------------------------------------------ 6.1 route preview


class BuildStamp(BaseModel):
    model_config = ConfigDict(extra="forbid")
    build_id: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    synthetic: bool
    resident: bool


class PreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    wall_scope: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    build: BuildStamp | None


@app.post("/v1/route-preview")
async def route_preview(body: PreviewRequest, caller: Caller = Depends(require_caller("ask-service"))):
    try:
        scope = default_scopes().get(body.wall_scope)
    except Exception:
        scope = None
    if scope is None or scope.cell != settings.ifp_cell:
        raise IfpError(422, "validation_failed", "Unknown wall scope.")
    resident = True if body.build is None else body.build.resident
    synthetic = False if body.build is None else body.build.synthetic
    routes, _ = await decide(sid=None, wall_scope=scope.id, walls=scope.token_walls(),
                             all_walls=scope.all_walls, resident=resident, synthetic=synthetic)
    chosen = routes.get("chosen")
    return {**describe(chosen), "permitted": routes["permitted"], "rule": routes.get("rule"),
            "hosted_configured": False, "refusal_code": None if chosen else "no_model_permitted"}


# ------------------------------------------------------------------ runs

RunId = Annotated[str, StringConstraints(pattern=r"^run_[0-9a-f]{32}$")]


class Run:
    def __init__(self, claims: SessionClaims, question: str, build: BuildStamp, route: dict,
                 rule: str | None, decision_id: str, opened_ref: str):
        self.run_id, self.sid, self.claims = claims.run, claims.sid, claims
        self.question, self.build = question, build
        self.route, self.rule, self.decision_id = route, rule, decision_id
        self.opened_ref = opened_ref
        self.envelopes: list[dict] = []
        self.envelope_ids: set[str] = set()
        self.operation_errors: list[dict] = []
        self.steps = 0
        self.status = "open"
        self.failure_code: str | None = None
        self.answer: dict | None = None
        self.audit_refs = [opened_ref]
        self.usage = {"steps": 0, "input_tokens": 0, "output_tokens": 0}
        self.ended_at: float | None = None

    def data_stamps(self) -> tuple[bool, bool]:
        resident, synthetic = self.build.resident, self.build.synthetic
        for envelope in self.envelopes:
            stamp = envelope["body"]["build"]
            if stamp is None:
                continue
            resident = resident or stamp["resident"] is True
            synthetic = synthetic and stamp["synthetic"] is True
        return resident, synthetic


def _forget_old_runs() -> None:
    limit = time.monotonic() - settings.run_keep_seconds
    for run_id in [r for r, run in runs.items() if run.ended_at is not None and run.ended_at < limit]:
        del runs[run_id]


async def _refused(request: Request, error: IfpError, caller: Caller | None, **extra) -> IfpError:
    """call.refused, best effort; returns the error to raise."""
    fields = {"caller": caller.identity if caller else None, "path": request.url.path,
              "method": request.method, **extra}
    try:
        error.audit_ref = await audit.event("call.refused", outcome="refused", reason_code=error.code,
                                            fields=fields)
    except IfpError:
        log_event("refusal_not_audited", "warning", code=error.code)
    return error


def _token(request: Request) -> str:
    token, _ = bearer_token(request)
    return token or ""


def _agent_session(claims: SessionClaims) -> None:
    if claims.kind != "agent":
        raise IfpError(403, "session_kind_not_allowed", "This kind of session may not use the gateway.")


def _the_run(run_id: str, claims: SessionClaims) -> Run:
    _agent_session(claims)
    run = runs.get(run_id)
    if claims.run != run_id or run is None or run.sid != claims.sid:
        raise IfpError(404, "not_found", "No such run.")
    return run


def _instructions(agent: str) -> bytes:
    with open(os.path.join(INSTRUCTIONS_DIR, agent + ".md"), "rb") as handle:
        return handle.read()


async def _close_run(run: Run, status: str, *, outcome: str = "ok", reason_code: str | None = None) -> None:
    run.status, run.ended_at = status, time.monotonic()
    citations = run.answer["citations"] if run.answer else []
    unresolved = run.answer["unresolved_citations"] if run.answer else 0
    ref = await audit.closed(run.opened_ref, "run.closed", outcome=outcome, reason_code=reason_code, fields={
        "status": status, "steps": run.steps, "envelope_count": len(run.envelopes),
        "citation_count": len(citations), "unresolved_citations": unresolved})
    run.audit_refs.append(ref)


# ------------------------------------------------------------------ 6.2 open


class HistoryTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    seq: int
    question: str
    answer: str
    envelopes: list[dict]


class OpenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: Annotated[str, StringConstraints(min_length=1, max_length=2000)]
    history: Annotated[list[HistoryTurn], Field(max_length=5)]
    build: BuildStamp
    accept_model_routes: Annotated[list[Literal["local", "hosted"]], Field(min_length=1, max_length=2)]


@app.post("/v1/runs", status_code=201)
async def open_run(body: OpenRequest, request: Request,
                   caller: Caller = Depends(require_caller("ask-service")),
                   claims: SessionClaims = Depends(require_session("llm-gateway", check_open=True))):
    _forget_old_runs()
    _agent_session(claims)
    if claims.run is None or claims.qh is None:
        raise IfpError(422, "validation_failed", "The session has no run or no question hash.")
    if claims.run in runs:
        raise await _refused(request, IfpError(409, "run_already_open", "This run is already open."), caller)
    if not same(claims.qh, question_hash(load_secret("question-hash"), body.question)):
        raise await _refused(request, IfpError(409, "question_mismatch", "The question is not the recorded one."), caller)
    if body.history:
        raise IfpError(501, "not_implemented", "History of earlier turns is not built in the demo branch.")
    routes, decision_id = await decide(sid=claims.sid, wall_scope=claims.wall_scope, walls=claims.walls,
                                       all_walls=claims.all_walls, resident=body.build.resident,
                                       synthetic=body.build.synthetic)
    chosen = routes.get("chosen")
    if chosen is None:
        raise await _refused(request, IfpError(403, "no_model_permitted", "No model may receive this data."),
                             caller, would_route=None)
    if chosen not in body.accept_model_routes:
        raise await _refused(request, IfpError(409, "model_route_not_accepted",
                                               "The model route was not accepted."), caller, would_route=chosen)
    route = describe(chosen)
    if route["plan_mode"] != "guided":
        raise IfpError(501, "not_implemented", "Plan mode model is not built in the demo branch.")
    instructions_sha = hashlib.sha256(_instructions(claims.agent)).hexdigest()
    opened_ref = await audit.opened("run.opened", session_token=_token(request), ids={"decision_id": decision_id},
                                    fields={"route": route["route"], "backend": route["backend"],
                                            "model": route["model"], "plan_mode": route["plan_mode"],
                                            "rule": routes.get("rule"),
                                            "cell_synthetic_demo": settings.cell_synthetic_demo,
                                            "history_turns": 0, "instructions_sha256": instructions_sha})
    runs[claims.run] = Run(claims, body.question.strip(), body.build, route, routes.get("rule"), decision_id,
                           opened_ref)
    log_event("run_opened", ids={"run_id": claims.run, "session_id": claims.sid}, route=route["route"],
              backend=route["backend"])
    return {"run_id": claims.run, **route, "permitted": routes["permitted"], "rule": routes.get("rule"),
            "decision_id": decision_id, "max_steps": settings.max_steps_per_run, "history_turns": 0,
            "audit_ref": opened_ref}


# ------------------------------------------------------------------ 6.4 hand back envelopes


class ToolResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: str | None
    envelope: dict | None
    error_code: str | None


class ToolResults(BaseModel):
    model_config = ConfigDict(extra="forbid")
    results: Annotated[list[ToolResult], Field(min_length=1, max_length=16)]


@app.post("/v1/runs/{run_id}/tool-results")
async def tool_results(run_id: RunId, body: ToolResults, request: Request,
                       caller: Caller = Depends(require_caller("agent-*")),
                       claims: SessionClaims = Depends(require_session("llm-gateway", check_open=True))):
    run = _the_run(run_id, claims)
    try:
        if run.status != "open":
            raise IfpError(409, "run_closed", "The run has ended.")
        if any(r.request_id is not None for r in body.results) or run.steps > 0:
            raise IfpError(409, "tool_request_unknown", "No such tool request is outstanding.")
        accepted_envelopes, errors, seen = [], [], set()
        for item in body.results:
            if (item.envelope is None) == (item.error_code is None):
                raise IfpError(422, "validation_failed", "Give an envelope or an error code.")
            if item.error_code is not None:
                code = item.error_code if item.error_code in QUERY_CODES else "operation_failed"
                errors.append({"request_id": None, "operation": None, "error_code": code})
                continue
            envelope_body = verify_envelope(item.envelope, keyset_of(request.app), signer="query-api",
                                            session_id=claims.sid, run_id=claims.run)
            stamp = envelope_body["build"]
            if stamp is not None and envelope_body["origin"] is None and stamp["wall_scope"] != claims.wall_scope:
                raise IfpError(403, "envelope_foreign_session", "The envelope belongs to another session.")
            envelope_id = envelope_body["envelope_id"]
            if envelope_id in run.envelope_ids or envelope_id in seen:
                raise IfpError(409, "envelope_duplicate", "The envelope was handed in before.")
            seen.add(envelope_id)
            accepted_envelopes.append(item.envelope)
        if len(run.envelopes) + len(accepted_envelopes) > settings.max_envelopes_per_run:
            raise IfpError(409, "envelope_limit_reached", "Too many envelopes in this run.")
    except IfpError as error:
        if error.status < 500:
            raise await _refused(request, error, caller) from None
        raise
    run.envelopes.extend(accepted_envelopes)
    run.envelope_ids.update(seen)
    run.operation_errors.extend(errors)
    return {"run_id": run_id, "accepted": len(body.results), "outstanding": 0,
            "envelopes_in_run": len(run.envelopes)}


# ------------------------------------------------------------------ 6.3 next step


class StepRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


@app.post("/v1/runs/{run_id}/steps")
async def next_step(run_id: RunId, body: StepRequest, request: Request,
                    caller: Caller = Depends(require_caller("agent-*")),
                    claims: SessionClaims = Depends(require_session("llm-gateway", check_open=True))):
    run = _the_run(run_id, claims)
    if run.status != "open":
        raise IfpError(409, "run_closed", "The run has ended.")
    if run.steps >= settings.max_steps_per_run:
        await _close_run(run, "failed", outcome="error", reason_code="step_limit_reached")
        raise IfpError(409, "step_limit_reached", "The run reached its step limit.")
    resident, synthetic = run.data_stamps()
    routes, decision_id = await decide(sid=claims.sid, wall_scope=claims.wall_scope, walls=claims.walls,
                                       all_walls=claims.all_walls, resident=resident, synthetic=synthetic)
    if run.route["route"] not in routes["permitted"]:
        run.failure_code = "no_model_permitted"
        await _close_run(run, "refused", outcome="refused", reason_code="no_model_permitted")
        raise IfpError(403, "no_model_permitted", "No model may receive this data.")
    run.steps += 1
    prompt, refs = stub.prompt(_instructions(claims.agent).decode("utf-8") + ANSWER_RULES, run.question,
                         [e["body"] for e in run.envelopes], run.operation_errors,
                         settings.local_facts_per_envelope)
    call_ref = await audit.opened("model.call.opened", session_token=_token(request),
                                  ids={"decision_id": decision_id}, payloads=[{"kind": "prompt", "json": prompt}],
                                  fields={"step_no": run.steps, "route": run.route["route"],
                                          "backend": run.route["backend"], "model": run.route["model"],
                                          "rule": routes.get("rule"), "data_resident": resident,
                                          "data_synthetic": synthetic,
                                          "cell_synthetic_demo": settings.cell_synthetic_demo,
                                          "envelope_count": len(run.envelopes)})
    started = time.monotonic()
    if run.route["backend"] != "stub":
        run.failure_code = "local_llm_unavailable"
        await audit.closed(call_ref, "model.call.closed", outcome="error", reason_code="local_llm_unavailable",
                           fields={"step_no": run.steps})
        await _close_run(run, "failed", outcome="error", reason_code="local_llm_unavailable")
        raise IfpError(503, "local_llm_unavailable", "The local model is not built in the demo branch.")
    text = stub.answer(prompt)
    input_tokens, output_tokens = len(str(prompt)) // 4, len(text) // 4
    try:
        closed_ref = await audit.closed(call_ref, "model.call.closed", payloads=[{"kind": "response", "json": {"text": text}}],
                                        fields={"step_no": run.steps, "stop_reason": "end_turn",
                                                "answered_by_model": "stub", "input_tokens": input_tokens,
                                                "output_tokens": output_tokens,
                                                "duration_ms": int((time.monotonic() - started) * 1000),
                                                "vendor_status": None, "vendor_error_type": None})
    except IfpError:
        run.failure_code = "audit_unavailable"
        run.status, run.ended_at = "failed", time.monotonic()
        raise
    run.audit_refs.append(closed_ref)
    run.usage = {"steps": run.steps, "input_tokens": run.usage["input_tokens"] + input_tokens,
                 "output_tokens": run.usage["output_tokens"] + output_tokens}
    run.answer = stub.renumber(text, refs)
    await _close_run(run, "final")
    log_event("run_final", ids={"run_id": run_id}, citations=len(run.answer["citations"]))
    return {"run_id": run_id, "step_no": run.steps, "kind": "final", "tool_requests": [],
            "citation_count": len(run.answer["citations"]), "refusal": None, "audit_ref": closed_ref}


# ------------------------------------------------------------------ 6.5 answer, 6.6 close


@app.get("/v1/runs/{run_id}/answer")
async def get_answer(run_id: RunId, caller: Caller = Depends(require_caller("ask-service")),
                     claims: SessionClaims = Depends(require_session("llm-gateway", check_open=True))):
    run = _the_run(run_id, claims)
    if run.status == "open":
        raise IfpError(409, "run_not_finished", "The run has not finished.")
    final = run.status == "final"
    return {
        "run_id": run_id, "status": run.status,
        "answer": {"text": run.answer["text"] if final else None,
                   "citations": run.answer["citations"] if final else [],
                   "unresolved_citations": run.answer["unresolved_citations"] if final else 0},
        "refusal": None, "failure_code": run.failure_code,
        "envelopes": run.envelopes, "operation_errors": run.operation_errors,
        "model": {k: run.route[k] for k in ("route", "backend", "model", "location", "plan_mode")}
        | {"rule": run.rule, "decision_id": run.decision_id},
        "usage": run.usage, "audit_refs": run.audit_refs,
    }


class CloseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: Literal["cancelled", "turn_failed"]


@app.post("/v1/runs/{run_id}/close")
async def close_run(run_id: RunId, body: CloseRequest, caller: Caller = Depends(require_caller("ask-service")),
                    claims: SessionClaims = Depends(require_session("llm-gateway", check_open=True))):
    run = _the_run(run_id, claims)
    if run.status == "open":
        await _close_run(run, "cancelled", outcome="error", reason_code=body.reason)
    return {"run_id": run_id, "status": run.status}


# ------------------------------------------------------------------ not built in the demo branch

_ALL_METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]


@app.api_route("/{path:path}", methods=_ALL_METHODS, include_in_schema=False)
async def not_implemented(path: str) -> None:
    raise IfpError(501, "not_implemented", NOT_IMPLEMENTED_MESSAGE)

