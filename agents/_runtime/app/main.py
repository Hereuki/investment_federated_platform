"""The agent runtime, demo-branch depth (api/agent-runtime.md).

Built: 5.1 start a run (`guided` mode, REST surface) with its event stream, 5.2 cancel, the
token checks of section 4. Every other path answers 501 (README, "Not built in the demo branch").
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import Annotated, Literal

from fastapi import Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, StringConstraints

from ifp_common.app import create_app
from ifp_common.assertion import Caller
from ifp_common.deps import bearer_token, keyset_of, require_caller
from ifp_common.errors import IfpError
from ifp_common.http import service_client
from ifp_common.keys import KeySet
from ifp_common.logging import log_event
from ifp_common.session import SessionClaims, verify_session_token
from ifp_common.stub import NOT_IMPLEMENTED_MESSAGE

from app import plan
from app.config import load_settings

settings = load_settings()
AGENT = settings.agent_id
_files: dict = {}


def files() -> tuple[dict, dict]:
    """The contract summary and the routing form of this agent, read once."""
    if not _files:
        _files["contract"] = plan.load("contracts", AGENT)
        _files["questions"] = plan.load("questions", AGENT)
    return _files["contract"], _files["questions"]


async def _keys_ok() -> bool:
    KeySet.load()
    return os.path.exists(os.path.join(settings.ifp_keys_dir, "own", "assertion.key"))


async def _generated_ok() -> bool:
    return files()[0].get("agent") == AGENT


app = create_app(settings, ready_checks={"keys": _keys_ok, "generated": _generated_ok})
gateway = service_client("llm-gateway", settings.llm_gateway_url, timeout=60.0)
query = service_client("query-api", settings.query_url, timeout=60.0)
started: set[str] = set()
running: dict[str, asyncio.Task] = {}

RunId = Annotated[str, StringConstraints(pattern=r"^run_[0-9a-f]{32}$")]


class TimePair(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["latest", "fixed"]
    as_of: str | None = None
    known_at: str | None = None


class StartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: RunId
    question: Annotated[str, StringConstraints(min_length=1, max_length=2000)]
    plan_mode: Literal["model", "guided"]
    time_pair: TimePair
    cross_region: bool


def _check_token(request: Request, run_id: str) -> tuple[str, SessionClaims]:
    """Section 4: signature, type, issuer, time, cell; holder, agent, wall scope; run."""
    token, _ = bearer_token(request)
    if not token:
        raise IfpError(401, "session_missing", "A session token is required.")
    # The container is the holder, not an audience: every agent token names query-api.
    claims = verify_session_token(token, "query-api", keyset_of(request.app))
    if claims.holder != settings.ifp_service:
        raise IfpError(403, "session_holder_mismatch", "This token is for another container.")
    if claims.kind != "agent" or claims.agent != AGENT or claims.wall_scope != settings.agent_wall_scope:
        raise IfpError(403, "wrong_agent_container", "This token is for another agent or wall scope.")
    if claims.run != run_id:
        raise IfpError(422, "validation_failed", "The run id is not the token's.")
    return token, claims


def _error_code(response) -> str:
    try:
        code = response.json()["error"]["code"]
        return code if isinstance(code, str) else "operation_failed"
    except Exception:
        return "operation_failed"


async def _run(body: StartRequest, token: str, claims: SessionClaims, emit) -> None:
    run_id = body.run_id
    operations = 0
    try:
        await emit("status", {"stage": "started"})
        await emit("status", {"stage": "planning"})
        contract, questions = files()
        chosen = plan.choose(body.question, questions, contract, settings.ifp_cell, settings.agent_wall_scope,
                             settings.agent_guided_max_operations)
        results = []
        for name, parameters in chosen:
            await emit("status", {"stage": "calling_operation"})
            path = f"/v1/{claims.contract}/{name}"
            try:
                response = await query.request("POST", path, json=parameters, bearer=token)
                code = None if response.status_code == 200 else _error_code(response)
            except IfpError as error:
                response, code = None, error.code
            operations += 1
            if code is None:
                envelope = response.json()
                facts = envelope.get("body", {}).get("facts", [])
                results.append({"request_id": None, "envelope": envelope, "error_code": None})
                await emit("tool", {"operation": name, "surface": "rest", "outcome": "ok", "error_code": None,
                                    "fact_count": len(facts), "envelope_id": envelope["body"]["envelope_id"]})
            else:
                results.append({"request_id": None, "envelope": None, "error_code": code})
                await emit("tool", {"operation": name, "surface": "rest", "outcome": "refused", "error_code": code,
                                    "fact_count": None, "envelope_id": None})
            log_event("operation_called", ids={"run_id": run_id}, operation=name, code=code)
        if results:
            await emit("status", {"stage": "handing_back"})
            gateway.pass_on(await gateway.request("POST", f"/v1/runs/{run_id}/tool-results",
                                                  json={"results": results}, bearer=token))
        await emit("status", {"stage": "calling_model"})
        step = gateway.pass_on(await gateway.request("POST", f"/v1/runs/{run_id}/steps", json={}, bearer=token))
        kind = step.json().get("kind")
        await emit("status", {"stage": "writing_answer"})
        outcome = {"final": "final", "refused": "refused"}.get(kind, "failed")
        await emit("done", {"outcome": outcome, "steps": 1, "operations": operations})
    except IfpError as error:
        await emit("error", {"code": error.code})
        await emit("done", {"outcome": "refused" if error.status == 403 else "failed", "steps": 0,
                            "operations": operations})
    except asyncio.CancelledError:
        await emit("done", {"outcome": "cancelled", "steps": 0, "operations": operations})
    log_event("run_done", ids={"run_id": run_id}, operations=operations)


@app.post("/v1/runs")
async def start_run(body: StartRequest, request: Request, caller: Caller = Depends(require_caller("ask-service"))):
    token, claims = _check_token(request, body.run_id)
    if body.run_id in started:
        raise IfpError(409, "run_already_started", "This run was started before.")
    if len(running) >= settings.agent_max_concurrent_runs:
        raise IfpError(429, "agent_busy", "Too many runs in progress.")
    if body.plan_mode != "guided" or body.cross_region:
        raise IfpError(501, "not_implemented", "Plan mode model and cross-region runs are not built in the demo branch.")
    started.add(body.run_id)
    events: asyncio.Queue = asyncio.Queue()
    counter = {"n": 0, "done": False}

    async def emit(kind: str, data: dict) -> None:
        counter["n"] += 1
        line = json.dumps({"run_id": body.run_id, **data}, separators=(",", ":"))
        await events.put(f"id: {counter['n']}\nevent: {kind}\ndata: {line}\n\n".encode())
        if kind == "done":
            counter["done"] = True
            await events.put(None)

    async def work() -> None:
        try:
            await asyncio.wait_for(_run(body, token, claims, emit), settings.agent_run_timeout_seconds)
        except asyncio.TimeoutError:
            await emit("error", {"code": "agent_timeout"})
            await emit("done", {"outcome": "failed", "steps": 0, "operations": 0})
        finally:
            running.pop(body.run_id, None)

    running[body.run_id] = asyncio.create_task(work())
    log_event("run_started", ids={"run_id": body.run_id})

    async def stream():
        try:
            while True:
                item = await events.get()
                if item is None:
                    return
                yield item
        finally:
            task = running.get(body.run_id)
            if task is not None and not task.done() and not counter["done"]:
                task.cancel()  # ask-service dropped the stream: the run is stopped

    return StreamingResponse(stream(), media_type="text/event-stream")


@app.post("/v1/runs/{run_id}/cancel")
async def cancel_run(run_id: RunId, request: Request, caller: Caller = Depends(require_caller("ask-service"))):
    _check_token(request, run_id)
    task = running.get(run_id)
    if task is None or task.done():
        raise IfpError(404, "not_found", "No such run in progress.")
    task.cancel()
    return {"run_id": run_id, "status": "cancelling"}


_ALL_METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]


@app.api_route("/{path:path}", methods=_ALL_METHODS, include_in_schema=False)
async def not_implemented(path: str) -> None:
    raise IfpError(501, "not_implemented", NOT_IMPLEMENTED_MESSAGE)
