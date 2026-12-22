"""ask-service, demo-branch depth (api/ask-service.md).

Built: 5.1 contexts, 5.3 new turns (no follow-up, `latest` only, no cross-region), 5.4 the
event stream with resume, 5.6 read a turn (from the event buffer), and the life of a turn of
section 6 without build requests, history and cross-region legs. Turns live in memory. Every
other path answers 501 (README, "Not built in the demo branch").
"""

from __future__ import annotations

import asyncio
import datetime
import json
import os
import re
import time
from typing import Annotated, Literal

from fastapi import Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, StringConstraints

from ifp_common.app import create_app
from ifp_common.assertion import Caller
from ifp_common.audit import AuditClient
from ifp_common.clock import now, ts
from ifp_common.deps import keyset_of, require_caller
from ifp_common.envelope import verify_envelope
from ifp_common.errors import IfpError
from ifp_common.hashes import question_hash
from ifp_common.http import service_client
from ifp_common.ids import new_id
from ifp_common.keys import KeySet, load_secret
from ifp_common.logging import log_event
from ifp_common.stub import NOT_IMPLEMENTED_MESSAGE
from ifp_common.walls import DEFAULT_POLICY_DATA

from app.config import load_settings
from app.identity import KeycloakKeys

settings = load_settings()
CELL, REGION = settings.ifp_cell, settings.ifp_region

with open(DEFAULT_POLICY_DATA, encoding="utf-8") as _f:
    POLICY = json.load(_f)
    POLICY = POLICY.get("ifp", POLICY)

# Display data of the agents (agents/<agent>/agent.yaml); a compiled contract in the image
# (generated/contracts/<agent>.json) adds the operation summaries.
AGENTS = {
    "research": ("Research agent", "Issuers with their peers, suppliers, officers, ESG scores and deal events."),
    "risk": ("Risk agent", "Holdings, factor exposures, benchmarks and macro links of a mandate."),
    "client": ("Client agent", "The client, contact, objective, restrictions and regulation of a mandate."),
    "trading": ("Trading agent", "Positions of a mandate, instruments, venues, closing prices and live prices."),
    "ops": ("Ops agent", "Funds, their domiciles, regulations and holdings, and the state of data products."),
}
CONTRACTS_DIR = "/app/generated/contracts"


def contract_of(agent: str) -> dict:
    path = os.path.join(CONTRACTS_DIR, agent + ".json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    return {"contract": agent, "operations": [], "guarantees": {"max_build_age_hours": 168}}


MESSAGES = {
    "not_entitled": "You are not entitled to this working context.",
    "policy_denied": "The policy does not allow this.",
    "build_unavailable": "There is no view to answer from yet.",
    "build_too_stale": "The view is older than this agent allows.",
    "no_model_permitted": "No language model may receive this data.",
    "model_route_not_shown": "The model route changed after it was shown.",
    "model_refused": "The model declined to answer.",
    "run_failed": "The agent could not finish its work.",
    "transcript_too_large": "The evidence is more than the model can read at once.",
    "answer_not_recorded": "The answer could not be recorded, so it is not shown.",
    "agent_unavailable": "The agent cannot be reached.",
    "cancelled": "The turn was cancelled.",
}
REFUSED_CODES = {"not_entitled", "policy_denied", "no_build_for_time_pair", "build_too_stale", "build_unavailable",
                 "no_model_permitted", "model_route_not_shown", "model_refused", "live_needs_latest",
                 "live_db_unavailable", "validation_failed", "not_found"}

session_service = service_client("session-service", settings.session_url)
registry = service_client("registry-api", settings.registry_url)
gateway = service_client("llm-gateway", settings.llm_gateway_url, timeout=30.0)
audit_client = service_client("audit-service", settings.audit_url)
audit = AuditClient(settings.audit_url)
keycloak = KeycloakKeys(session_service, settings.keycloak_issuer, settings.platform_audience,
                        f"ifp-portal-{CELL}", settings.keycloak_jwks_cache_seconds)
_local_model = {"at": 0.0, "value": False}


async def _keys_ok() -> bool:
    KeySet.load()
    return os.path.exists(os.path.join(settings.ifp_keys_dir, "own", "question-hash.key"))


async def _identity_ok() -> bool:
    return bool((await keycloak.jwks())["keys"])


async def _healthz(client) -> bool:
    try:
        return (await client.request("GET", "/healthz")).status_code == 200
    except IfpError:
        return False


async def _session_ok() -> bool:
    return await _healthz(session_service)


async def _gateway_ok() -> bool:
    return await _healthz(gateway)


async def _local_model_ok() -> bool:
    if time.monotonic() - _local_model["at"] > 15:
        try:
            response = await gateway.request("GET", "/readyz")
            _local_model["value"] = response.json().get("checks", {}).get("local_route") is True
        except (IfpError, ValueError, AttributeError):
            _local_model["value"] = False
        _local_model["at"] = time.monotonic()
    return _local_model["value"]


app = create_app(settings, ready_checks={"keys": _keys_ok, "identity": _identity_ok, "session_service": _session_ok,
                                         "llm_gateway": _gateway_ok, "local_model": _local_model_ok},
                 informational=frozenset({"local_model"}))
app.state.audit = audit
portal_only = require_caller("portal")
turns: dict[str, "Turn"] = {}


# ------------------------------------------------------------------ helpers


def _scope(context_id: str) -> dict | None:
    scope = POLICY["wall_scopes"].get(context_id)
    return scope if scope and scope["cell"] == CELL else None


def _walls(scope: dict) -> list[dict]:
    return [{"id": w, "kind": POLICY["walls"][w]["kind"], "label": POLICY["walls"][w]["label"]}
            for w in sorted(scope["walls"])]


async def _contexts(person) -> list[dict]:
    response = session_service.pass_on(await session_service.request("GET", "/v1/contexts", bearer=person.token))
    return response.json()["items"]


async def _live_builds(context_id: str) -> dict:
    """projection -> live build of this wall scope; {} when the registry cannot say."""
    try:
        response = await registry.request("GET", "/v1/live-builds", params={"wall_scope": context_id})
        if response.status_code != 200:
            return {}
        return {item["projection"]: item for item in response.json()["items"]}
    except (IfpError, ValueError, KeyError, TypeError):
        return {}


def _engine(backend: str | None) -> str | None:
    return "hosted_api" if backend == "anthropic" else backend


async def _model_route(context_id: str, build: dict | None) -> dict:
    stamp = None if build is None else {k: build[k] for k in ("build_id", "synthetic", "resident")}
    try:
        response = await gateway.request("POST", "/v1/route-preview", json={"wall_scope": context_id, "build": stamp})
        body = gateway.pass_on(response).json()
    except (IfpError, ValueError):
        return {"route": "none", "engine": None, "rule": None, "hosted_configured": False}
    return {"route": body["route"] or "none", "engine": _engine(body["backend"]), "rule": body["rule"],
            "hosted_configured": body["hosted_configured"]}


async def _context_item(item: dict) -> dict:
    scope = POLICY["wall_scopes"][item["context_id"]]
    walls = _walls(scope)
    builds = await _live_builds(item["context_id"])
    agents = []
    for n, agent in enumerate(item["agents"]):
        build = builds.get(agent)
        contract = contract_of(agent)
        agents.append({
            "agent": agent, "display_name": AGENTS[agent][0], "description": AGENTS[agent][1], "default": n == 0,
            "view": {"state": "live" if build else "missing", "built_at": build["published_at"] if build else None,
                     "max_age_hours": contract["guarantees"]["max_build_age_hours"]},
            "model_route": await _model_route(item["context_id"], build),
        })
    routes = []
    for agent in agents:
        if agent["model_route"]["route"] != "none" and agent["model_route"]["route"] not in routes:
            routes.append(agent["model_route"]["route"])
    return {"context_id": item["context_id"], "label": scope["label"], "region": scope["region"],
            "barrier": walls[0]["kind"] if walls else "none", "walls": walls, "agents": agents,
            "automatic_model_routes": routes, "cross_region": []}


# ------------------------------------------------------------------ 5.1 contexts


@app.get("/v1/contexts")
async def get_contexts(request: Request, caller: Caller = Depends(portal_only)):
    person = await keycloak.person(request)
    items = [await _context_item(item) for item in await _contexts(person)]
    return {"items": items, "next_cursor": None}


# ------------------------------------------------------------------ turns


class Turn:
    def __init__(self, **kw):
        self.__dict__.update(kw)
        self.events: list[tuple[str, dict]] = []
        self.changed = asyncio.Event()
        self.status = "running"
        self.finished_at: str | None = None
        self.ended_mono: float | None = None
        self.refusal: dict | None = None
        self.receipt: dict | None = None
        self.content: dict | None = None
        self.run_open = False

    def add(self, kind: str, data: dict) -> None:
        seq = len(self.events) + 1
        self.events.append((kind, {"turn_id": self.turn_id, "seq": seq, "at": ts(now()), **data}))
        self.changed.set()
        self.changed = asyncio.Event()


def _forget_old_events() -> None:
    limit = time.monotonic() - settings.event_buffer_seconds
    for turn in turns.values():
        if turn.ended_mono is not None and turn.ended_mono < limit and turn.events:
            turn.events, turn.content = [], None


def _owned(turn_id: str, person) -> Turn:
    turn = turns.get(turn_id)
    if turn is None or turn.owner != person.sub:
        raise IfpError(404, "not_found", "There is no such turn.")
    return turn


class TimePair(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["latest", "fixed"]
    as_of: str | None = None
    known_at: str | None = None


class CrossRegion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cell: str
    context_id: str


class NewTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: Annotated[str, StringConstraints(min_length=1)]
    context_id: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    conversation_id: str | None
    agent: Literal["automatic", "research", "risk", "client", "trading", "ops"]
    time: TimePair
    shown_model_routes: list[Literal["local", "hosted"]]
    build_if_missing: bool
    cross_region: CrossRegion | None


async def _close_session(turn: Turn, reason: str) -> None:
    try:
        response = await session_service.request("POST", f"/v1/sessions/{turn.sid}/close", json={"reason": reason})
        if response.status_code != 200:
            raise IfpError(503, "session_service_unavailable", "")
    except IfpError:
        log_event("session_not_closed", "warning", ids={"session_id": turn.sid, "turn_id": turn.turn_id})


# ------------------------------------------------------------------ 5.3 ask a question


@app.post("/v1/turns", status_code=201)
async def create_turn(body: NewTurn, request: Request, caller: Caller = Depends(portal_only)):
    person = await keycloak.person(request)
    question = body.question.strip()
    if not 1 <= len(question) <= settings.question_max_chars:
        raise IfpError(422, "validation_failed", "The question is empty or too long.")
    if body.conversation_id is not None or body.cross_region is not None or body.time.mode != "latest":
        raise IfpError(501, "not_implemented", "Follow-ups, fixed time pairs and cross-region totals are not built in the demo branch.")
    item = next((i for i in await _contexts(person) if i["context_id"] == body.context_id), None)
    if item is None or _scope(body.context_id) is None:
        raise IfpError(403, "not_entitled", MESSAGES["not_entitled"])
    running = sum(1 for t in turns.values() if t.owner == person.sub and t.status == "running")
    if running >= settings.max_running_turns_per_person:
        raise IfpError(429, "too_many_turns", "Too many questions are in progress.")
    if body.agent != "automatic" and body.agent not in item["agents"]:
        raise IfpError(403, "policy_denied", "Your role may not use this agent here.")
    builds = await _live_builds(body.context_id)
    if body.agent == "automatic":
        candidates = [a for a in item["agents"] if a in builds]
        if not candidates:
            raise IfpError(409, "no_agent_for_context", "No agent can answer in this context now.")
        agent = candidates[0]  # one candidate: rule; several: the role's default (no embedding in the demo)
        routed, reason_code = "automatic", "rule" if len(candidates) == 1 else "role_default"
    else:
        agent, routed, reason_code = body.agent, "chosen", "chosen"
    model_route = await _model_route(body.context_id, builds.get(agent))
    if model_route["route"] != "none" and model_route["route"] not in body.shown_model_routes:
        raise IfpError(409, "model_route_not_shown", "The model route was not shown before sending.")

    turn_id, conversation_id, run_id = new_id("trn"), new_id("cnv"), new_id("run")
    opened = session_service.pass_on(await session_service.request("POST", "/v1/sessions", bearer=person.token, json={
        "context_id": body.context_id, "agent": agent, "time_pair": {"mode": "latest"},
        "conversation_id": conversation_id, "turn_id": turn_id, "run_id": run_id,
        "question_hash": question_hash(load_secret("question-hash"), question)})).json()
    scope = _scope(body.context_id)
    context = {"context_id": body.context_id, "label": scope["label"], "region": scope["region"]}
    route = {"agent": agent, "display_name": AGENTS[agent][0], "routed": routed, "reason_code": reason_code,
             "alternatives": [{"agent": a, "display_name": AGENTS[a][0]} for a in item["agents"] if a != agent],
             "model_route": model_route}
    turn = Turn(turn_id=turn_id, conversation_id=conversation_id, seq=1, owner=person.sub, context=context,
                route=route, time={"mode": "latest"}, agent=agent, slug=scope["slug"], question=question,
                shown=list(body.shown_model_routes), token=opened["session_token"], sid=opened["session"]["sid"],
                run_id=run_id, created_at=ts(now()))
    try:
        turn.question_ref = await audit.event(
            "question.received", session_token=turn.token, payloads=[{"kind": "question", "text": question}],
            fields={"agent": agent, "routed": routed, "route_reason_code": None if routed == "chosen" else reason_code,
                    "time_mode": "latest", "seq": 1})
    except IfpError:
        await _close_session(turn, "turn_failed")
        raise
    turns[turn_id] = turn
    turn.add("status", {"code": "checking_access", "detail": None})
    turn.add("route", dict(route))
    turn.add("status", {"code": "access_confirmed", "detail": {"context_id": context["context_id"],
                                                               "label": context["label"]}})
    turn.task = asyncio.create_task(_life(turn))
    log_event("turn_started", ids={"turn_id": turn_id, "session_id": turn.sid, "run_id": run_id}, agent=agent)
    return {"turn_id": turn_id, "conversation_id": conversation_id, "seq": 1, "status": "running",
            "context": context, "route": route, "time": turn.time}


# ------------------------------------------------------------------ 6. the life of a turn


class Ending(Exception):
    def __init__(self, code: str, status: str | None = None, audit_ref: str | None = None):
        super().__init__(code)
        self.code = code
        self.status = status or ("refused" if code in REFUSED_CODES else "failed")
        self.audit_ref = audit_ref


def _parse_sse(text: str) -> list[tuple[str, dict]]:
    out = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        kind, data = None, None
        for line in block.split("\n"):
            if line.startswith("event:"):
                kind = line[6:].strip()
            elif line.startswith("data:"):
                try:
                    data = json.loads(line[5:].strip())
                except ValueError:
                    data = None
        if kind and isinstance(data, dict):
            out.append((kind, data))
    return out


def _age_seconds(stamp: str) -> int:
    then = datetime.datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
    return int((now() - then).total_seconds())


async def _view(turn: Turn) -> dict:
    try:
        response = await registry.request("POST", "/v1/builds/resolve", json={
            "projection": turn.agent, "wall_scope": turn.context["context_id"], "time_pair": {"mode": "latest"}})
    except IfpError:
        raise Ending("registry_api_unavailable") from None
    if response.status_code == 404:
        raise Ending("build_unavailable")
    if response.status_code != 200:
        raise Ending("registry_api_unavailable")
    resolved = response.json()
    build = resolved["build"]
    max_age = contract_of(turn.agent)["guarantees"]["max_build_age_hours"] * 3600
    if _age_seconds(build["published_at"]) > max_age:
        raise Ending("build_too_stale")
    resolved["max_age_seconds"] = max_age
    return resolved


async def _open_run(turn: Turn, build: dict) -> dict:
    try:
        response = await gateway.request("POST", "/v1/runs", bearer=turn.token, json={
            "question": turn.question, "history": [],
            "build": {k: build[k] for k in ("build_id", "synthetic", "resident")},
            "accept_model_routes": turn.shown})
    except IfpError:
        raise Ending("llm_gateway_unavailable") from None
    if response.status_code == 201:
        turn.run_open = True
        return response.json()
    code = _code(response)
    if code == "no_model_permitted":
        raise Ending(code)
    if code == "model_route_not_accepted":
        raise Ending("model_route_not_shown")
    if code == "transcript_too_large" or code.endswith("_unavailable"):
        raise Ending(code, "failed")
    raise Ending("run_failed")


def _code(response) -> str:
    try:
        code = response.json()["error"]["code"]
        return code if isinstance(code, str) and re.fullmatch(r"[a-z][a-z0-9_]*", code) else "run_failed"
    except Exception:
        return "run_failed"


async def _watch_agent(turn: Turn, run: dict) -> None:
    """Start the agent and reduce its stream to known words (section 6, step 7)."""
    agent = service_client(f"agent-{turn.agent}-{turn.slug}",
                           settings.agent_url_template.format(agent=turn.agent, scope=turn.slug),
                           timeout=float(settings.turn_timeout_seconds))
    operations = {op["name"]: op["summary"] for op in contract_of(turn.agent)["operations"]}
    try:
        response = await agent.request("POST", "/v1/runs", bearer=turn.token, json={
            "run_id": turn.run_id, "question": turn.question, "plan_mode": run["plan_mode"],
            "time_pair": {"mode": "latest"}, "cross_region": False})
    except IfpError:
        raise Ending("agent_unavailable") from None
    finally:
        await agent.aclose()
    if response.status_code == 429 or response.status_code >= 500:
        raise Ending("agent_unavailable")
    if response.status_code != 200:
        raise Ending("run_failed")
    writing = False
    for kind, data in _parse_sse(response.text):
        if kind == "tool" and data.get("operation") in operations:
            turn.add("status", {"code": "calling_operation",
                                "detail": {"operation": data["operation"], "summary": operations[data["operation"]]}})
        elif kind == "status" and data.get("stage") in ("calling_model", "writing_answer") and not writing:
            writing = True
            turn.add("status", {"code": "writing_answer", "detail": {"route": run["route"]}})


async def _answer_of_record(turn: Turn) -> dict:
    try:
        response = await gateway.request("GET", f"/v1/runs/{turn.run_id}/answer", bearer=turn.token)
    except IfpError:
        raise Ending("llm_gateway_unavailable") from None
    if response.status_code != 200:
        raise Ending("run_failed")
    answer = response.json()
    turn.run_open = answer["status"] == "open"
    if answer["status"] == "refused":
        raise Ending("model_refused")  # filing a model's refusal is not built in the demo branch
    if answer["status"] != "final":
        code = answer.get("failure_code") or "run_failed"
        keep = code in ("no_model_permitted", "transcript_too_large") or code.endswith("_unavailable")
        raise Ending(code if keep else "run_failed")
    if not answer["envelopes"] and answer["operation_errors"]:
        raise Ending(answer["operation_errors"][0]["error_code"], "refused")
    return answer


def _check_evidence(turn: Turn, answer: dict) -> dict:
    """Section 6, step 9."""
    kept, dropped = [], 0
    for envelope in answer["envelopes"]:
        try:
            verify_envelope(envelope, keyset_of(app), signer="query-api", session_id=turn.sid, run_id=turn.run_id)
            kept.append(envelope)
        except IfpError:
            dropped += 1
    facts = {f["fact_id"] for e in kept for f in e["body"]["facts"]}
    citations, citations_dropped = [], 0
    for citation in answer["answer"]["citations"]:
        ok = citation["fact_id"] in facts
        citations_dropped += 0 if ok else 1
        citations.append({"marker": citation["marker"], "fact_id": citation["fact_id"] if ok else None,
                          "verified": ok})
    clean = dropped == 0 and citations_dropped == 0 and answer["answer"]["unresolved_citations"] == 0
    return {"envelopes": kept, "citations": citations, "evidence_dropped": dropped,
            "citations_dropped": citations_dropped, "evidence_state": "verified" if clean else "incomplete",
            "fact_count": len(facts)}


async def _file(turn: Turn, answer: dict, checked: dict) -> dict:
    model = answer["model"]
    operations = [f"{e['body']['operation']['contract']}/{e['body']['operation']['name']}" for e in checked["envelopes"]]
    try:
        response = await audit_client.request("POST", "/v1/answers", bearer=turn.token, json={
            "question_ref": turn.question_ref, "outcome": "ok", "reason_code": None,
            "answer": {"text": answer["answer"]["text"],
                       "citations": [{"marker": c["marker"], "fact_id": c["fact_id"]}
                                     for c in checked["citations"] if c["verified"]]},
            "envelopes": checked["envelopes"],
            "fields": {"evidence_state": checked["evidence_state"], "envelope_count": len(checked["envelopes"]),
                       "fact_count": checked["fact_count"],
                       "citation_count": sum(1 for c in checked["citations"] if c["verified"]),
                       "evidence_dropped": checked["evidence_dropped"],
                       "citations_dropped": checked["citations_dropped"], "model_route": model["route"],
                       "model": model["model"], "operations": operations, "gateway_refs": answer["audit_refs"],
                       "agent": turn.agent, "engine": _engine(model["backend"]), "plan_mode": model["plan_mode"]}})
    except IfpError:
        raise Ending("answer_not_recorded", "not_recorded") from None
    if response.status_code != 201:
        raise Ending("answer_not_recorded", "not_recorded")
    return response.json()


def _receipt(turn: Turn, answer: dict, checked: dict, resolved: dict, filed: dict) -> dict:
    model = answer["model"]
    bodies = [e["body"] for e in checked["envelopes"]]
    builds, seen = [], set()
    for body in bodies:
        build = body["build"]
        if build and build["build_id"] not in seen:
            seen.add(build["build_id"])
            builds.append({"build_id": build["build_id"], "built_at": build["built_at"],
                           "age_seconds": _age_seconds(build["built_at"]),
                           "max_age_seconds": resolved["max_age_seconds"]})
    return {
        "audit_ref": filed["answer_ref"], "evidence_state": checked["evidence_state"],
        "dropped_items": checked["evidence_dropped"] + checked["citations_dropped"],
        "model": {"route": model["route"], "engine": _engine(model["backend"]), "name": model["model"],
                  "ran_in": f"{REGION} cell" if model["location"] == "in_cell" else "hosted API",
                  "plan_mode": model["plan_mode"]},
        "operations": [{**{k: b["operation"][k] for k in ("contract", "name", "template_version", "surface")},
                        "audit_ref": b["audit_ref"]} for b in bodies],
        "builds": builds, "versions": bodies[0]["versions"] if bodies else None, "cross_region": None,
    }


async def _life(turn: Turn) -> None:
    try:
        resolved = await asyncio.wait_for(_answered(turn), settings.turn_timeout_seconds)
        return resolved
    except asyncio.TimeoutError:
        error = Ending("run_failed")
    except Ending as ending:
        error = ending
    except Exception as exc:  # a broken step fails the turn, never the service
        log_event("turn_error", "error", ids={"turn_id": turn.turn_id}, kind=type(exc).__name__)
        error = Ending("run_failed")
    if turn.run_open:
        try:
            await gateway.request("POST", f"/v1/runs/{turn.run_id}/close", bearer=turn.token,
                                  json={"reason": "turn_failed"})
        except IfpError:
            pass
    await _close_session(turn, "turn_failed")
    turn.status, turn.finished_at, turn.ended_mono = error.status, ts(now()), time.monotonic()
    turn.refusal = {"code": error.code, "message": MESSAGES.get(error.code, "The question could not be answered."),
                    "audit_ref": error.audit_ref}
    turn.add("error", {**turn.refusal, "fatal": True, "can_build": False})
    turn.add("done", {"status": turn.status, "receipt_ref": None, "evidence_state": None})
    log_event("turn_ended", ids={"turn_id": turn.turn_id}, status=turn.status, code=error.code)


async def _answered(turn: Turn) -> None:
    resolved = await _view(turn)
    build = resolved["build"]
    turn.add("status", {"code": "reading_view", "detail": {"built_at": build["published_at"]}})
    run = await _open_run(turn, build)
    await _watch_agent(turn, run)
    answer = await _answer_of_record(turn)
    turn.add("status", {"code": "filing_answer", "detail": None})
    checked = _check_evidence(turn, answer)
    turn.status = "filing"
    filed = await _file(turn, answer, checked)
    await _close_session(turn, "answer_filed")
    receipt = _receipt(turn, answer, checked, resolved, filed)
    withheld = {"items_outside_view": max([e["body"]["withheld"]["items_outside_view"] for e in checked["envelopes"]]
                                          or [build.get("items_outside_view", 0)]),
                "standing_restriction_notice": bool(resolved.get("standing_restriction_notice")),
                "sources_left_out": build.get("sources_left_out") or []}
    turn.status, turn.finished_at, turn.ended_mono, turn.receipt = "answered", ts(now()), time.monotonic(), receipt
    turn.content = {"text": answer["answer"]["text"], "citations": checked["citations"],
                    "evidence": [{"verified": True, "envelope": e["body"]} for e in checked["envelopes"]],
                    "withheld": withheld}
    for item in turn.content["evidence"]:
        turn.add("evidence", item)
    turn.add("text", {"text": turn.content["text"]})
    for citation in checked["citations"]:
        turn.add("citation", citation)
    turn.add("withheld", withheld)
    turn.add("receipt", receipt)
    turn.add("done", {"status": "answered", "receipt_ref": receipt["audit_ref"],
                      "evidence_state": receipt["evidence_state"]})
    log_event("turn_answered", ids={"turn_id": turn.turn_id}, evidence_state=receipt["evidence_state"])


# ------------------------------------------------------------------ 5.4 event stream


def _after(request: Request) -> int:
    for value in (request.headers.get("Last-Event-ID"), request.query_params.get("after")):
        if value and re.fullmatch(r"\d{1,9}", value):
            return int(value)
    return 0


def _frame(kind: str, data: dict) -> bytes:
    return f"id: {data['seq']}\nevent: {kind}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n".encode()


@app.get("/v1/turns/{turn_id}/events")
async def turn_events(turn_id: str, request: Request, caller: Caller = Depends(portal_only)):
    _forget_old_events()
    turn = _owned(turn_id, await keycloak.person(request))
    after = _after(request)

    async def stream():
        yield b"retry: 2000\n\n"
        if not turn.events and turn.status != "running":  # finished, events gone
            yield _frame("done", {"turn_id": turn.turn_id, "seq": after + 1, "at": ts(now()), "status": turn.status,
                                  "receipt_ref": turn.receipt["audit_ref"] if turn.receipt else None,
                                  "evidence_state": turn.receipt["evidence_state"] if turn.receipt else None})
            return
        sent = after
        while True:
            for kind, data in turn.events[sent:]:
                sent = data["seq"]
                yield _frame(kind, data)
                if kind == "done":
                    return
            waiter = turn.changed
            try:
                await asyncio.wait_for(waiter.wait(), 15)
            except asyncio.TimeoutError:
                yield b": keep-alive\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


# ------------------------------------------------------------------ 5.6 read a turn


@app.get("/v1/turns/{turn_id}")
async def read_turn(turn_id: str, request: Request, caller: Caller = Depends(portal_only)):
    _forget_old_events()
    turn = _owned(turn_id, await keycloak.person(request))
    ended = turn.status not in ("running", "filing")
    shown = turn.status == "answered" and turn.content is not None
    route = {**turn.route, "alternatives": []} if ended else turn.route
    return {
        "turn_id": turn.turn_id, "conversation_id": turn.conversation_id, "seq": turn.seq, "status": turn.status,
        "content_state": "pending" if not ended else ("shown" if shown else "none"),
        "context": turn.context, "route": route, "time": turn.time,
        "question": turn.question if shown else None,
        "answer": {"text": turn.content["text"], "citations": turn.content["citations"]} if shown else None,
        "evidence": turn.content["evidence"] if shown else [],
        "withheld": turn.content["withheld"] if shown else None,
        "receipt": turn.receipt, "refusal": turn.refusal,
        "created_at": turn.created_at, "finished_at": turn.finished_at,
    }


# ------------------------------------------------------------------ not built in the demo branch

_ALL_METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]


@app.api_route("/{path:path}", methods=_ALL_METHODS, include_in_schema=False)
async def not_implemented(path: str) -> None:
    raise IfpError(501, "not_implemented", NOT_IMPLEMENTED_MESSAGE)
