"""Contexts and turns, passed through to ask-service (docs/contracts/api/portal.md, 7.3, 7.4, 8).

The portal validates the shape, adds the person's exchanged token and relays the answer. It
keeps nothing a person types and caches no platform response.
"""

import asyncio
import datetime as dt
import json
import re
from typing import Literal

from asgiref.sync import sync_to_async
from django.conf import settings
from django.http import HttpRequest, HttpResponse, JsonResponse, StreamingHttpResponse
from ninja import Router, Schema
from ninja.errors import ValidationError as NinjaValidationError
from pydantic import ConfigDict, ValidationError, field_validator

from ifp_common.errors import IfpError

from portal import platform_client
from portal.accounts import websession as ws

router = Router()

TURN_ID = re.compile(r"^trn_[0-9a-f]{32}$")
AGENTS = ("automatic", "research", "risk", "client", "trading", "ops")
MAX_BODY = 64 * 1024


class TimePair(Schema):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["latest", "fixed"]
    as_of: str | None = None
    known_at: str | None = None


class CrossRegion(Schema):
    model_config = ConfigDict(extra="forbid")
    cell: str
    context_id: str


class NewTurn(Schema):
    model_config = ConfigDict(extra="forbid")
    question: str
    context_id: str
    conversation_id: str | None
    agent: Literal["automatic", "research", "risk", "client", "trading", "ops"]
    time: TimePair
    shown_model_routes: list[Literal["local", "hosted"]]
    build_if_missing: bool
    cross_region: CrossRegion | None

    @field_validator("context_id")
    @classmethod
    def _context(cls, value: str) -> str:
        if not re.fullmatch(r"[a-z]{2}-[a-z0-9_]{1,40}", value):
            raise ValueError("not a context id")
        return value


def _invalid(message: str) -> IfpError:
    return IfpError(422, "validation_failed", message)


def _relay(response) -> HttpResponse:
    """Status and body of ask-service, unchanged (an error included)."""
    out = HttpResponse(response.content, status=response.status_code, content_type="application/json")
    out["Cache-Control"] = "no-store"
    return out


def _call(request: HttpRequest, method: str, path: str, body: dict | None = None):
    row = ws.require_session(request)
    return platform_client.ask(method, path, ws.platform_token(row), json=body)


@router.get("/contexts", include_in_schema=False)
def contexts(request: HttpRequest):
    upstream = _call(request, "GET", "/v1/contexts")
    if upstream.status_code != 200:
        return _relay(upstream)
    body = upstream.json()
    for item in body.get("items", []):
        item["last_used"] = False  # the last-used context is not stored in the demo branch
    response = JsonResponse(body)
    response["Cache-Control"] = "no-store"
    return response


def _title(body: dict) -> str:
    name = (body.get("route") or {}).get("display_name") or "Agent"
    label = (body.get("context") or {}).get("label") or (body.get("context") or {}).get("context_id", "")
    day = dt.datetime.now(dt.timezone.utc)
    return f"{name} - {label} - {day.day} {day.strftime('%b %Y')}"


@router.post("/turns", include_in_schema=False)
def create_turn(request: HttpRequest):
    row = ws.require_session(request)
    ws.check_csrf(request)
    if len(request.body) > MAX_BODY:
        raise IfpError(413, "payload_too_large", "The request is too large.")
    try:
        raw = json.loads(request.body or b"null")
        turn = NewTurn.model_validate(raw)
    except (ValueError, ValidationError, NinjaValidationError) as exc:
        raise _invalid("The request does not have the expected shape.") from exc
    question = turn.question.strip()
    if not 1 <= len(question) <= settings.IFP.portal_question_max_chars:
        raise _invalid(f"The question must have 1 to {settings.IFP.portal_question_max_chars} characters.")
    upstream = platform_client.ask("POST", "/v1/turns", ws.platform_token(row), json=raw)
    if upstream.status_code != 201:
        return _relay(upstream)
    body = upstream.json()
    body["title"] = _title(body)
    body["events_url"] = f"/api/v1/turns/{body.get('turn_id', '')}/events"
    response = JsonResponse(body, status=201)
    response["Cache-Control"] = "no-store"
    return response


def _turn_id(value: str) -> str:
    if not TURN_ID.fullmatch(value):
        raise IfpError(404, "not_found", "There is no such turn.")
    return value


@router.get("/turns/{turn_id}", include_in_schema=False)
def read_turn(request: HttpRequest, turn_id: str):
    upstream = _call(request, "GET", f"/v1/turns/{_turn_id(turn_id)}")
    if upstream.status_code != 200:
        return _relay(upstream)
    response = JsonResponse({"turn": upstream.json(), "pinned": False, "feedback": None})
    response["Cache-Control"] = "no-store"
    return response


def _after(request: HttpRequest) -> int | None:
    for value in (request.headers.get("Last-Event-ID"), request.GET.get("after")):
        if value and value.isdigit() and len(value) < 10:
            return int(value)
    return None


def _interrupted(turn_id: str) -> bytes:
    data = {
        "turn_id": turn_id,
        "seq": None,
        "at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "code": "stream_interrupted",
        "message": "The connection to the platform was interrupted. Reconnecting.",
        "audit_ref": None,
        "fatal": False,
        "can_build": False,
    }
    return b"event: error\ndata: " + json.dumps(data, separators=(",", ":")).encode() + b"\n\n"


def _error(exc: IfpError) -> JsonResponse:
    response = JsonResponse(exc.body(), status=exc.status)
    response["Cache-Control"] = "no-store"
    return response


@router.get("/turns/{turn_id}/events", include_in_schema=False)
async def turn_events(request: HttpRequest, turn_id: str):
    """The event stream, relayed byte for byte (section 8)."""
    try:
        _turn_id(turn_id)
        row = await sync_to_async(ws.require_session)(request)
        bearer = await sync_to_async(ws.platform_token)(row)
    except IfpError as exc:
        response = _error(exc)
        if exc.status == 401:
            ws.clear_session_cookie(response)
        return response
    path = f"/v1/turns/{turn_id}/events"
    client, upstream_request = platform_client.ask_stream_request(path, bearer, _after(request))
    try:
        upstream = await client.send(upstream_request, stream=True)
    except Exception:
        await client.aclose()
        return _error(IfpError(503, "ask_service_unavailable", "The question service cannot be reached. Try again in a moment."))
    if upstream.status_code != 200:
        content = await upstream.aread()
        await upstream.aclose()
        await client.aclose()
        out = HttpResponse(content, status=upstream.status_code, content_type="application/json")
        out["Cache-Control"] = "no-store"
        return out

    silence = settings.IFP.stream_silence_seconds

    async def relay():
        chunks = upstream.aiter_raw()
        try:
            while True:
                try:
                    chunk = await asyncio.wait_for(chunks.__anext__(), timeout=silence)
                except StopAsyncIteration:
                    return
                yield chunk
        except (asyncio.TimeoutError, Exception):
            yield _interrupted(turn_id)
        finally:
            await upstream.aclose()
            await client.aclose()

    response = StreamingHttpResponse(relay(), content_type="text/event-stream; charset=utf-8")
    response["Cache-Control"] = "no-store"
    response["X-Accel-Buffering"] = "no"
    return response
