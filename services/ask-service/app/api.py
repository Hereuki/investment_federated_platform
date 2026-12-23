"""The API of ask-service (api/ask-service.md, section 5): the way in for people, called by the
portal only.

Every path except health needs both credentials on every call: the portal's service assertion
(allow-list: portal) and the signed-in person's exchanged Keycloak token. A path that names a
turn answers 404 not_found unless the token's `sub` is the turn's owner; an unknown id answers
the same, and both are audited as call.refused.

| 5.1 | GET  /v1/contexts                          | contexts, agents, views, model routes |
| 5.2 | GET  /v1/contexts/{context_id}/suggestions | suggested questions                   |
| 5.3 | POST /v1/turns                             | ask a question                        |
| 5.4 | GET  /v1/turns/{turn_id}/events            | the event stream, with resume         |
| 5.5 | POST /v1/turns/{turn_id}/cancel            | stop a turn                           |
| 5.6 | GET  /v1/turns/{turn_id}                   | read a turn, after a fresh check      |
| 5.7 | POST /v1/turns/{turn_id}/feedback          | rate an answer                        |
| 5.8 | GET  /healthz, /readyz                     | health                                |
| 5.9 | /v1/steward/..., /v1/oversight/...         | passed on to oversight-service        |
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime
import re
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from ifp_common import clock, deps
from ifp_common.app import create_app
from ifp_common.assertion import Caller, require_caller
from ifp_common.errors import IfpError
from ifp_common.hashes import question_hash
from ifp_common.ids import is_id, new_id
from ifp_common.keycloak import KeycloakClaims, require_person
from ifp_common.logging import log_event

from app import events as events_module
from app.events import done_from_row, sse
from app.reading import read_turn
from app.runtime import Runtime, Work
from app.store import IN_PROGRESS, SeqTaken
from app.turns import open_session, run_turn
from app.views import (context_item, contexts, live_builds, model_route, parse_ts, person_contexts, preview, refuse,
                       stamps_of, stored_route, suggestions)

AGENTS = ("research", "risk", "client", "trading", "ops")
RELEASE_RETRY_FIRST_SECONDS = 1.0
RELEASE_RETRY_MAX_SECONDS = 30.0
_SCOPE_ID = re.compile(r"^(eu|us)-[a-z0-9_]{1,40}$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_AUDIT_TEXT = re.compile(r"^[A-Za-z0-9_.:/@+=,#-]{0,200}$")


def runtime_of(request: Request) -> Runtime:
    return request.app.state.runtime


def person_token_of(request: Request) -> str:
    token, _ = deps.bearer_token(request)
    return token or ""


# ------------------------------------------------------------------ request bodies


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class TimeLatest(Strict):
    mode: Literal["latest"]


class TimeFixed(Strict):
    mode: Literal["fixed"]
    as_of: str
    known_at: str


class CrossRegion(Strict):
    cell: Literal["eu", "us"]
    context_id: str


class TurnBody(Strict):
    question: str
    context_id: str
    conversation_id: str | None
    agent: str
    time: Annotated[TimeLatest | TimeFixed, Field(discriminator="mode")]
    shown_model_routes: Annotated[list[Literal["local", "hosted"]], Field(max_length=2)]
    build_if_missing: bool
    cross_region: CrossRegion | None


class FeedbackBody(Strict):
    rating: Literal[1, -1]
    category: Literal["helpful", "wrong", "stale", "missing_source", "should_not_see"]


def invalid() -> IfpError:
    return IfpError(422, "validation_failed", "The request does not have the expected shape.")


def time_pair_of(body: TurnBody) -> dict:
    if body.time.mode == "latest":
        return {"mode": "latest"}
    as_of, known_at = body.time.as_of, body.time.known_at
    if not _DATE.fullmatch(as_of) or not _TIMESTAMP.fullmatch(known_at):
        raise invalid()
    try:
        day = datetime.date.fromisoformat(as_of)
    except ValueError:
        raise invalid() from None
    moment = parse_ts(known_at)
    if moment is None or moment > clock.now() + datetime.timedelta(seconds=5) or day > moment.date():
        raise invalid()
    return {"mode": "fixed", "as_of": as_of, "known_at": known_at}


# ------------------------------------------------------------------ ownership


async def owned_turn(request: Request, turn_id: str, person: KeycloakClaims, caller: Caller) -> dict:
    """The turn, if the token's `sub` is its owner. Otherwise 404 not_found - the same answer
    as for an id that does not exist - audited as call.refused with the asking person."""
    rt = runtime_of(request)
    row = await rt.store.turn(turn_id) if is_id(turn_id, "trn") else None
    if row is not None and row["owner_sub"] == person.sub:
        return row
    raise await not_found(request, person, caller)


async def not_found(request: Request, person: KeycloakClaims, caller: Caller) -> IfpError:
    """404 not_found for a turn or conversation the person does not own (or that does not
    exist), audited as call.refused with the asking person as actor (api/ask-service.md, 7)."""
    rt = runtime_of(request)
    error = refuse(404, "not_found")
    path = deps.request_path(request)
    try:
        error.audit_ref = await rt.audit.event(
            "call.refused", outcome="refused", reason_code="not_found",
            ids={"actor": "person:" + person.sub} if _AUDIT_TEXT.fullmatch("person:" + person.sub) else None,
            fields={"caller": caller.identity, "path": path if _AUDIT_TEXT.fullmatch(path) else None,
                    "method": request.method})
    except IfpError:
        pass  # refused either way; the audit client has logged its own failure
    log_event("turn_not_owned", "warning", code="not_found")
    return error


# ------------------------------------------------------------------ the routes

v1 = APIRouter(prefix="/v1")
PORTAL = require_caller("portal")
PERSON = require_person()


@v1.get("/contexts")
async def list_contexts(request: Request, caller: Caller = Depends(PORTAL),
                        person: KeycloakClaims = Depends(PERSON)) -> dict:
    if request.query_params:
        raise invalid()
    return await contexts(runtime_of(request), person_token_of(request))


@v1.get("/contexts/{context_id}/suggestions")
async def list_suggestions(context_id: str, request: Request, caller: Caller = Depends(PORTAL),
                           person: KeycloakClaims = Depends(PERSON)) -> dict:
    if request.query_params:
        raise invalid()
    return await suggestions(runtime_of(request), person_token_of(request), context_id)


@v1.post("/turns", status_code=201)
async def create_turn(body: TurnBody, request: Request, caller: Caller = Depends(PORTAL),
                      person: KeycloakClaims = Depends(PERSON)) -> dict:
    rt = runtime_of(request)
    settings = rt.settings
    token = person_token_of(request)
    # 1: shape.
    question = body.question.strip()
    if not 1 <= len(question) <= settings.question_max_chars:
        raise invalid()
    if not _SCOPE_ID.fullmatch(body.context_id) or (body.agent != "automatic" and body.agent not in AGENTS):
        raise invalid()
    if body.conversation_id is not None and not is_id(body.conversation_id, "cnv"):
        raise invalid()
    if len(set(body.shown_model_routes)) != len(body.shown_model_routes):
        raise invalid()
    time_pair = time_pair_of(body)
    # 2: the context is in the person's list.
    listed = await contexts_of(rt, token)
    item = context_item(listed, body.context_id)
    scope = rt.release.scope(body.context_id)
    if item is None or scope is None or scope.cell != settings.ifp_cell:
        raise refuse(403, "not_entitled")
    agents = [agent for agent in item.get("agents") or [] if rt.release.agent(agent) is not None]
    # 3-5: follow-up.
    conversation = None
    if body.conversation_id is not None:
        conversation = await rt.store.conversation(body.conversation_id)
        if conversation is None or conversation["owner_sub"] != person.sub:
            raise await not_found(request, person, caller)
        pinned = {"mode": conversation["time_mode"]}
        if conversation["time_mode"] == "fixed":
            pinned.update(as_of=conversation["as_of"].isoformat(), known_at=clock.ts(conversation["known_at"]))
        if (conversation["wall_scope"] != body.context_id or pinned != time_pair
                or body.agent not in ("automatic", conversation["agent"])):
            raise refuse(409, "conversation_pinned")
        last = await rt.store.last_turn(body.conversation_id)
        if last is not None and last["status"] in IN_PROGRESS:
            raise refuse(409, "turn_in_progress")
    # 6: turns in progress.
    if await rt.store.running_count(person.sub) >= settings.max_running_turns_per_person:
        raise refuse(429, "too_many_turns")
    # 7: a named agent is one of the context's agents for this person.
    if body.agent != "automatic" and body.agent not in agents:
        raise refuse(403, "policy_denied")
    # 8: routing.
    builds = await live_builds(rt, scope.id)
    if conversation is not None:
        agent, routed, reason = conversation["agent"], "chosen" if body.agent != "automatic" else "automatic", None
        if routed == "automatic":
            reason = "rule"
        if agent not in agents:
            raise refuse(403, "policy_denied")
    elif body.agent != "automatic":
        agent, routed, reason = body.agent, "chosen", None
    else:
        candidates = agents if time_pair["mode"] == "fixed" else [
            agent for agent in agents if (builds or {}).get(rt.release.agent(agent).projection)]
        choice = await rt.router.choose(scope.slug, question, candidates)
        if choice is None:
            raise refuse(409, "no_agent_for_context")
        agent, routed, reason = choice.agent, "automatic", choice.reason_code
    contract = rt.release.agent(agent)
    # 9: the model route of the chosen agent, compared with what the screen showed.
    build = (builds or {}).get(contract.projection) if time_pair["mode"] == "latest" else None
    route_answer = await preview(rt, scope.id, stamps_of(build))
    shown_route = model_route(route_answer)
    if shown_route["route"] != "none" and shown_route["route"] not in body.shown_model_routes:
        raise refuse(409, "model_route_not_shown")
    # 10: cross-region (the broker and the legs come with branch 34).
    if body.cross_region is not None:
        if not await rt.neighbours.broker_answers():
            raise refuse(503, "xregion_broker_unavailable")
        if not request.headers.get("X-IFP-Remote-Authorization"):
            raise invalid()
        raise refuse(403, "not_entitled")  # the context's cross_region list is empty until branch 34
    # 11: access - the session for this turn.
    conversation_id = body.conversation_id or new_id("cnv")
    turn_id, run_id = new_id("trn"), new_id("run")
    qh = question_hash(rt.question_key, question)
    session_token, session = await open_session(
        rt, person_token=token, context_id=scope.id, agent=agent, time_pair=time_pair,
        conversation_id=conversation_id, turn_id=turn_id, run_id=run_id, question_hash=qh, wait=rt.neighbours.request_wait)
    sid = session["sid"]
    seq = 1
    if conversation is not None:
        last = await rt.store.last_turn(conversation_id)
        seq = (last["seq"] + 1) if last else 1
    # 12: the question is recorded before anything is started.
    try:
        question_ref = await rt.audit.event(
            "question.received", session_token=session_token,
            fields={"agent": agent, "routed": routed, "route_reason_code": reason, "time_mode": time_pair["mode"],
                    "seq": seq},
            payloads=[{"kind": "question", "text": question}])
    except IfpError:
        await close_session_by_id(rt, sid, turn_id)
        raise refuse(503, "audit_unavailable") from None
    now = clock.now()
    new_conversation = None
    if conversation is None:
        new_conversation = {"conversation_id": conversation_id, "owner_sub": person.sub, "wall_scope": scope.id,
                            "agent": agent, "time_mode": time_pair["mode"],
                            "as_of": datetime.date.fromisoformat(time_pair["as_of"]) if time_pair["mode"] == "fixed"
                            else None,
                            "known_at": parse_ts(time_pair.get("known_at")), "created_at": now, "last_turn_at": now}
    row = {"turn_id": turn_id, "conversation_id": conversation_id, "seq": seq, "owner_sub": person.sub,
           "agent": agent, "routed": routed, "route_reason_code": reason, "model_route": stored_route(shown_route),
           "status": "running", "session_id": sid, "run_id": run_id, "question_ref": question_ref,
           "answer_ref": None, "refusal_code": None, "evidence_state": None, "created_at": now, "finished_at": None}
    try:
        seq = await rt.store.create_turn(new_conversation, row)
    except (SeqTaken, IfpError) as exc:
        await close_session_by_id(rt, sid, turn_id)
        if isinstance(exc, SeqTaken):
            raise refuse(409, "turn_in_progress") from None
        raise
    alternatives = [{"agent": other, "display_name": rt.release.agent(other).display_name}
                    for other in agents if other != agent]
    route = {"agent": agent, "display_name": contract.display_name, "routed": routed,
             "reason_code": "chosen" if routed == "chosen" else reason, "alternatives": alternatives,
             "model_route": shown_route}
    stream = rt.hub.open(turn_id)
    await stream.put("status", code="checking_access", detail=None)
    await stream.put("route", **route)
    await stream.put("status", code="access_confirmed", detail={"context_id": scope.id, "label": scope.label})
    work = Work(turn_id=turn_id, conversation_id=conversation_id, seq=seq, owner_sub=person.sub, scope=scope,
                agent=agent, contract=contract, question=question, time=time_pair, shown=list(body.shown_model_routes),
                build_if_missing=body.build_if_missing, route=route, question_ref=question_ref, person_token=token,
                session_token=session_token, sid=sid, run_id=run_id,
                expires_at=parse_ts(session.get("expires_at")) or now + datetime.timedelta(seconds=600),
                question_hash=qh, stream=stream)
    rt.work[turn_id] = work
    work.task = asyncio.create_task(run_turn(rt, work))
    log_event("turn_created", ids={"turn_id": turn_id, "conversation_id": conversation_id, "session_id": sid,
                                   "run_id": run_id}, agent=agent, routed=routed, reason=reason, seq=seq)
    return {"turn_id": turn_id, "conversation_id": conversation_id, "seq": seq, "status": "running",
            "context": {"context_id": scope.id, "label": scope.label, "region": scope.region},
            "route": route, "time": time_pair}


async def contexts_of(rt: Runtime, token: str) -> dict:
    return await person_contexts(rt, token)


async def close_session_by_id(rt: Runtime, sid: str, turn_id: str) -> None:
    try:
        response = await rt.neighbours.session.call("POST", f"/v1/sessions/{sid}/close", json={"reason": "turn_failed"})
        if response.status_code != 200:
            log_event("session_not_closed", "error", ids={"session_id": sid, "turn_id": turn_id},
                      status=response.status_code)
    except IfpError:
        log_event("session_not_closed", "error", ids={"session_id": sid, "turn_id": turn_id}, why="unreachable")


def _after(request: Request) -> int:
    header = request.headers.get("Last-Event-ID")
    names = set(request.query_params)
    if names - {"after"}:
        raise invalid()
    raw = header if header not in (None, "") else request.query_params.get("after")
    if raw in (None, ""):
        return 0
    if not raw.isdigit() or len(raw) > 9:
        raise invalid()
    return int(raw)


@v1.get("/turns/{turn_id}/events")
async def turn_events(turn_id: str, request: Request, caller: Caller = Depends(PORTAL),
                      person: KeycloakClaims = Depends(PERSON)):
    rt = runtime_of(request)
    row = await owned_turn(request, turn_id, person, caller)
    after = _after(request)
    stream = rt.hub.get(turn_id)
    headers = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
    media = "text/event-stream; charset=utf-8"
    if stream is None:
        # A finished turn whose events are gone (also after a restart): one `done` from the row.
        async def single():
            yield f"retry: {events_module.RETRY_MILLISECONDS}\n\n".encode("ascii")
            yield done_from_row(turn_id, row, after)

        return StreamingResponse(single(), media_type=media, headers=headers)
    return StreamingResponse(sse(stream, after), media_type=media, headers=headers)


@v1.post("/turns/{turn_id}/cancel")
async def cancel_turn(turn_id: str, request: Request, caller: Caller = Depends(PORTAL),
                      person: KeycloakClaims = Depends(PERSON)) -> dict:
    rt = runtime_of(request)
    row = await owned_turn(request, turn_id, person, caller)
    work = rt.work.get(turn_id)
    if work is None or work.task is None or row["status"] not in IN_PROGRESS:
        raise refuse(409, "turn_finished")
    if work.phase != "running":
        # Filing has begun: the turn ends as it ends.
        with contextlib.suppress(Exception):
            await asyncio.shield(work.task)
        raise refuse(409, "turn_finished")
    work.cancel_requested = True
    work.task.cancel()
    with contextlib.suppress(asyncio.CancelledError, Exception):
        await asyncio.shield(work.task)
    after = await rt.store.turn(turn_id)
    if after is None or after["status"] != "cancelled":
        raise refuse(409, "turn_finished")
    return {"turn_id": turn_id, "status": "cancelled"}


@v1.get("/turns/{turn_id}")
async def get_turn(turn_id: str, request: Request, caller: Caller = Depends(PORTAL),
                   person: KeycloakClaims = Depends(PERSON)) -> dict:
    rt = runtime_of(request)
    if request.query_params:
        raise invalid()
    row = await owned_turn(request, turn_id, person, caller)
    return await read_turn(rt, row, person_token_of(request))


@v1.post("/turns/{turn_id}/feedback")
async def feedback(turn_id: str, body: FeedbackBody, request: Request, caller: Caller = Depends(PORTAL),
                   person: KeycloakClaims = Depends(PERSON)) -> dict:
    rt = runtime_of(request)
    if (body.rating == 1) != (body.category == "helpful"):
        raise invalid()
    row = await owned_turn(request, turn_id, person, caller)
    if row["status"] != "answered" or not row.get("answer_ref"):
        raise refuse(409, "turn_not_answered")
    incident = body.category == "should_not_see"
    await rt.audit.event(
        "feedback.recorded",
        ids={"actor": "person:" + person.sub, "turn_id": turn_id, "conversation_id": row["conversation_id"],
             "wall_scope": row["wall_scope"]},
        fields={"answer_ref": row["answer_ref"], "rating": "up" if body.rating == 1 else "down",
                "category": body.category, "incident": incident})
    if incident:
        log_event("feedback_incident", "warning", ids={"turn_id": turn_id})
    return {"turn_id": turn_id, "rating": body.rating, "category": body.category,
            "created_at": clock.ts(clock.now())}


@v1.api_route("/steward/{rest:path}", methods=["GET", "POST", "DELETE"])
@v1.api_route("/oversight/{rest:path}", methods=["GET", "POST", "DELETE"])
async def pass_through(rest: str, request: Request, caller: Caller = Depends(PORTAL),
                       person: KeycloakClaims = Depends(PERSON)):
    """5.9: passed on to oversight-service unchanged (app/passthrough.py, branch 31)."""
    from app.passthrough import pass_on

    return await pass_on(runtime_of(request).neighbours.oversight, request)


# ------------------------------------------------------------------ background work


async def record_release(rt: Runtime, sleep=asyncio.sleep) -> None:
    """release.loaded at every start (section 7), retried in the background until audit-service
    takes it."""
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


async def prune_events(rt: Runtime, sleep=asyncio.sleep) -> None:
    while True:
        await sleep(30)
        rt.hub.prune()


# ------------------------------------------------------------------ the application


def create_ask_app(rt: Runtime, *, start_tasks: bool = True) -> FastAPI:
    settings = rt.settings
    nb = rt.neighbours

    async def db() -> bool:
        return await rt.store.ping()

    async def keys() -> bool:
        cell = settings.ifp_cell
        return (rt.keyset.find(f"{cell}.query-api.envelope") is not None
                and rt.keyset.find(f"{cell}.session-service.session") is not None and bool(rt.question_key))

    async def generated() -> bool:
        return rt.release.files_ok

    async def identity() -> bool:
        return await rt.keycloak.ready()

    async def session_service() -> bool:
        return await nb.healthz(settings.session_url)

    async def registry() -> bool:
        return await nb.healthz(settings.registry_url)

    async def query_api() -> bool:
        return await nb.healthz(settings.query_url)

    async def llm_gateway() -> bool:
        return await nb.healthz(settings.llm_gateway_url)

    async def audit() -> bool:
        return await nb.healthz(settings.audit_url)

    async def local_model() -> bool:
        return await nb.local_model()

    app = create_app(settings, ready_checks={
        "db": db, "keys": keys, "generated": generated, "identity": identity, "session_service": session_service,
        "registry": registry, "query_api": query_api, "llm_gateway": llm_gateway, "audit": audit,
        "local_model": local_model}, informational=frozenset({"local_model"}))
    app.state.runtime = rt
    app.state.keyset = rt.keyset
    app.state.wall_scopes = rt.release.scopes
    app.state.keycloak = rt.keycloak
    app.state.audit = rt.audit  # the shared dependencies audit a refused credential with it
    app.include_router(v1)

    inner = app.router.lifespan_context

    @contextlib.asynccontextmanager
    async def lifespan(application: FastAPI):
        # Before the server listens: the turns a restart cut off end as interrupted.
        interrupted = await rt.store.interrupt_left_over(clock.now())
        if interrupted:
            log_event("turns_interrupted", "warning", count=interrupted)
        if start_tasks:
            rt.tasks.append(asyncio.create_task(record_release(rt)))
            rt.tasks.append(asyncio.create_task(prune_events(rt)))
        try:
            async with inner(application):
                yield
        finally:
            for task in rt.tasks:
                task.cancel()
            await asyncio.gather(*rt.tasks, return_exceptions=True)
            rt.tasks.clear()
            for closer in (rt.audit.aclose, nb.aclose, getattr(rt.store, "aclose", None)):
                if closer is not None:
                    with contextlib.suppress(Exception):
                        await closer()

    app.router.lifespan_context = lifespan
    return app
