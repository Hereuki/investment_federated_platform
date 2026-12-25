"""The agent runtime (image ifp/agent-runtime; contract docs/contracts/api/agent-runtime.md).

Started with: python -m ifp_common.serve app.main:app

    POST /v1/runs                    start a run; the answer is its event stream (5.1)
    POST /v1/runs/{run_id}/cancel    stop a run (5.2)
    GET  /healthz, /readyz           health (5.3)

Only `ask-service` may call. Each run is its own process (app.runs, app.worker). The container
checks the session token it is given - signature, cell, holder, agent, wall scope, run - but is
not one of its audiences and cannot ask whether the session is open: the query API and the
gateway ask that on every call the run makes.
"""

from __future__ import annotations

import contextlib
import re
from typing import Annotated, Literal

import httpx
from fastapi import Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ifp_common.app import create_app
from ifp_common.assertion import Caller
from ifp_common.deps import bearer_token, keyset_of, require_caller
from ifp_common.errors import IfpError
from ifp_common.keys import KeySet, own_private_key
from ifp_common.logging import log_event
from ifp_common.request_id import accept_or_new, current_request_id
from ifp_common.session import SessionClaims, verify_session_token
from ifp_common.walls import NOT_HELD

from ifp_common.caps import CapsProblem, load_caps

from app import team as team_module
from app.config import Settings, load_settings
from app.runs import AlreadyStarted, Busy, Supervisor

CALLERS = ("ask-service",)
# The caps of the image (policy/caps.yaml): only the numbers, extracted from
# generated/policy/data.json when the image is built, so the image still holds no policy data.
CAPS_FILE = "/app/generated/policy/caps.json"
RUNTIME_CAPS = ("agent_guided_max_operations",)
_RUN_ID = re.compile(r"^run_[0-9a-f]{32}$")
WRONG_CONTAINER_MESSAGE = "This container serves one agent and one wall scope; the session is for another."
HOLDER_MESSAGE = "The session does not belong to this agent container."
ALREADY_STARTED_MESSAGE = "This run was started before in this container."
BUSY_MESSAGE = "This agent container has as many runs in progress as it may."
NOT_FOUND_MESSAGE = "No such run is in progress."
INVALID_MESSAGE = "The request does not have the stated shape."
NOT_READY_MESSAGE = "This agent container's team layer is not ready."


class TimePair(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["latest", "fixed"]
    as_of: str | None = None
    known_at: str | None = None


class StartBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    run_id: Annotated[str, Field(pattern=r"^run_[0-9a-f]{32}$")]
    question: Annotated[str, Field(min_length=1, max_length=2000)]
    plan_mode: Literal["model", "guided"]
    time_pair: TimePair
    cross_region: bool


def invalid() -> IfpError:
    return IfpError(422, "validation_failed", INVALID_MESSAGE)


def check_session(request: Request, settings: Settings) -> tuple[str, SessionClaims]:
    """Section 4: the session token of a start or a cancel. Returns (token, claims)."""
    token, well_formed = bearer_token(request)
    if not well_formed:
        raise IfpError(401, "session_invalid", "The session could not be verified.")
    try:
        # The container is the token's holder, not one of its audiences: it does not check
        # `aud` for itself. Every agent session names llm-gateway, the one service every run
        # calls; a token without it is not an agent session for this container.
        claims = verify_session_token(token, "llm-gateway", keyset_of(request.app), None,
                                      cell=settings.ifp_cell, scopes=NOT_HELD)
    except IfpError as error:
        if error.code == "session_wrong_audience":
            raise IfpError(403, "wrong_agent_container", WRONG_CONTAINER_MESSAGE) from None
        raise
    if claims.holder != settings.ifp_service:
        raise IfpError(403, "session_holder_mismatch", HOLDER_MESSAGE)
    if claims.kind != "agent" or claims.agent != settings.agent_id or claims.wall_scope != settings.agent_wall_scope:
        raise IfpError(403, "wrong_agent_container", WRONG_CONTAINER_MESSAGE)
    return token, claims


class Runtime:
    """What the application holds: its settings, the team layer (or why it is not ready), the
    supervisor of the run processes."""

    def __init__(self, settings: Settings, team_dir: str = team_module.TEAM_DIR, command: list[str] | None = None,
                 caps_file: str = CAPS_FILE):
        self.settings = settings
        self.team_dir = team_dir
        self.team = None
        self.problem = None
        self.caps = None
        try:
            self.team = team_module.load_team(settings.agent_id, settings.agent_surface, team_dir)
        except team_module.TeamProblem as problem:
            self.problem = str(problem)
            log_event("team_layer_not_ready", "error", problem=self.problem[:200])
        try:
            self.caps = load_caps(RUNTIME_CAPS, caps_file)
        except CapsProblem as problem:
            # Like a broken team layer: the container starts, is not ready, and refuses runs.
            self.problem = str(problem)
            log_event("caps_not_ready", "error", problem=self.problem[:200])
        operations = frozenset(self.team.tools) if self.team else frozenset()
        self.supervisor = Supervisor(max_runs=settings.agent_max_concurrent_runs,
                                     timeout_seconds=settings.agent_run_timeout_seconds,
                                     operations=operations, command=command)


def create_runtime_app(runtime: Runtime):
    settings = runtime.settings

    async def keys_ready() -> bool:
        KeySet.load(settings.ifp_keys_dir, cell=settings.ifp_cell)
        own_private_key("assertion", settings.ifp_keys_dir)
        return True

    async def generated_ready() -> bool:
        return runtime.team is not None and runtime.team.agent == settings.agent_id and runtime.caps is not None

    def health_of(url: str):
        async def check() -> bool:
            async with httpx.AsyncClient(timeout=2.5, trust_env=False, follow_redirects=False) as client:
                return (await client.get(url.rstrip("/") + "/healthz")).status_code == 200
        return check

    @contextlib.asynccontextmanager
    async def lifespan(app):
        yield
        await runtime.supervisor.stop_all()

    app = create_app(settings, ready_checks={
        "keys": keys_ready, "generated": generated_ready,
        "query_api": health_of(settings.query_url), "llm_gateway": health_of(settings.llm_gateway_url),
    })
    app.router.lifespan_context = _chain(app.router.lifespan_context, lifespan)
    app.state.runtime = runtime
    app.state.wall_scopes = NOT_HELD  # the image holds no policy data

    @app.post("/v1/runs")
    async def start_run(request: Request, caller: Caller = Depends(require_caller(*CALLERS))) -> StreamingResponse:
        token, claims = check_session(request, settings)
        try:
            body = StartBody.model_validate_json(await request.body())
        except ValidationError:
            raise invalid() from None
        if body.run_id != claims.run:
            raise invalid()
        if body.time_pair.mode == "fixed" and (body.time_pair.as_of is None or body.time_pair.known_at is None):
            raise invalid()
        if runtime.team is None or runtime.caps is None:
            raise IfpError(503, "agent_error", NOT_READY_MESSAGE)
        request_id = accept_or_new(current_request_id())
        try:
            run = runtime.supervisor.reserve(body.run_id, claims.sid, request_id)
        except AlreadyStarted:
            raise IfpError(409, "run_already_started", ALREADY_STARTED_MESSAGE) from None
        except Busy:
            raise IfpError(429, "agent_busy", BUSY_MESSAGE) from None
        start = {
            "run_id": body.run_id, "question": body.question, "plan_mode": body.plan_mode,
            "cross_region": body.cross_region, "token": token, "request_id": request_id,
            "time_mode": claims.tp.get("mode", "latest"),  # the token's tp counts, not the body's
            "agent": settings.agent_id, "surface": settings.agent_surface, "cell": settings.ifp_cell,
            "scope": settings.scope_slug, "guided_max_operations": runtime.caps["agent_guided_max_operations"],
            "query_url": settings.query_url, "llm_gateway_url": settings.llm_gateway_url,
            "team_dir": runtime.team_dir,
        }
        try:
            await runtime.supervisor.launch(run, start)
        except Exception as exc:  # noqa: BLE001 - the process could not be started
            run.finished = True
            runtime.supervisor.active.pop(run.run_id, None)
            log_event("run_process_not_started", "error", ids={"run_id": run.run_id}, exception=type(exc).__name__)
            raise IfpError(503, "agent_error", NOT_READY_MESSAGE) from None
        del start, token
        return StreamingResponse(runtime.supervisor.stream(run), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @app.post("/v1/runs/{run_id}/cancel")
    async def cancel_run(run_id: str, request: Request,
                         caller: Caller = Depends(require_caller(*CALLERS))) -> dict:
        _, claims = check_session(request, settings)
        if not _RUN_ID.fullmatch(run_id) or claims.run != run_id:
            raise IfpError(404, "not_found", NOT_FOUND_MESSAGE)
        if await request.body():
            raise invalid()
        run = runtime.supervisor.find(run_id)
        if run is None or run.sid != claims.sid:
            raise IfpError(404, "not_found", NOT_FOUND_MESSAGE)
        await runtime.supervisor.cancel(run)
        log_event("run_cancelled", ids={"run_id": run_id, "session_id": claims.sid})
        return {"run_id": run_id, "status": "cancelling"}

    return app


def _chain(first, second):
    @contextlib.asynccontextmanager
    async def both(app):
        async with first(app), second(app):
            yield
    return both


def build_app():
    settings = load_settings()
    return create_runtime_app(Runtime(settings))


app = build_app()
