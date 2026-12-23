"""A stand-in of ask-service-<cell> for the portal's L2 tests (portal/api/compose.test.yaml).

As strict as the real service at the door, because it uses the same library checks:

    X-IFP-Assertion   ifp_common.assertion (require_caller("portal")): signed with the portal's real
                      key (the key volume of keys-init), aud ask-service, this cell, the method and
                      the path of the request, one use
    Authorization     ifp_common.keycloak.KeycloakVerifier against the REAL Keycloak of the project:
                      RS256, iss http://localhost:8082/realms/ifp, aud ifp-platform-<cell>,
                      azp ifp-portal-<cell>
    bodies            unknown fields refused (422 validation_failed), as ask-service's own models

Behind the door it answers from memory: contexts from the person's groups, turns owned by the
token's `sub` (another person gets 404 not_found), an event stream with resume. Paths under
/_test/ are for the test runner only: what was received (the assertion's and the token's claims,
the body), and a few knobs (number and pace of events).

Started with: python -m ifp_common.serve fake_ask:app. Nothing here is part of the platform.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import secrets
from typing import Annotated, Literal

from fastapi import Depends, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from ifp_common import settings as ifp_settings
from ifp_common.app import create_app
from ifp_common.assertion import Caller, require_caller
from ifp_common.errors import IfpError
from ifp_common.keycloak import KeycloakClaims, KeycloakVerifier, require_person
from ifp_common.settings import BaseSettings

CELL = os.environ.get("IFP_CELL", "eu")
LABELS = {"eu-m001": "Mandate M-EU-001 (EU)", "eu-m002": "Mandate M-EU-002 (EU)", "eu-public": "Public (EU)"}
MODEL_ROUTE = {"route": "local", "engine": "stub", "rule": "walled-or-resident", "hosted_configured": False}
ANSWER_MARKER = "AMARK-L2-7731-answer-of-record"
FACT_VALUE = "0.4242"


class Settings(BaseSettings):
    keycloak_internal_url: str = "http://keycloak:8080"
    keycloak_issuer: str = "http://localhost:8082/realms/ifp"


SETTINGS = ifp_settings.load(Settings)


async def local_model() -> bool:
    return True


app = create_app(SETTINGS, ready_checks={"local_model": local_model}, informational=frozenset({"local_model"}))
app.state.keycloak = KeycloakVerifier(SETTINGS.keycloak_issuer, SETTINGS.keycloak_internal_url,
                                      f"ifp-platform-{CELL}", [f"ifp-portal-{CELL}"])
PORTAL = require_caller("portal")
PERSON = require_person()

STATE: dict = {}


def reset() -> None:
    STATE.clear()
    STATE.update({"requests": [], "turns": {}, "conversations": {}, "event_count": 9, "pace_ms": 0,
                  "streams_open": 0, "streams_closed": 0})


reset()


def _claims(token: str) -> dict:
    try:
        payload = token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except Exception:
        return {}


async def record(request: Request, person: KeycloakClaims | None) -> None:
    body = await request.body()
    assertion = _claims(request.headers.get("x-ifp-assertion", ""))
    STATE["requests"].append({
        "method": request.method, "path": request.url.path, "query": dict(request.query_params),
        "body": body.decode("utf-8", "replace"),
        "assertion": {k: assertion.get(k) for k in ("iss", "aud", "cell", "mth", "pth")},
        "person": ({"sub": person.sub, "azp": person.azp, "aud": person.raw.get("aud"),
                    "username": person.preferred_username} if person else None),
        "request_id": request.headers.get("x-ifp-request-id"),
        "last_event_id": request.headers.get("last-event-id"),
        "other_headers": sorted(h for h in request.headers if h.startswith("x-ifp-")
                                and h not in ("x-ifp-assertion", "x-ifp-request-id")),
        "cookie": "cookie" in request.headers,
    })


def refuse(status: int, code: str) -> IfpError:
    return IfpError(status, code, "Refused by the stand-in.", "evt_" + secrets.token_hex(16) if status == 404 else None)


# ------------------------------------------------------------------ bodies, as strict as the real ones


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
    shown_model_routes: list[Literal["local", "hosted"]]
    build_if_missing: bool
    cross_region: CrossRegion | None


# ------------------------------------------------------------------ the routes of ask-service


def contexts_of(person: KeycloakClaims) -> list[str]:
    out = []
    if "/mandates/M-EU-001" in person.groups:
        out.append("eu-m001")
    if "/mandates/M-EU-002" in person.groups:
        out.append("eu-m002")
    if "/roles/research-analyst" in person.groups:
        out.append("eu-public")
    return out


def context_item(context_id: str) -> dict:
    return {"context_id": context_id, "label": LABELS.get(context_id, context_id), "region": "EU",
            "barrier": "mandate", "walls": [],
            "agents": [{"agent": "risk", "display_name": "Risk agent", "description": "Factor exposures.",
                        "default": True, "view": {"state": "live", "built_at": "2026-12-21T08:40:58Z",
                                                  "max_age_hours": 168}, "model_route": MODEL_ROUTE}],
            "automatic_model_routes": ["local"], "cross_region": []}


@app.get("/v1/contexts")
async def contexts(request: Request, caller: Caller = Depends(PORTAL), person: KeycloakClaims = Depends(PERSON)):
    await record(request, person)
    return {"items": [context_item(c) for c in contexts_of(person)], "next_cursor": None}


@app.get("/v1/contexts/{context_id}/suggestions")
async def suggestions(context_id: str, request: Request, caller: Caller = Depends(PORTAL),
                      person: KeycloakClaims = Depends(PERSON)):
    await record(request, person)
    if context_id not in contexts_of(person):
        raise refuse(403, "not_entitled")
    return {"items": [{"id": "risk-q1", "agent": "risk", "question": "What are the largest factor exposures?"}],
            "next_cursor": None}


@app.post("/v1/turns", status_code=201)
async def create_turn(request: Request, caller: Caller = Depends(PORTAL), person: KeycloakClaims = Depends(PERSON)):
    await record(request, person)
    try:
        body = TurnBody.model_validate_json(await request.body())
    except Exception:
        raise refuse(422, "validation_failed") from None
    if body.conversation_id is not None:
        conversation = STATE["conversations"].get(body.conversation_id)
        if conversation is None or conversation["owner"] != person.sub:
            raise refuse(404, "not_found")
    conversation_id = body.conversation_id or "cnv_" + secrets.token_hex(16)
    conversation = STATE["conversations"].setdefault(conversation_id, {"owner": person.sub, "turns": []})
    turn_id = "trn_" + secrets.token_hex(16)
    conversation["turns"].append(turn_id)
    turn = {"turn_id": turn_id, "conversation_id": conversation_id, "seq": len(conversation["turns"]),
            "status": "running", "context": {"context_id": body.context_id,
                                             "label": LABELS.get(body.context_id, body.context_id), "region": "EU"},
            "route": {"agent": "risk", "display_name": "Risk agent", "routed": "automatic",
                      "reason_code": "role_default", "alternatives": [], "model_route": MODEL_ROUTE},
            "time": body.time.model_dump()}
    STATE["turns"][turn_id] = {**turn, "owner": person.sub, "question": body.question,
                               "receipt_ref": "evt_" + secrets.token_hex(16)}
    return turn


def owned(turn_id: str, person: KeycloakClaims) -> dict:
    turn = STATE["turns"].get(turn_id)
    if turn is None or turn["owner"] != person.sub:
        raise refuse(404, "not_found")
    return turn


def events_of(turn: dict) -> list[bytes]:
    count = STATE["event_count"]
    kinds = [("status", {"code": "checking_access", "detail": None}), ("route", turn["route"])]
    kinds += [("status", {"code": "calling_operation", "detail": {"operation": "op", "summary": f"step {n}"}})
              for n in range(max(0, count - 9))]
    kinds += [("status", {"code": "filing_answer", "detail": None}),
              ("evidence", {"verified": True, "envelope": {"facts": [{"values": {"exposure": FACT_VALUE}}]}}),
              ("text", {"text": f"Value at {FACT_VALUE} [1]. {ANSWER_MARKER}"}),
              ("citation", {"marker": 1, "fact_id": "env_" + "1" * 32 + ":1", "verified": True}),
              ("withheld", {"items_outside_view": 117, "standing_restriction_notice": False, "sources_left_out": []}),
              ("receipt", {"audit_ref": turn["receipt_ref"], "evidence_state": "verified", "dropped_items": 0}),
              ("done", {"status": "answered", "receipt_ref": turn["receipt_ref"], "evidence_state": "verified"})]
    out = []
    for seq, (kind, data) in enumerate(kinds, start=1):
        payload = {"turn_id": turn["turn_id"], "seq": seq, "at": "2026-12-21T09:15:31Z", **data}
        out.append(f"id: {seq}\nevent: {kind}\ndata: {json.dumps(payload, separators=(',', ':'))}\n\n".encode())
    return out


@app.get("/v1/turns/{turn_id}/events")
async def turn_events(turn_id: str, request: Request, caller: Caller = Depends(PORTAL),
                      person: KeycloakClaims = Depends(PERSON)):
    await record(request, person)
    turn = owned(turn_id, person)
    raw = request.headers.get("last-event-id") or request.query_params.get("after") or "0"
    after = int(raw)
    events = events_of(turn)
    pace = STATE["pace_ms"] / 1000

    async def stream():
        STATE["streams_open"] += 1
        try:
            yield b"retry: 2000\n\n"
            for seq, event in enumerate(events, start=1):
                if seq <= after:
                    continue
                if seq == 3:
                    yield b": keep-alive\n\n"
                yield event
                await asyncio.sleep(pace)
        finally:
            STATE["streams_closed"] += 1

    return StreamingResponse(stream(), media_type="text/event-stream; charset=utf-8",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@app.post("/v1/turns/{turn_id}/cancel")
async def cancel(turn_id: str, request: Request, caller: Caller = Depends(PORTAL),
                 person: KeycloakClaims = Depends(PERSON)):
    await record(request, person)
    turn = owned(turn_id, person)
    if turn.get("final"):
        raise refuse(409, "turn_finished")
    turn["final"] = "cancelled"
    return {"turn_id": turn_id, "status": "cancelled"}


@app.get("/v1/turns/{turn_id}")
async def read_turn(turn_id: str, request: Request, caller: Caller = Depends(PORTAL),
                    person: KeycloakClaims = Depends(PERSON)):
    await record(request, person)
    turn = owned(turn_id, person)
    return {**{k: turn[k] for k in ("turn_id", "conversation_id", "seq", "context", "route", "time")},
            "status": turn.get("final", "answered"), "content_state": "shown", "question": turn["question"],
            "answer": {"text": f"Value at {FACT_VALUE} [1]. {ANSWER_MARKER}", "citations": []}, "evidence": [],
            "withheld": None, "receipt": {"audit_ref": turn["receipt_ref"]}, "refusal": None,
            "created_at": "2026-12-21T09:14:40Z", "finished_at": "2026-12-21T09:15:31Z"}


FEEDBACK_PAIRS = {(1, "helpful"), (-1, "wrong"), (-1, "stale"), (-1, "missing_source"), (-1, "should_not_see")}


@app.post("/v1/turns/{turn_id}/feedback")
async def feedback(turn_id: str, request: Request, caller: Caller = Depends(PORTAL),
                   person: KeycloakClaims = Depends(PERSON)):
    """api/ask-service.md 5.7: the owner, exactly rating and category in one of the five pairs,
    an answered turn (branch 32)."""
    await record(request, person)
    turn = owned(turn_id, person)
    try:
        body = json.loads(await request.body())
    except ValueError:
        raise refuse(422, "validation_failed") from None
    if not isinstance(body, dict) or set(body) != {"rating", "category"} or isinstance(body.get("rating"), bool) \
            or (body.get("rating"), body.get("category")) not in FEEDBACK_PAIRS:
        raise refuse(422, "validation_failed")
    if turn.get("final", "answered") != "answered":
        raise refuse(409, "turn_not_answered")
    return {"turn_id": turn_id, "rating": body["rating"], "category": body["category"],
            "created_at": "2026-12-21T09:20:05Z"}


# ------------------------------------------------------------------ for the test runner only


@app.api_route("/v1/steward/{rest:path}", methods=["GET", "POST", "DELETE"])
@app.api_route("/v1/oversight/{rest:path}", methods=["GET", "POST", "DELETE"])
async def steward_and_oversight(rest: str, request: Request, caller: Caller = Depends(PORTAL),
                                person: KeycloakClaims = Depends(PERSON)):
    """5.9 of ask-service, as the portal sees it (PRT-23): answered with what arrived, so the runner
    can compare. A decision is refused as oversight-service would refuse one person deciding alone."""
    await record(request, person)
    if rest.endswith("/decision"):
        raise IfpError(403, "same_person", "A second person must decide; you cannot decide your own request.")
    status = 201 if request.method in ("POST", "DELETE") else 200
    return JSONResponse(status_code=status, content={"echo": request.scope["raw_path"].decode("ascii"),
                                                     "query": request.scope["query_string"].decode("ascii")})


@app.get("/_test/requests")
async def test_requests():
    return {"requests": STATE["requests"], "streams_open": STATE["streams_open"],
            "streams_closed": STATE["streams_closed"]}


@app.post("/_test/reset")
async def test_reset():
    reset()
    return {"reset": True}


@app.post("/_test/config")
async def test_config(request: Request):
    values = await request.json()
    for key in ("event_count", "pace_ms"):
        if key in values:
            STATE[key] = int(values[key])
    return JSONResponse({k: STATE[k] for k in ("event_count", "pace_ms")})
