"""The person's conversation index (docs/contracts/api/portal.md, 7.5). Served from the portal's
own tables: pointers and generated titles, no content, no call to the platform.

    GET   /api/v1/conversations                     context_id, archived, limit, cursor
    GET   /api/v1/conversations/{conversation_id}   the conversation and its turn pointers
    PATCH /api/v1/conversations/{conversation_id}   CSRF. {"archived": true}

Another person's conversation answers 404 not_found, like one that does not exist.
"""

from __future__ import annotations

import base64
import datetime
import json

from django.db.models import Count, Q
from django.http import HttpRequest
from ninja import Router

from ifp_common import clock

from conversations.index import time_of
from conversations.models import Conversation, TurnPointer
from core.errors import error_response
from core.schemas import ConversationDetail, ConversationList, ConversationObject, ConversationPatch, ErrorBody
from library.models import Pin

router = Router(tags=["conversations"])
DEFAULT_LIMIT, MAX_LIMIT = 50, 200


def _object(conversation: Conversation) -> dict:
    return {
        "conversation_id": conversation.conversation_id,
        "title": conversation.title,
        "context_id": conversation.context_id,
        "agent": conversation.agent,
        "time": time_of(conversation),
        "created_at": clock.ts(conversation.created_at),
        "last_turn_at": clock.ts(conversation.last_turn_at),
        "archived": conversation.archived,
    }


def _cursor(conversation: Conversation) -> str:
    raw = json.dumps([conversation.last_turn_at.isoformat(), conversation.conversation_id]).encode("utf-8")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _from_cursor(value: str) -> tuple[datetime.datetime, str] | None:
    try:
        moment, conversation_id = json.loads(base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)))
        return datetime.datetime.fromisoformat(moment), str(conversation_id)
    except (ValueError, TypeError):
        return None


@router.get("/v1/conversations", response={200: ConversationList, 401: ErrorBody, 422: ErrorBody},
            summary="The person's conversations", description="Newest last_turn_at first. From the portal's index.")
def list_conversations(request: HttpRequest, context_id: str | None = None, archived: str = "false",
                       limit: str | None = None, cursor: str | None = None):
    if archived not in ("true", "false"):
        return error_response("validation_failed")
    try:
        size = DEFAULT_LIMIT if limit is None else int(limit)
    except ValueError:
        return error_response("validation_failed")
    if not 1 <= size <= MAX_LIMIT:
        return error_response("validation_failed")
    rows = Conversation.objects.filter(owner_sub=request.web_session.user_sub, archived=archived == "true")
    if context_id is not None:
        rows = rows.filter(context_id=context_id)
    if cursor is not None:
        after = _from_cursor(cursor)
        if after is None:
            return error_response("validation_failed")
        rows = rows.filter(Q(last_turn_at__lt=after[0]) | Q(last_turn_at=after[0], conversation_id__lt=after[1]))
    rows = list(rows.annotate(turn_count=Count("turns")).order_by("-last_turn_at", "-conversation_id")[: size + 1])
    page, more = rows[:size], len(rows) > size
    items = [{**_object(row), "turn_count": row.turn_count} for row in page]
    return {"items": items, "next_cursor": _cursor(page[-1]) if more else None}


def _owned(request, conversation_id: str) -> Conversation | None:
    return Conversation.objects.filter(pk=conversation_id, owner_sub=request.web_session.user_sub).first()


@router.get("/v1/conversations/{conversation_id}", response={200: ConversationDetail, 401: ErrorBody, 404: ErrorBody},
            summary="One conversation and its turn pointers",
            description="A pointer's status is the last one the portal saw; read the turn for the platform's.")
def get_conversation(request: HttpRequest, conversation_id: str):
    conversation = _owned(request, conversation_id)
    if conversation is None:
        return error_response("not_found")
    pointers = list(TurnPointer.objects.filter(conversation=conversation).order_by("seq", "created_at"))
    pinned = set(Pin.objects.filter(owner_sub=conversation.owner_sub,
                                    turn_id__in=[p.turn_id for p in pointers]).values_list("turn_id", flat=True))
    turns = [{"turn_id": p.turn_id, "seq": p.seq, "status": p.status, "receipt_ref": p.receipt_ref,
              "created_at": clock.ts(p.created_at), "pinned": p.turn_id in pinned} for p in pointers]
    return {**_object(conversation), "turns": turns}


@router.patch("/v1/conversations/{conversation_id}",
              response={200: ConversationObject, 401: ErrorBody, 403: ErrorBody, 404: ErrorBody, 422: ErrorBody},
              summary="Archive a conversation", description="Nothing can be deleted: the content lives in the audit store.")
def patch_conversation(request: HttpRequest, conversation_id: str, body: ConversationPatch):
    conversation = _owned(request, conversation_id)
    if conversation is None:
        return error_response("not_found")
    conversation.archived = body.archived
    conversation.save(update_fields=["archived"])
    return _object(conversation)
