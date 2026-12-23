"""Asking: create a turn, its event stream, cancel, read a turn (docs/contracts/api/portal.md, 7.4, 8).

    POST /api/v1/turns                       CSRF. Shape checked, body passed through unchanged;
                                             201 plus `title` and `events_url`; pointer written
    GET  /api/v1/turns/{turn_id}/events      the event stream (ask/stream.py)
    POST /api/v1/turns/{turn_id}/cancel      CSRF. Passed through; the pointer's status updated
    GET  /api/v1/turns/{turn_id}             passed through on every call; wrapped in `turn`
                                             with `pinned` and `feedback` from the portal's tables

Everything a person may or may not do is decided by the platform: the portal passes the
context, the agent and the time pair on as given and adds no check of its own.
"""

from __future__ import annotations

import json
import re

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from ninja import Router

from ifp_common import clock
from ifp_common.logging import log_event

from ask import relay, stream
from conversations import index
from core.errors import error_response
from core.schemas import TURN_ID, ErrorBody, TurnCancelled, TurnCreated, TurnRead, TurnRequest
from feedback.models import Feedback
from library.models import Pin

router = Router(tags=["asking"])
ERRORS = {401: ErrorBody, 403: ErrorBody, 404: ErrorBody, 409: ErrorBody, 422: ErrorBody, 429: ErrorBody,
          503: ErrorBody}
STREAM_DOC = {
    "responses": {
        "200": {
            "description": "Server-sent events, relayed byte for byte from ask-service: `retry: 2000`, then events "
                           "of three lines (`id: <seq>`, `event: <kind>`, `data: <one JSON object>`) and an empty "
                           "line; `: keep-alive` every 15 seconds; `done` last. Kinds: status, route, evidence, "
                           "text, citation, withheld, receipt, error, done (docs/contracts/api/portal.md, 8). Resume "
                           "with the header Last-Event-ID or the query parameter `after`.",
            "content": {"text/event-stream": {"schema": {"type": "string"}}},
        }
    },
    "parameters": [{"in": "header", "name": "Last-Event-ID", "required": False, "schema": {"type": "string"},
                    "description": "Resume after this event number; wins over `after`."}],
}


def _json(body: dict, status: int) -> HttpResponse:
    return HttpResponse(json.dumps(body, ensure_ascii=False), status=status, content_type="application/json")


@router.post("/v1/turns", response={201: TurnCreated, **ERRORS}, summary="Ask a question",
             description="Creates a turn and returns at once. The body is passed to ask-service unchanged after the "
                         "portal checked its shape. The portal adds `title` (the conversation's generated title) and "
                         "`events_url`.")
def create_turn(request: HttpRequest, body: TurnRequest):
    question = body.question.strip()
    if not 1 <= len(question) <= settings.IFP.portal_question_max_chars:
        return error_response("validation_failed")
    remote_cell = body.cross_region.cell if body.cross_region is not None else None
    upstream = relay.call(request, "POST", "/v1/turns", body=request.body, remote_cell=remote_cell)
    created = relay.json_body(upstream) if upstream.status_code == 201 else None
    if created is None:
        return relay.passed_on(upstream)
    user_sub = request.web_session.user_sub
    title = None
    try:
        title = index.record_new_turn(user_sub, created, body.time.model_dump())
    except Exception as exc:  # the turn exists on the platform: still 201 (portal.md, 7.4)
        log_event("pointer_write_failed", "error", ids={"turn_id": str(created.get("turn_id"))[:40]},
                  exception=type(exc).__name__)
    if title is None:
        route = created.get("route") if isinstance(created.get("route"), dict) else {}
        context = created.get("context") if isinstance(created.get("context"), dict) else {}
        title = index.title_of(str(route.get("display_name") or ""), str(context.get("label") or ""), clock.now())
    created["title"] = title
    created["events_url"] = f"/api/v1/turns/{created.get('turn_id')}/events"
    return _json(created, 201)


@router.get("/v1/turns/{turn_id}/events", response={401: ErrorBody, 403: ErrorBody, 404: ErrorBody, 422: ErrorBody,
                                                    503: ErrorBody},
            summary="The event stream of a turn", openapi_extra=STREAM_DOC)
async def turn_events(request: HttpRequest, turn_id: str):
    return await stream.turn_events(request, turn_id)


@router.post("/v1/turns/{turn_id}/cancel", response={200: TurnCancelled, **ERRORS}, summary="Cancel a turn",
             description="Passed through to ask-service. A turn that has already finished answers 409 turn_finished.")
def cancel_turn(request: HttpRequest, turn_id: str):
    if not re.fullmatch(TURN_ID, turn_id):
        return error_response("not_found")
    if request.body:
        return error_response("validation_failed")
    upstream = relay.call(request, "POST", f"/v1/turns/{turn_id}/cancel")
    body = relay.json_body(upstream) if upstream.status_code == 200 else None
    if body is not None and isinstance(body.get("status"), str):
        index.record_status(request.web_session.user_sub, turn_id, body["status"], keep_receipt=True)
    return relay.passed_on(upstream)


@router.get("/v1/turns/{turn_id}", response={200: TurnRead, **ERRORS}, summary="Read one turn with its content",
            description="Passed through to ask-service on every call: the platform checks the owner, the context "
                        "and today's restrictions again. Wrapped in `turn`, with `pinned` and `feedback` added.")
def read_turn(request: HttpRequest, turn_id: str):
    if not re.fullmatch(TURN_ID, turn_id):
        return error_response("not_found")
    upstream = relay.call(request, "GET", f"/v1/turns/{turn_id}")
    turn = relay.json_body(upstream) if upstream.status_code == 200 else None
    if turn is None:
        return relay.passed_on(upstream)
    user_sub = request.web_session.user_sub
    try:
        index.record_read(user_sub, turn)
    except Exception as exc:
        log_event("pointer_write_failed", "error", ids={"turn_id": turn_id}, exception=type(exc).__name__)
    pinned = Pin.objects.filter(owner_sub=user_sub, turn_id=turn_id).exists()
    latest = Feedback.objects.filter(owner_sub=user_sub, turn_id=turn_id).order_by("-created_at", "-id").first()
    feedback = None
    if latest is not None:
        feedback = {"rating": latest.rating, "category": latest.category, "created_at": clock.ts(latest.created_at)}
    return _json({"turn": turn, "pinned": pinned, "feedback": feedback}, 200)
