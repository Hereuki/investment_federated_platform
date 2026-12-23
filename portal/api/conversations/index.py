"""Writing the person's index: conversations and turn pointers (docs/contracts/api/portal.md, 7.4, 7.5).

Only ids, states, the time pair and a generated title are written. The title is
"<route.display_name> - <context.label> - <D Mon YYYY, UTC>": the agent's display name and the
context's label as the platform returned them, and the date the conversation began. It holds
nothing a person typed and nothing of an answer.
"""

from __future__ import annotations

import datetime

from django.db import transaction

from ifp_common import clock

from contexts.models import LastContext
from conversations.models import Conversation, TurnPointer

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def title_of(display_name: str, label: str, moment: datetime.datetime) -> str:
    day = moment.astimezone(datetime.timezone.utc)
    return f"{display_name} - {label} - {day.day} {MONTHS[day.month - 1]} {day.year}"[:200]


def _parse_ts(value) -> datetime.datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        return None


def _parse_date(value) -> datetime.date | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.date.fromisoformat(value)
    except ValueError:
        return None


def time_fields(time: dict | None) -> dict:
    time = time if isinstance(time, dict) else {}
    if time.get("mode") == "fixed":
        return {"time_mode": "fixed", "as_of": _parse_date(time.get("as_of")), "known_at": _parse_ts(time.get("known_at"))}
    return {"time_mode": "latest", "as_of": None, "known_at": None}


def time_of(conversation: Conversation) -> dict:
    if conversation.time_mode == "fixed":
        return {"mode": "fixed", "as_of": conversation.as_of.isoformat() if conversation.as_of else None,
                "known_at": clock.ts(conversation.known_at) if conversation.known_at else None}
    return {"mode": "latest"}


def _text(value, limit: int) -> str:
    return value[:limit] if isinstance(value, str) else ""


def _conversation_for(user_sub: str, turn: dict, request_time: dict | None, now: datetime.datetime) -> Conversation | None:
    """The person's conversation of this turn; made if the index does not have it yet."""
    conversation_id = turn.get("conversation_id")
    if not isinstance(conversation_id, str) or not conversation_id:
        return None
    found = Conversation.objects.select_for_update().filter(pk=conversation_id).first()
    if found is not None:
        return found if found.owner_sub == user_sub else None
    route = turn.get("route") if isinstance(turn.get("route"), dict) else {}
    context = turn.get("context") if isinstance(turn.get("context"), dict) else {}
    begun = _parse_ts(turn.get("created_at")) if turn.get("seq") == 1 else None
    begun = begun or now
    conversation = Conversation(
        conversation_id=conversation_id[:40],
        owner_sub=user_sub,
        context_id=_text(context.get("context_id"), 64),
        agent=_text(route.get("agent"), 32),
        title=title_of(_text(route.get("display_name"), 80), _text(context.get("label"), 100), begun),
        created_at=begun,
        last_turn_at=begun,
        archived=False,
        **time_fields(turn.get("time") if isinstance(turn.get("time"), dict) else request_time),
    )
    conversation.save(force_insert=True)
    return conversation


def record_new_turn(user_sub: str, created: dict, request_time: dict | None) -> str | None:
    """After a 201 of POST /v1/turns, in one transaction: the conversation if new, the turn
    pointer, last_turn_at and the last context. Returns the conversation's title."""
    now = clock.now()
    with transaction.atomic():
        conversation = _conversation_for(user_sub, created, request_time, now)
        if conversation is None:
            return None
        TurnPointer.objects.update_or_create(
            turn_id=_text(created.get("turn_id"), 40),
            defaults={"conversation": conversation, "seq": int(created.get("seq") or 0),
                      "status": _text(created.get("status"), 16) or "received", "receipt_ref": None,
                      "created_at": now},
        )
        conversation.last_turn_at = now
        conversation.save(update_fields=["last_turn_at"])
        context = created.get("context") if isinstance(created.get("context"), dict) else {}
        context_id = _text(context.get("context_id"), 64) or conversation.context_id
        LastContext.objects.update_or_create(user_sub=user_sub, defaults={"context_id": context_id, "updated_at": now})
        return conversation.title


def record_read(user_sub: str, turn: dict) -> None:
    """After a 200 of GET /v1/turns/{id}: the pointer's status and receipt, the pointer and the
    conversation made if missing (the platform has just said the turn is this person's)."""
    turn_id = turn.get("turn_id")
    if not isinstance(turn_id, str):
        return
    receipt = turn.get("receipt") if isinstance(turn.get("receipt"), dict) else {}
    receipt_ref = receipt.get("audit_ref") if isinstance(receipt.get("audit_ref"), str) else None
    status = _text(turn.get("status"), 16)
    now = clock.now()
    with transaction.atomic():
        pointer = TurnPointer.objects.select_for_update().filter(
            turn_id=turn_id, conversation__owner_sub=user_sub).first()
        if pointer is not None:
            pointer.status, pointer.receipt_ref = status or pointer.status, receipt_ref
            pointer.save(update_fields=["status", "receipt_ref"])
            return
        if TurnPointer.objects.filter(turn_id=turn_id).exists():
            return
        conversation = _conversation_for(user_sub, turn, None, now)
        if conversation is None:
            return
        created = _parse_ts(turn.get("created_at")) or now
        TurnPointer.objects.create(turn_id=turn_id[:40], conversation=conversation, seq=int(turn.get("seq") or 0),
                                   status=status or "received", receipt_ref=receipt_ref, created_at=created)
        if created > conversation.last_turn_at:
            conversation.last_turn_at = created
            conversation.save(update_fields=["last_turn_at"])


def record_status(user_sub: str, turn_id: str, status: str, receipt_ref: str | None = None,
                  keep_receipt: bool = False) -> int:
    """The last status the portal saw (the stream's done, a cancel)."""
    values = {"status": status[:16]}
    if not keep_receipt:
        values["receipt_ref"] = receipt_ref[:40] if isinstance(receipt_ref, str) else None
    return TurnPointer.objects.filter(turn_id=turn_id, conversation__owner_sub=user_sub).update(**values)
