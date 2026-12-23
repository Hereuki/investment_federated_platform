"""Pinned answers (docs/contracts/api/portal.md, 7.6): pointers to the person's own turns.

    GET    /api/v1/library/pins             limit, cursor. Newest first: turn, conversation,
                                            the conversation's generated title, context, agent
    PUT    /api/v1/library/pins/{turn_id}   CSRF, no body. Repeating it changes nothing
    DELETE /api/v1/library/pins/{turn_id}   CSRF, no body

Served from the portal's own tables: a pin is an id and a time, the rest comes from the
conversation index (pointers and generated titles). No content, so no call to the platform;
opening a pinned answer is GET /api/v1/turns/{turn_id}, with the platform's fresh check. A turn
for which the portal has no pointer of this person answers 404 not_found. Pins are private:
there are no shared links and no saved questions (fix B4).
"""

from __future__ import annotations

import base64
import datetime
import json
import re

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import HttpRequest
from ninja import Router

from ifp_common import clock

from conversations.models import TurnPointer
from core.errors import error_response
from core.schemas import TURN_ID, ErrorBody, PinList, PinState
from library.models import Pin

router = Router(tags=["library"])
ERRORS = {401: ErrorBody, 403: ErrorBody, 404: ErrorBody, 422: ErrorBody}
DEFAULT_LIMIT, MAX_LIMIT = 50, 200


def _cursor(pin: Pin) -> str:
    raw = json.dumps([pin.created_at.isoformat(), pin.id]).encode("utf-8")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _from_cursor(value: str) -> tuple[datetime.datetime, int] | None:
    try:
        moment, pin_id = json.loads(base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)))
        return datetime.datetime.fromisoformat(moment), int(pin_id)
    except (ValueError, TypeError):
        return None


def _pointer(user_sub: str, turn_id: str) -> TurnPointer | None:
    if not re.fullmatch(TURN_ID, turn_id):
        return None
    return TurnPointer.objects.select_related("conversation").filter(
        turn_id=turn_id, conversation__owner_sub=user_sub).first()


@router.get("/v1/library/pins", response={200: PinList, **ERRORS}, summary="The person's pinned answers",
            description="Newest first. From the portal's own index: ids, the conversation's generated title, the "
                        "context and the agent. No content.")
def list_pins(request: HttpRequest, limit: str | None = None, cursor: str | None = None):
    try:
        size = DEFAULT_LIMIT if limit is None else int(limit)
    except ValueError:
        return error_response("validation_failed")
    if not 1 <= size <= MAX_LIMIT:
        return error_response("validation_failed")
    user_sub = request.web_session.user_sub
    rows = Pin.objects.filter(owner_sub=user_sub)
    if cursor is not None:
        after = _from_cursor(cursor)
        if after is None:
            return error_response("validation_failed")
        rows = rows.filter(Q(created_at__lt=after[0]) | Q(created_at=after[0], id__lt=after[1]))
    pins = list(rows.order_by("-created_at", "-id")[: size + 1])
    page, more = pins[:size], len(pins) > size
    pointers = {p.turn_id: p for p in TurnPointer.objects.select_related("conversation").filter(
        turn_id__in=[pin.turn_id for pin in page], conversation__owner_sub=user_sub)}
    items = []
    for pin in page:
        pointer = pointers.get(pin.turn_id)
        if pointer is None:  # no pointer of this person any more: nothing to open
            continue
        conversation = pointer.conversation
        items.append({"turn_id": pin.turn_id, "conversation_id": conversation.conversation_id,
                      "title": conversation.title, "context_id": conversation.context_id,
                      "agent": conversation.agent, "pinned_at": clock.ts(pin.created_at)})
    return {"items": items, "next_cursor": _cursor(page[-1]) if more else None}


@router.put("/v1/library/pins/{turn_id}", response={200: PinState, **ERRORS}, summary="Pin an answer",
            description="No body. Repeating it changes nothing. 404 if the portal has no pointer of this person for "
                        "the turn.")
def pin(request: HttpRequest, turn_id: str):
    user_sub = request.web_session.user_sub
    if _pointer(user_sub, turn_id) is None:
        return error_response("not_found")
    if request.body:
        return error_response("validation_failed")
    found = Pin.objects.filter(owner_sub=user_sub, turn_id=turn_id).first()
    if found is None:
        try:
            with transaction.atomic():
                found = Pin.objects.create(owner_sub=user_sub, turn_id=turn_id, created_at=clock.now())
        except IntegrityError:  # pinned at the same moment by another request
            found = Pin.objects.get(owner_sub=user_sub, turn_id=turn_id)
    return {"turn_id": turn_id, "pinned": True, "pinned_at": clock.ts(found.created_at)}


@router.delete("/v1/library/pins/{turn_id}", response={200: PinState, **ERRORS}, summary="Unpin an answer",
               description="No body. 404 if the portal has no pointer of this person for the turn.")
def unpin(request: HttpRequest, turn_id: str):
    user_sub = request.web_session.user_sub
    if _pointer(user_sub, turn_id) is None:
        return error_response("not_found")
    if request.body:
        return error_response("validation_failed")
    Pin.objects.filter(owner_sub=user_sub, turn_id=turn_id).delete()
    return {"turn_id": turn_id, "pinned": False, "pinned_at": None}
