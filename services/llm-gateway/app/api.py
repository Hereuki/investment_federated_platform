"""The HTTP API of llm-gateway, enforcement point EP4 (docs/contracts/api/llm-gateway.md).

create_gateway_app() builds the application from its parts, so that the unit tests can give
it stand-ins (a fake session-service, a fake audit service, test keys, test backends) and the
real policy engine. app.main gives it the real ones.

    6.1 POST /v1/route-preview                ask-service        assertion
    6.2 POST /v1/runs                         ask-service        assertion + session
    6.3 POST /v1/runs/{run_id}/steps          agent-* (holder)   assertion + session
    6.4 POST /v1/runs/{run_id}/tool-results   agent-* (holder)   assertion + session
    6.5 GET  /v1/runs/{run_id}/answer         ask-service        assertion + session
    6.6 POST /v1/runs/{run_id}/close          ask-service        assertion + session

Every request with a session token asks session-service whether the session is still open
(never cached). The agent can add exactly one kind of thing to the transcript: a signed
envelope of its own session and run; its calls carry no other field.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import time
from dataclasses import dataclass, field
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, FastAPI, Request
from pydantic import BaseModel, ConfigDict, Field

from ifp_common import query_plan
from ifp_common.app import create_app
from ifp_common.assertion import Caller, require_caller
from ifp_common.audit import AuditClient
from ifp_common.deps import bearer_token, request_path
from ifp_common.envelope import verify_envelope
from ifp_common.errors import VALIDATION_FAILED_MESSAGE, IfpError
from ifp_common.hashes import question_hash, same
from ifp_common.keys import KeySet
from ifp_common.logging import log_event
from ifp_common.session import SessionClaims, require_open, require_session
from ifp_common.walls import UnknownWallScope

from app.backends import Backend, ModelOutput
from app.config import Settings
from app.generated import Release
from app.routing import LOCAL_MODEL_NAME, STUB_MODEL_NAME, Decision, Router, model_input, no_model
from app.schema import check as check_schema
from app.transcript import PLAN_TOOL, SEARCH_TOOL, HistoryTurn, Result, RouteInfo, Run, ToolRequest

AUDIENCE = "llm-gateway"
CALLERS = {
    "preview": ("ask-service",),       # 6.1
    "open": ("ask-service",),          # 6.2
    "steps": ("agent-*",),             # 6.3: the token's holder (session check 6)
    "tool_results": ("agent-*",),      # 6.4
    "answer": ("ask-service",),        # 6.5
    "close": ("ask-service",),         # 6.6
}

# 6.4: the codes an agent may hand back in place of an envelope: the query API's own codes
# (api/query-api.md, 5.1), the shared ones (README.md, 4.4) and the two the agent runtime names
# (api/agent-runtime.md, 7). Any other string is recorded as operation_failed.
OPERATION_CODES = frozenset({
    # query-api 5.1
    "session_kind_not_allowed", "not_found", "live_needs_latest", "no_build_for_time_pair", "build_too_stale",
    "build_identity_mismatch", "validation_failed", "build_unavailable", "live_db_unavailable",
    "embedding_unavailable", "catalog_api_unavailable", "registry_api_unavailable", "query_timeout",
    # README.md 4.4
    "assertion_missing", "assertion_invalid", "assertion_expired", "assertion_wrong_audience",
    "assertion_replayed", "wrong_cell", "caller_not_allowed", "session_missing", "session_invalid",
    "session_expired", "session_closed", "session_wrong_audience", "session_holder_mismatch", "not_entitled",
    "policy_denied", "method_not_allowed", "internal_error", "policy_unavailable", "audit_unavailable",
    "session_state_unavailable", "query_api_unavailable", "xregion_broker_unavailable",
    # api/agent-runtime.md, 7
    "xregion_leg_unknown", "transcript_too_large",
    # docs/contracts/query-plans.md, 9 (branch 56b)
    "plan_invalid",
})
OPERATION_FAILED = "operation_failed"

_RUN_ID = re.compile(r"^run_[0-9a-f]{32}$")
_BUILD_ID = re.compile(r"^b_[0-9a-f]{32}$")
_SCOPE_ID = re.compile(r"^(eu|us)-[a-z0-9_]{1,40}$")
SWEEP_EVERY_SECONDS = 30
NO_APPROVED_QUERY = "no_approved_query"  # 6.3, branch 39: the run looked nothing up
RELEASE_RETRY_FIRST_SECONDS, RELEASE_RETRY_MAX_SECONDS = 1.0, 30.0
LEEWAY_SECONDS = 5

NOT_FOUND_MESSAGE = "Nothing was found at this address."
KIND_MESSAGE = "This kind of session cannot be used at the model gateway."
RUN_OPEN_MESSAGE = "A run is already open for this session."
MISMATCH_MESSAGE = "The question does not match the one the session was issued for."
NOT_ACCEPTED_MESSAGE = "The model that would answer is not one the person accepted."
TOO_LARGE_MESSAGE = "The conversation is too large for the model that answers it."
UNREGISTERED_MESSAGE = "The agent's instructions in this image are not the registered ones."
RUN_CLOSED_MESSAGE = "This run has ended."
INCOMPLETE_MESSAGE = "Every requested operation must be answered before the next step."
STEP_LIMIT_MESSAGE = "The run has reached its step limit."
UNKNOWN_REQUEST_MESSAGE = "This result answers no outstanding request of the model."
DUPLICATE_MESSAGE = "This result was handed in before."
ENVELOPE_LIMIT_MESSAGE = "The run has reached its limit of results."
NOT_FINISHED_MESSAGE = "The run has not finished yet."
OUTPUT_INVALID_MESSAGE = "The model's output could not be used."
FAILED_MESSAGE = "The run has failed."


def invalid() -> IfpError:
    return IfpError(422, "validation_failed", VALIDATION_FAILED_MESSAGE)


def not_found() -> IfpError:
    return IfpError(404, "not_found", NOT_FOUND_MESSAGE)


# ------------------------------------------------------------------ the runtime


@dataclass
class Runtime:
    """What the routes work with. One per application."""

    settings: Settings
    release: Release
    router: Router
    audit: AuditClient
    session_client: object  # ifp_common.http.ServiceClient for session-service
    keyset: KeySet
    question_key: bytes
    backends: dict  # route -> Backend
    runs: dict = field(default_factory=dict)  # run_id -> Run
    released: bool = False  # True once release.loaded is in the audit trail
    # 5.3 available.local: LOCAL_ROUTE=stub always; llama: the last health check of the server
    # answered 200 (local_watch, branch 39). True until the first check has answered.
    local_available: bool = True
    tasks: list = field(default_factory=list)
    http: httpx.AsyncClient | None = None  # for the ready checks of session-service and audit-service

    def route_info(self, route: str) -> RouteInfo:
        settings = self.settings
        if route == "local":
            stub = settings.local_route == "stub"
            return RouteInfo("local", settings.local_route, STUB_MODEL_NAME if stub else LOCAL_MODEL_NAME,
                             "in_cell", settings.local_plan_mode)
        return RouteInfo("hosted", "anthropic", settings.hosted_model, "outside", settings.hosted_plan_mode)

    def model_input(self, *, sid: str | None, wall_scope: str, walls: list[str], all_walls: bool,
                    resident: bool, synthetic: bool) -> dict:
        settings = self.settings
        return model_input(cell=settings.ifp_cell, region=settings.ifp_region, sid=sid, wall_scope=wall_scope,
                           walls=walls, all_walls=all_walls, resident=resident, synthetic=synthetic,
                           cell_synthetic_demo=settings.cell_synthetic_demo,
                           hosted=settings.hosted_configured(), local=self.local_available)

    async def decide_for(self, claims: SessionClaims, resident: bool, synthetic: bool) -> Decision:
        return await self.router.decide(self.model_input(
            sid=claims.sid, wall_scope=claims.wall_scope, walls=claims.walls, all_walls=claims.all_walls,
            resident=resident, synthetic=synthetic))


def runtime_of(request: Request) -> Runtime:
    return request.app.state.runtime


def session_token_of(request: Request) -> str:
    token, _ = bearer_token(request)
    return token or ""


# ------------------------------------------------------------------ request bodies: nothing else is accepted


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class BuildStamp(Strict):
    build_id: str
    synthetic: bool
    resident: bool


class PreviewBody(Strict):
    wall_scope: str
    build: BuildStamp | None


class HistoryItem(Strict):
    seq: int
    question: Annotated[str, Field(min_length=1, max_length=2000)]
    answer: Annotated[str, Field(max_length=20000)]
    envelopes: Annotated[list[dict], Field(max_length=16)]


class OpenBody(Strict):
    question: Annotated[str, Field(min_length=1, max_length=2000)]
    history: Annotated[list[HistoryItem], Field(max_length=5)]
    build: BuildStamp
    accept_model_routes: Annotated[list[Literal["local", "hosted"]], Field(min_length=1, max_length=2)]
    # Branch 56b: up to three operations of the agent, ranked by ask-service by embedding, offered in
    # the fallback of a guided run (api/llm-gateway.md 5.4). Names only, never text.
    candidates: Annotated[list[Annotated[str, Field(min_length=1, max_length=128)]], Field(max_length=3)] = []


class StepBody(Strict):
    """The agent sends nothing: the gateway works from its own transcript."""


class ResultItem(Strict):
    request_id: Annotated[str, Field(min_length=1, max_length=128)] | None
    envelope: dict | None
    error_code: Annotated[str, Field(min_length=1, max_length=2000)] | None
    # Branch 56b: with error_code plan_invalid, the reason (a word of the plan checks), shown to the model.
    error_reason: Annotated[str, Field(min_length=1, max_length=64)] | None = None


class ToolResultsBody(Strict):
    results: Annotated[list[ResultItem], Field(min_length=1, max_length=16)]


class CloseBody(Strict):
    reason: Literal["cancelled", "turn_failed"]


def _check_build(stamp: BuildStamp | None) -> None:
    if stamp is not None and not _BUILD_ID.fullmatch(stamp.build_id):
        raise invalid()


# ------------------------------------------------------------------ audit helpers


async def call_refused(rt: Runtime, request: Request, error: IfpError, *, caller: Caller | None,
                       claims: SessionClaims | None = None, would_route: object = ...) -> IfpError:
    """call.refused for a refusal after the credentials passed (6.2 steps 2-7, 6.4), best
    effort: the refusal is returned even when the event cannot be written."""
    path = request_path(request)
    fields = {"caller": caller.identity if caller else None, "path": path, "method": request.method}
    if would_route is not ...:
        fields["would_route"] = would_route
    event_ids = {}
    if claims is not None:
        event_ids = {"session_id": claims.sid, "run_id": claims.run, "wall_scope": claims.wall_scope}
    try:
        error.audit_ref = await rt.audit.event("call.refused", outcome="refused", reason_code=error.code,
                                               ids=event_ids, fields=fields)
    except IfpError:
        log_event("refusal_not_audited", "warning", code=error.code)
    except ValueError:  # a path the audit rules do not take as a field: refused all the same
        log_event("refusal_not_audited", "warning", code=error.code)
    log_event("call_refused", "info", ids={"run_id": claims.run if claims else None}, code=error.code)
    return error


async def close_run(rt: Runtime, run: Run, status: str, *, outcome: str, reason_code: str | None,
                    failure_code: str | None = None, strict: bool = False) -> str | None:
    """End the run and write run.closed (assertion only). With strict=True a failed write is
    raised (503 audit_unavailable); otherwise it is logged and the opened event stays without
    its pair, for the audit verify command."""
    run.end(status, failure_code)
    fields = {"status": status, "steps": run.steps, "envelope_count": len(run.accepted),
              "citation_count": len(run.answer["citations"]) if run.answer and status == "final" else 0,
              "unresolved_citations": run.answer["unresolved_citations"] if run.answer and status == "final" else 0}
    try:
        ref = await rt.audit.closed(run.opened_ref, "run.closed", outcome=outcome, reason_code=reason_code,
                                    fields=fields)
    except IfpError:
        log_event("run_close_not_audited", "error", ids={"run_id": run.run_id}, status=status)
        if strict:
            raise
        return None
    run.audit_refs.append(ref)
    log_event("run_closed", ids={"run_id": run.run_id, "session_id": run.sid}, status=status, steps=run.steps,
              envelopes=len(run.accepted))
    return ref


# ------------------------------------------------------------------ the credentials of a run path


async def run_of(rt: Runtime, run_id: str, claims: SessionClaims) -> Run:
    """The run of the path: the token's run, known to the gateway (404 otherwise)."""
    if not _RUN_ID.fullmatch(run_id) or claims.run != run_id:
        raise not_found()
    run = rt.runs.get(run_id)
    if run is None or run.sid != claims.sid:
        raise not_found()
    return run


def agent_kind(claims: SessionClaims) -> None:
    if claims.kind != "agent":
        raise IfpError(403, "session_kind_not_allowed", KIND_MESSAGE)


# ------------------------------------------------------------------ 6.1 route preview

v1 = APIRouter(prefix="/v1")


@v1.post("/route-preview")
async def route_preview(body: PreviewBody, request: Request,
                        caller: Caller = Depends(require_caller(*CALLERS["preview"]))) -> dict:
    """Which model would be used? Stated facts, no session; grants nothing. No audit event."""
    rt = runtime_of(request)
    _check_build(body.build)
    if not _SCOPE_ID.fullmatch(body.wall_scope):
        raise invalid()
    try:
        scope = rt.release.scopes.get(body.wall_scope)
    except UnknownWallScope:
        raise invalid() from None
    if scope.cell != rt.settings.ifp_cell:
        raise invalid()
    # With build null the data is read as resident and not synthetic (the strictest reading).
    resident = True if body.build is None else body.build.resident
    synthetic = False if body.build is None else body.build.synthetic
    decision = await rt.router.decide(rt.model_input(
        sid=None, wall_scope=scope.id, walls=scope.token_walls(), all_walls=scope.all_walls,
        resident=resident, synthetic=synthetic))
    info = rt.route_info(decision.chosen).as_dict() if decision.chosen else \
        {"route": None, "backend": None, "model": None, "location": None, "plan_mode": None}
    return dict(info, permitted=decision.permitted, rule=decision.rule,
                hosted_configured=rt.settings.hosted_configured(),
                refusal_code=None if decision.chosen else "no_model_permitted")


# ------------------------------------------------------------------ 6.2 open the run


def _verify_history(rt: Runtime, claims: SessionClaims, history: list[HistoryItem]) -> list[HistoryTurn]:
    """Step 4: every history envelope is signed by this cell's query-api; and, by the reader
    rules of tokens.md 4.3, belongs to the session's wall scope (catalog look-ups and totals
    from the other cell are not compared)."""
    turns = []
    foreign = None
    for item in history:
        for envelope in item.envelopes:
            body = verify_envelope(envelope, rt.keyset, signer="query-api")  # 422 envelope_invalid
            if body["build"] is None or body["origin"] is not None:
                continue
            if body["build"].get("wall_scope") != claims.wall_scope:
                foreign = IfpError(403, "envelope_foreign_session", "A result belongs to another session.")
        turns.append(HistoryTurn(seq=item.seq, question=item.question, answer=item.answer,
                                 envelopes=list(item.envelopes)))
    if foreign is not None:
        raise foreign
    return turns


@v1.post("/runs", status_code=201)
async def open_run(body: OpenBody, request: Request,
                   caller: Caller = Depends(require_caller(*CALLERS["open"])),
                   claims: SessionClaims = Depends(require_session(AUDIENCE, check_open=True))) -> dict:
    rt = runtime_of(request)
    settings = rt.settings

    async def refuse(error: IfpError, **extra) -> IfpError:
        return await call_refused(rt, request, error, caller=caller, claims=claims, **extra)

    if claims.kind != "agent":
        raise await refuse(IfpError(403, "session_kind_not_allowed", KIND_MESSAGE))
    # 1: the token names a run and a question.
    if claims.run is None or claims.qh is None or claims.agent is None:
        raise await refuse(invalid())
    try:
        _check_build(body.build)
    except IfpError as error:
        raise await refuse(error) from None
    # 2: one run per session.
    if claims.run in rt.runs:
        raise await refuse(IfpError(409, "run_already_open", RUN_OPEN_MESSAGE))
    # 3: the question is the one the session was issued for.
    try:
        expected = question_hash(rt.question_key, body.question)
    except ValueError:
        raise await refuse(invalid()) from None
    if not same(expected, claims.qh):
        raise await refuse(IfpError(409, "question_mismatch", MISMATCH_MESSAGE))
    agent = rt.release.agents.get(claims.agent)
    if agent is None or not agent.registered or agent.contract != claims.contract:
        log_event("instructions_unregistered", "error", agent=claims.agent)
        raise await refuse(IfpError(503, "instructions_unregistered", UNREGISTERED_MESSAGE))
    # The candidates: operations of the agent's contract, never a platform operation of the fallback itself.
    if len(set(body.candidates)) != len(body.candidates) or any(
            agent.tool(name) is None or name in (PLAN_TOOL, SEARCH_TOOL) for name in body.candidates):
        raise await refuse(invalid())
    # 4: the history envelopes.
    try:
        turns = _verify_history(rt, claims, body.history)
    except IfpError as error:
        raise await refuse(error) from None
    history_stamps = [envelope["body"]["build"] for turn in turns for envelope in turn.envelopes]
    # 5: routing, with the build stamps and the history envelopes.
    resident = body.build.resident is True or any(
        stamp is not None and stamp.get("resident") is not False for stamp in history_stamps)
    synthetic = body.build.synthetic is True and all(
        stamp is None or stamp.get("synthetic") is True for stamp in history_stamps)
    try:
        decision = await rt.decide_for(claims, resident, synthetic)
    except IfpError as error:
        raise await refuse(error) from None
    if decision.chosen is None:
        raise await refuse(no_model(), would_route=None)
    # 6: the person accepted this route.
    if decision.chosen not in body.accept_model_routes:
        raise await refuse(IfpError(409, "model_route_not_accepted", NOT_ACCEPTED_MESSAGE),
                           would_route=decision.chosen)
    info = rt.route_info(decision.chosen)
    run = Run(run_id=claims.run, sid=claims.sid, claims=claims, agent=agent, question=body.question,
              build=body.build.model_dump(), history=[], history_stamps=history_stamps, route=info,
              rule=decision.rule, decision_id=decision.decision_id, opened_ref="",
              facts_per_envelope=rt.release.caps["local_facts_per_envelope"],
              candidates=list(body.candidates), plan_steps=int(rt.release.plan_steps))
    # 7: the local route keeps the newest history turns that fit; too much history is never a refusal.
    kept = list(turns)
    if info.route == "local":
        room = rt.release.caps["local_prompt_budget_chars"] - rt.release.caps["local_results_reserve_chars"]
        while True:
            trial = Run(**{**run.__dict__, "facts": [], "refs": {}, "history": kept})
            for turn in kept:
                for envelope in turn.envelopes:
                    trial.add_facts(envelope)
            if trial.prompt_chars() <= room:
                break
            if not kept:
                log_event("transcript_too_large_at_open", "error", agent=claims.agent)
                raise await refuse(IfpError(413, "transcript_too_large", TOO_LARGE_MESSAGE))
            kept = kept[1:]
    run.history = kept
    for turn in kept:
        for envelope in turn.envelopes:
            run.add_facts(envelope)
    # 8: run.opened, with the history as received as an encrypted payload.
    payloads = [{"kind": "history", "json": [item.model_dump() for item in body.history]}] if body.history else []
    opened_ref = await rt.audit.opened(
        "run.opened", session_token=session_token_of(request), ids={"decision_id": decision.decision_id},
        fields={"route": info.route, "backend": info.backend, "model": info.model, "plan_mode": info.plan_mode,
                "rule": decision.rule, "cell_synthetic_demo": settings.cell_synthetic_demo,
                "history_turns": len(kept), "instructions_sha256": agent.instructions_sha256},
        payloads=payloads)
    run.opened_ref = opened_ref
    run.audit_refs.append(opened_ref)
    rt.runs[run.run_id] = run
    log_event("run_opened", ids={"run_id": run.run_id, "session_id": run.sid, "decision_id": decision.decision_id},
              route=info.route, backend=info.backend, plan_mode=info.plan_mode, history_turns=len(kept))
    return dict(info.as_dict(), run_id=run.run_id, permitted=decision.permitted, rule=decision.rule,
                decision_id=decision.decision_id, max_steps=settings.max_steps_per_run, history_turns=len(kept),
                audit_ref=opened_ref)


# ------------------------------------------------------------------ 6.3 next step


def _unusable(run: Run, output: ModelOutput) -> str | None:
    """Why a model output cannot be used (6.3), or None."""
    if output.kind == "cut_off":
        return "the output was cut off by the token limit"
    if output.kind == "tool_requests":
        if run.mode != "model":
            return "no operation may be asked for in this run"
        if not output.tool_calls:
            return "no operation was named"
        offered = run.offered()
        for call in output.tool_calls:
            tool = run.agent.tool(call.get("name"))
            if tool is None or call.get("name") not in offered:
                return "an operation that is not in the contract was asked for"
            if not isinstance(call.get("input"), dict) or check_schema(call["input"], tool.input_schema) is not None:
                return "the parameters of an operation do not fit its schema"
            if not isinstance(call.get("id"), str) or not call["id"]:
                return "a request has no id"
    if output.kind == "final" and not isinstance(output.text, str):
        return "the answer has no text"
    return None


def _feedback(output: ModelOutput, why: str) -> list[dict]:
    """The gateway's note to the model, inside the transcript, after an unusable output."""
    note = f"The previous output could not be used: {why}. Answer again, using only the listed operations."
    blocks = [{"type": "tool_result", "tool_use_id": call["id"], "content": note, "is_error": True}
              for call in output.tool_calls if isinstance(call.get("id"), str) and call["id"]]
    return blocks or [{"type": "text", "text": note}]


def _has_float(value) -> bool:
    if isinstance(value, float):
        return True
    if isinstance(value, dict):
        return any(_has_float(item) for item in value.values())
    if isinstance(value, list):
        return any(_has_float(item) for item in value)
    return False


def model_payload(kind: str, value: dict) -> dict:
    """The audit payload `prompt` or `response` (section 9): json, unchanged. An audit payload's
    json holds no floating-point number (api/audit-service.md, 5.1), so a body that holds one -
    the llama body's sampling values, the llama answer's `timings` - goes as `text`: its exact
    JSON text, nothing changed or rounded."""
    if _has_float(value):
        return {"kind": kind, "text": json.dumps(value, ensure_ascii=False, separators=(",", ":"))}
    return {"kind": kind, "json": value}


async def _model_call(rt: Runtime, run: Run, request: Request, decision: Decision, step_no: int,
                      resident: bool, synthetic: bool) -> ModelOutput:
    """One model call with its two events: model.call.opened before (A+S; on failure the
    model is not called), model.call.closed after (A; on failure the output is discarded and
    the run fails)."""
    backend: Backend = rt.backends[run.route.route]
    body = backend.prepare(run.request(run.route.model))  # the exact request, without any key
    opened = await rt.audit.opened(
        "model.call.opened", session_token=session_token_of(request), ids={"decision_id": decision.decision_id},
        fields={"step_no": step_no, "route": run.route.route, "backend": run.route.backend, "model": run.route.model,
                "rule": decision.rule, "data_resident": resident, "data_synthetic": synthetic,
                "cell_synthetic_demo": rt.settings.cell_synthetic_demo, "envelope_count": len(run.all_envelopes())},
        payloads=[model_payload("prompt", body)])
    started = time.monotonic()
    try:
        output = await backend.call(run, body)
    except IfpError as error:
        closed_fields = {"step_no": step_no, "stop_reason": None, "answered_by_model": None, "input_tokens": 0,
                         "output_tokens": 0, "duration_ms": int((time.monotonic() - started) * 1000),
                         # 7.3: what the vendor said, for the audit trail only (never the caller)
                         "vendor_status": getattr(error, "vendor_status", None),
                         "vendor_error_type": getattr(error, "vendor_error_type", None)}
        try:
            ref = await rt.audit.closed(opened, "model.call.closed", outcome="error", reason_code=error.code,
                                        fields=closed_fields)
            run.audit_refs.append(ref)
        except IfpError:
            log_event("model_call_close_not_audited", "error", ids={"run_id": run.run_id}, step_no=step_no)
        log_event("model_call_failed", "error", ids={"run_id": run.run_id}, step_no=step_no, code=error.code)
        await close_run(rt, run, "failed", outcome="error", reason_code=error.code, failure_code=error.code)
        raise
    if run.finished():  # closed while the call was in flight (6.6): the output is abandoned
        try:
            ref = await rt.audit.closed(opened, "model.call.closed", outcome="error", reason_code="cancelled",
                                        fields=_closed_fields(output, step_no, started, rt))
            run.audit_refs.append(ref)
        except IfpError:
            pass
        raise IfpError(409, "run_closed", RUN_CLOSED_MESSAGE)
    outcome, reason = ("refused", "model_refused") if output.kind == "refused" else ("ok", None)
    try:
        ref = await rt.audit.closed(opened, "model.call.closed", outcome=outcome, reason_code=reason,
                                    fields=_closed_fields(output, step_no, started, rt),
                                    payloads=[model_payload("response", output.raw)])
    except IfpError:
        log_event("model_output_discarded", "error", ids={"run_id": run.run_id}, step_no=step_no)
        await close_run(rt, run, "failed", outcome="error", reason_code="audit_unavailable",
                        failure_code="audit_unavailable")
        raise
    run.audit_refs.append(ref)
    run.usage["input_tokens"] += output.input_tokens
    run.usage["output_tokens"] += output.output_tokens
    return output


def _closed_fields(output: ModelOutput, step_no: int, started: float, rt: Runtime) -> dict:
    return {"step_no": step_no, "stop_reason": output.stop_reason, "answered_by_model": output.model,
            "input_tokens": output.input_tokens, "output_tokens": output.output_tokens,
            "duration_ms": int((time.monotonic() - started) * 1000),
            "vendor_status": output.vendor_status, "vendor_error_type": output.vendor_error_type}


@v1.post("/runs/{run_id}/steps")
async def next_step(run_id: str, body: StepBody, request: Request,
                    caller: Caller = Depends(require_caller(*CALLERS["steps"])),
                    claims: SessionClaims = Depends(require_session(AUDIENCE, check_open=True))) -> dict:
    rt = runtime_of(request)
    agent_kind(claims)
    run = await run_of(rt, run_id, claims)
    async with run.lock:
        if run.finished():
            raise IfpError(409, "run_closed", RUN_CLOSED_MESSAGE)
        if run.outstanding:
            raise IfpError(409, "tool_results_incomplete", INCOMPLETE_MESSAGE)
        if run.steps >= rt.settings.max_steps_per_run:
            await close_run(rt, run, "failed", outcome="error", reason_code="step_limit_reached",
                            failure_code="step_limit_reached")
            raise IfpError(409, "step_limit_reached", STEP_LIMIT_MESSAGE)
        # Routing is asked again with the stamps of every envelope so far; the route never changes.
        resident, synthetic = run.data_stamps()
        decision = await rt.decide_for(claims, resident, synthetic)  # 503 policy_unavailable: the run goes on
        # The run's route must still be permitted, and available: the local model's last health
        # check answered (5.3 available.local, branch 39). Otherwise the run ends refused.
        available = run.route.route != "local" or rt.local_available
        if not decision.permits(run.route.route) or not available:
            ref = await close_run(rt, run, "refused", outcome="refused", reason_code="no_model_permitted",
                                  failure_code=None)
            log_event("run_route_withdrawn", "warning", ids={"run_id": run.run_id, "decision_id": decision.decision_id},
                      route=run.route.route, rule=decision.rule, available=available)
            raise no_model(ref)
        step_no = run.steps + 1
        if run.route.plan_mode == "guided" and not run.looked_up() and not run.fallback:
            if not run.fallback_allowed():
                # The agent chose no operation: nothing was looked up, so no model is asked (branch 39).
                return await _nothing_looked_up(rt, run, step_no)
            # Branch 56b (api/llm-gateway.md 5.4): the fallback; the model may use one of the
            # candidates or write a query plan, in at most caps.query_plan_steps steps.
            run.fallback = True
            run.fallback_from_step = run.steps
            log_event("run_fallback", ids={"run_id": run.run_id}, step_no=step_no, candidates=len(run.candidates),
                      plan_steps=run.plan_steps)
        output = await _model_call(rt, run, request, decision, step_no, resident, synthetic)
        why = _unusable(run, output)
        if why is not None:  # told once inside the transcript, asked again within the same step
            run.rounds.append({"blocks": list(output.blocks), "results": [], "feedback": _feedback(output, why)})
            log_event("model_output_unusable", "warning", ids={"run_id": run.run_id}, step_no=step_no, attempt=1)
            output = await _model_call(rt, run, request, decision, step_no, resident, synthetic)
            if _unusable(run, output) is not None:
                run.rounds.append({"blocks": list(output.blocks), "results": []})
                run.steps = step_no
                run.usage["steps"] = run.steps
                await close_run(rt, run, "failed", outcome="error", reason_code="model_output_invalid",
                                failure_code="model_output_invalid")
                raise IfpError(502, "model_output_invalid", OUTPUT_INVALID_MESSAGE)
        run.steps = step_no
        run.usage["steps"] = run.steps
        run.rounds.append({"blocks": list(output.blocks), "results": []})
        audit_ref = run.audit_refs[-1]
        answer = {"run_id": run.run_id, "step_no": step_no, "kind": output.kind, "tool_requests": [],
                  "citation_count": None, "refusal": None, "audit_ref": audit_ref}
        if output.kind == "tool_requests":
            for call in output.tool_calls:
                tool = run.agent.tool(call["name"])
                run.outstanding[call["id"]] = ToolRequest(call["id"], tool.name, tool.operation(), dict(call["input"]))
                answer["tool_requests"].append({"request_id": call["id"], "operation": tool.name,
                                                "parameters": dict(call["input"])})
            log_event("step_done", ids={"run_id": run.run_id}, step_no=step_no, kind="tool_requests",
                      requests=len(output.tool_calls))
            return answer
        if output.kind == "final" and not run.looked_up():
            # model mode: the model asked for no tool; its text is not an answer (branch 39).
            run.steps = step_no
            run.usage["steps"] = run.steps
            return await _nothing_looked_up(rt, run, step_no, audit_ref=audit_ref)
        if output.kind == "refused":
            run.refusal = {"category": output.refusal_category, "code": "model_refused"}
            await close_run(rt, run, "refused", outcome="refused", reason_code="model_refused", strict=True)
            answer["refusal"] = dict(run.refusal)
            return answer
        recorded = run.record_answer(output.text)
        try:
            await close_run(rt, run, "final", outcome="ok", reason_code=None, strict=True)
        except IfpError:
            run.answer = None  # without run.closed the answer is not one of record
            run.failure_code = "audit_unavailable"
            run.status = "failed"
            raise
        answer["citation_count"] = len(recorded["citations"])
        log_event("step_done", ids={"run_id": run.run_id}, step_no=step_no, kind="final",
                  citations=len(recorded["citations"]), unresolved=recorded["unresolved_citations"])
        return answer


async def _nothing_looked_up(rt: Runtime, run: Run, step_no: int, *, audit_ref: str | None = None) -> dict:
    """6.3 (branch 39): the run looked nothing up. It ends refused, no_approved_query; the person
    is told that the agent has no approved query for this kind of question."""
    run.refusal = {"category": None, "code": NO_APPROVED_QUERY}
    ref = await close_run(rt, run, "refused", outcome="refused", reason_code=NO_APPROVED_QUERY, strict=True)
    log_event("step_done", ids={"run_id": run.run_id}, step_no=step_no, kind="refused", code=NO_APPROVED_QUERY)
    return {"run_id": run.run_id, "step_no": step_no, "kind": "refused", "tool_requests": [],
            "citation_count": None, "refusal": dict(run.refusal), "audit_ref": audit_ref or ref}


# ------------------------------------------------------------------ 6.4 hand back signed envelopes


def _code_of(value: str) -> str:
    return value if value in OPERATION_CODES else OPERATION_FAILED


def _check_results(rt: Runtime, run: Run, claims: SessionClaims, items: list[ResultItem]) -> list[Result]:
    """The checks of 6.4, per item, in order. One failing item refuses the whole call."""
    settings = rt.settings
    seen_envelopes: set[str] = set()
    seen_requests: set[str] = set()
    results: list[Result] = []
    new_envelopes = 0
    for item in items:
        if (item.envelope is None) == (item.error_code is None):
            raise invalid()
        operation = None
        if item.envelope is not None:
            body = verify_envelope(item.envelope, rt.keyset, signer="query-api",
                                   session_id=claims.sid, run_id=claims.run)  # 422, then 403
            envelope_id = body["envelope_id"]
            if envelope_id in run.envelope_ids or envelope_id in seen_envelopes:
                raise IfpError(409, "envelope_duplicate", DUPLICATE_MESSAGE)
            seen_envelopes.add(envelope_id)
            new_envelopes += 1
            operation = body["operation"].get("name")
        if run.mode == "model":
            asked = run.outstanding.get(item.request_id) if item.request_id is not None else None
            if asked is None or item.request_id in seen_requests:
                raise IfpError(409, "tool_request_unknown", UNKNOWN_REQUEST_MESSAGE)
            if item.envelope is not None:
                named = item.envelope["body"]["operation"]
                if named.get("contract") != claims.contract or named.get("name") != asked.operation:
                    raise IfpError(409, "tool_request_unknown", UNKNOWN_REQUEST_MESSAGE)
            seen_requests.add(item.request_id)
            operation = asked.tool
        else:
            if item.request_id is not None or run.steps > 0:
                raise IfpError(409, "tool_request_unknown", UNKNOWN_REQUEST_MESSAGE)
        if len(run.accepted) + new_envelopes > settings.max_envelopes_per_run:
            raise IfpError(409, "envelope_limit_reached", ENVELOPE_LIMIT_MESSAGE)
        error_code = _code_of(item.error_code) if item.error_code is not None else None
        reason = item.error_reason if error_code == "plan_invalid" and item.error_reason in query_plan.REASONS else None
        results.append(Result(request_id=item.request_id, envelope=item.envelope, error_code=error_code,
                              operation=operation, error_reason=reason))
    return results


@v1.post("/runs/{run_id}/tool-results")
async def tool_results(run_id: str, body: ToolResultsBody, request: Request,
                       caller: Caller = Depends(require_caller(*CALLERS["tool_results"])),
                       claims: SessionClaims = Depends(require_session(AUDIENCE, check_open=True))) -> dict:
    rt = runtime_of(request)

    async def refuse(error: IfpError) -> IfpError:
        return await call_refused(rt, request, error, caller=caller, claims=claims)

    try:
        agent_kind(claims)
    except IfpError as error:
        raise await refuse(error) from None
    run = await run_of(rt, run_id, claims)
    async with run.lock:
        if run.finished():
            raise await refuse(IfpError(409, "run_closed", RUN_CLOSED_MESSAGE))
        try:
            results = _check_results(rt, run, claims, body.results)
        except IfpError as error:
            raise await refuse(error) from None
        # The facts get their references in the order they enter; taken back if the call is refused.
        facts_before = len(run.facts)
        for result in results:
            if result.envelope is not None:
                run.add_facts(result.envelope)
        if run.route.route == "local" and run.prompt_chars(extra_results=results) > rt.release.caps["local_prompt_budget_chars"]:
            for fact in run.facts[facts_before:]:
                del run.refs[fact.fact_id]
            del run.facts[facts_before:]
            error = IfpError(413, "transcript_too_large", TOO_LARGE_MESSAGE)
            if run.mode == "guided" and len(results) == 1 and not run.accepted:
                # Not even one result fits: nothing can be answered (6.4; api/agent-runtime.md, 7).
                await close_run(rt, run, "failed", outcome="error", reason_code="transcript_too_large",
                                failure_code="transcript_too_large")
            raise await refuse(error)
        for result in results:
            if result.envelope is not None:
                run.accepted.append(result.envelope)
                run.envelope_ids.add(result.envelope["body"]["envelope_id"])
            else:
                run.operation_errors.append({"request_id": result.request_id, "operation": result.operation,
                                             "error_code": result.error_code})
            if run.mode == "model":
                run.rounds[-1]["results"].append(result)
                run.outstanding.pop(result.request_id, None)
            else:
                run.guided_results.append(result)
        log_event("results_accepted", ids={"run_id": run.run_id}, accepted=len(results),
                  outstanding=len(run.outstanding), envelopes=len(run.accepted))
        return {"run_id": run.run_id, "accepted": len(results), "outstanding": len(run.outstanding),
                "envelopes_in_run": len(run.accepted)}


# ------------------------------------------------------------------ 6.5 the answer of record, 6.6 close


@v1.get("/runs/{run_id}/answer")
async def answer_of_record(run_id: str, request: Request,
                           caller: Caller = Depends(require_caller(*CALLERS["answer"])),
                           claims: SessionClaims = Depends(require_session(AUDIENCE, check_open=True))) -> dict:
    rt = runtime_of(request)
    if request.query_params:
        raise invalid()
    agent_kind(claims)
    run = await run_of(rt, run_id, claims)
    if not run.finished():
        raise IfpError(409, "run_not_finished", NOT_FINISHED_MESSAGE)
    return run.answer_body()


@v1.post("/runs/{run_id}/close")
async def close(run_id: str, body: CloseBody, request: Request,
                caller: Caller = Depends(require_caller(*CALLERS["close"])),
                claims: SessionClaims = Depends(require_session(AUDIENCE, check_open=True))) -> dict:
    rt = runtime_of(request)
    agent_kind(claims)
    run = await run_of(rt, run_id, claims)
    if not run.finished():
        # Not under the run's lock: a model call in flight is abandoned, its output discarded.
        await close_run(rt, run, "cancelled", outcome="error", reason_code=body.reason)
    return {"run_id": run.run_id, "status": run.status}


# ------------------------------------------------------------------ background work


async def sweep(rt: Runtime) -> int:
    """End the open runs whose session has closed or expired (run.closed, reason_code
    session_ended), and forget finished runs after RUN_KEEP_SECONDS. Returns how many ended."""
    ended = 0
    now = time.time()
    for run in list(rt.runs.values()):
        if run.finished():
            continue
        over = now > run.claims.exp + LEEWAY_SECONDS
        if not over:
            try:
                await require_open(run.claims, rt.session_client)
            except IfpError as error:
                over = error.code == "session_closed"
        if over and not run.finished():
            async with run.lock:
                if not run.finished():
                    await close_run(rt, run, "failed", outcome="error", reason_code="session_ended",
                                    failure_code="session_ended")
                    ended += 1
    limit = time.monotonic() - rt.settings.run_keep_seconds
    for run_id, run in list(rt.runs.items()):
        if run.ended_at is not None and run.ended_at < limit:
            del rt.runs[run_id]
    return ended


async def sweeper(rt: Runtime, sleep=asyncio.sleep) -> None:
    while True:
        await sleep(SWEEP_EVERY_SECONDS)
        try:
            await sweep(rt)
        except Exception as exc:  # never let the sweep die
            log_event("sweep_failed", "error", exception=type(exc).__name__)


async def check_local(rt: Runtime) -> bool:
    """One health check of the local route (5.3 available.local): the stub is always available;
    the llama.cpp server when its GET /health answers 200. The state is kept in
    rt.local_available, and a change is logged once (never while it stays)."""
    try:
        now = rt.settings.local_route == "stub" or await rt.backends["local"].ready()
    except Exception:  # noqa: BLE001 - a check that breaks is a server that does not answer
        now = False
    if now != rt.local_available:
        log_event("local_route_available" if now else "local_route_unavailable", "info" if now else "warning",
                  local_route=rt.settings.local_route)
    rt.local_available = now
    return now


async def local_watch(rt: Runtime, sleep=asyncio.sleep) -> None:
    """The health check of the local model, at the start and then every
    LOCAL_HEALTH_INTERVAL_SECONDS, for as long as the service runs (branch 39). With
    LOCAL_ROUTE=stub nothing is asked: the route is always available."""
    if rt.settings.local_route == "stub":
        rt.local_available = True
        return
    while True:
        await check_local(rt)
        await sleep(rt.settings.local_health_interval_seconds)


async def record_release(rt: Runtime, sleep=asyncio.sleep) -> None:
    """release.loaded (section 9), with the fingerprints of the baked instructions and policy
    data, retried in the background until audit-service takes it."""
    pause = RELEASE_RETRY_FIRST_SECONDS
    fields = rt.release.release_fields()
    while True:
        try:
            audit_ref = await rt.audit.event("release.loaded", fields=fields)
            rt.released = True
            log_event("release_recorded", audit_ref=audit_ref, release=fields["release"])
            return
        except IfpError:
            log_event("release_not_recorded", "warning", retry_in=pause)
        await sleep(pause)
        pause = min(pause * 2, RELEASE_RETRY_MAX_SECONDS)


# ------------------------------------------------------------------ the application


def create_gateway_app(rt: Runtime, *, start_tasks: bool = True) -> FastAPI:
    async def keys() -> bool:
        cell = rt.settings.ifp_cell
        return (rt.keyset.find(f"{cell}.query-api.envelope") is not None
                and rt.keyset.find(f"{cell}.session-service.session") is not None)

    async def generated() -> bool:
        return rt.release.ready()

    async def _healthz(url: str) -> bool:
        if rt.http is None:
            return False
        try:
            return (await rt.http.get(url + "/healthz")).status_code == 200
        except httpx.HTTPError:
            return False

    async def session_service() -> bool:
        return await _healthz(rt.settings.session_url)

    async def policy() -> bool:
        return await rt.router.ready()

    async def audit() -> bool:
        return await _healthz(rt.settings.audit_url)

    async def local_route() -> bool:
        return await rt.backends["local"].ready()

    app = create_app(rt.settings, ready_checks={
        "keys": keys, "generated": generated, "session_service": session_service, "policy": policy,
        "audit": audit, "local_route": local_route})
    app.state.runtime = rt
    app.state.keyset = rt.keyset
    app.state.wall_scopes = rt.release.scopes
    app.state.session_client = rt.session_client
    app.state.audit = rt.audit  # the shared dependencies audit a refused credential with it
    app.include_router(v1)

    inner = app.router.lifespan_context

    @contextlib.asynccontextmanager
    async def lifespan(application: FastAPI):
        if rt.http is None:
            rt.http = httpx.AsyncClient(timeout=3.0, follow_redirects=False, trust_env=False)
        if start_tasks:
            rt.tasks.append(asyncio.create_task(record_release(rt)))
            rt.tasks.append(asyncio.create_task(sweeper(rt)))
            rt.tasks.append(asyncio.create_task(local_watch(rt)))
        try:
            async with inner(application):
                yield
        finally:
            for task in rt.tasks:
                task.cancel()
            await asyncio.gather(*rt.tasks, return_exceptions=True)
            rt.tasks.clear()
            for closer in (rt.audit.aclose, rt.router.aclose, getattr(rt.session_client, "aclose", None),
                           *(backend.aclose for backend in rt.backends.values())):
                if closer is not None:
                    with contextlib.suppress(Exception):
                        await closer()
            if rt.http is not None:
                await rt.http.aclose()
                rt.http = None

    app.router.lifespan_context = lifespan
    return app
