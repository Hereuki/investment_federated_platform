"""The shape of what callers send (docs/contracts/api/audit-service.md, sections 4.2, 4.3,
5.1, 5.2 and 5.6). Pure checks: no database, no key.

A request that does not have the stated shape is refused with 422 validation_failed. The
message never repeats what was sent.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ifp_common import audit as audit_rules
from ifp_common import ids as ifp_ids
from ifp_common.envelope import canonical_json
from ifp_common.errors import IfpError

from app import eventtypes

OUTCOMES = ("ok", "refused", "error")
MAX_TEXT = 200
MAX_SUBJECTS_PER_PAYLOAD = 256
MAX_CITATIONS = 1000
MAX_ENVELOPES = 64

# The same alphabet as audit "fields" text: no space, so no sentence (4.2).
_PLAIN = re.compile(r"^[A-Za-z0-9_.:/@+=,#-]{1,200}$")
_CODE = re.compile(r"^[a-z][a-z0-9_]{0,99}$")
_EVENT_TYPE = re.compile(r"^[a-z][a-z_]*(\.[a-z][a-z_]*)+$")
_ACTOR = re.compile(r"^(person|system|service):[A-Za-z0-9_.:@+=,#-]{1,180}$")
_PERSON_OR_SYSTEM = re.compile(r"^(person|system):[A-Za-z0-9_.:@+=,#-]{1,180}$")
_DATA_SUBJECT = re.compile(r"^data_subject:[A-Za-z][A-Za-z0-9_]{0,60}/[A-Za-z0-9_.:@+=,#-]{1,120}$")
_FACT_ID = re.compile(r"^env_[0-9a-f]{32}:[1-9][0-9]{0,5}$")

_PLATFORM_IDS = {"session_id": "ses", "run_id": "run", "turn_id": "trn", "conversation_id": "cnv"}

VALIDATION_MESSAGE = "The request does not have the expected shape."
FIELDS_MESSAGE = "An event holds counts, codes and identifiers only. Text belongs in a payload."
TOO_LARGE_MESSAGE = "A payload is too large, or there are too many payloads."
NEEDS_SUBJECT_MESSAGE = "A payload needs a person or a system as the actor of its event."


def invalid() -> IfpError:
    return IfpError(422, "validation_failed", VALIDATION_MESSAGE)


def is_subject(value: object) -> bool:
    """person:<sub>, system:<id> or data_subject:<Class>/<entity id> (4.3)."""
    return isinstance(value, str) and bool(_PERSON_OR_SYSTEM.fullmatch(value) or _DATA_SUBJECT.fullmatch(value))


def is_person_or_system(value: object) -> bool:
    return isinstance(value, str) and bool(_PERSON_OR_SYSTEM.fullmatch(value))


@dataclass(frozen=True)
class PayloadIn:
    kind: str
    data: bytes  # the bytes that are stored: UTF-8 of "text", or canonical JSON of "json"
    subjects: tuple[str, ...]


@dataclass(frozen=True)
class EventIn:
    event_type: str
    outcome: str
    reason_code: str | None
    pair_of: str | None
    ids: dict
    fields: dict
    payloads: tuple[PayloadIn, ...]
    idempotency_key: str | None


@dataclass(frozen=True)
class AnswerIn:
    question_ref: str
    outcome: str
    reason_code: str | None
    answer: dict
    answer_bytes: bytes
    envelopes: tuple[dict, ...]
    fields: dict = field(default_factory=dict)


def _utf8(text: str) -> bytes:
    try:
        return text.encode("utf-8")
    except UnicodeEncodeError:
        raise invalid() from None


def _canonical(value: object) -> bytes:
    try:
        return canonical_json(value)
    except (TypeError, ValueError, RecursionError):
        raise invalid() from None


def _outcome_and_reason(body: dict, allowed: tuple[str, ...]) -> tuple[str, str | None]:
    outcome = body.get("outcome", "ok")
    if outcome is None:
        outcome = "ok"
    if not isinstance(outcome, str) or outcome not in allowed:
        raise invalid()
    reason = body.get("reason_code")
    if reason is not None and not (isinstance(reason, str) and _CODE.fullmatch(reason)):
        raise invalid()
    if outcome != "ok" and reason is None:
        raise invalid()
    return outcome, reason


def _ids(raw: object) -> dict:
    if raw is None:
        return {}
    if not isinstance(raw, dict) or not set(raw) <= set(eventtypes.ID_KEYS):
        raise invalid()
    out = {}
    for key, value in raw.items():
        if value is None:
            continue
        if not isinstance(value, str) or not _PLAIN.fullmatch(value):
            raise invalid()
        if key == "actor" and not _ACTOR.fullmatch(value):
            raise invalid()
        if key in _PLATFORM_IDS and not ifp_ids.is_id(value, _PLATFORM_IDS[key]):
            raise invalid()
        out[key] = value
    return out


def _payloads(raw: object) -> tuple[PayloadIn, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise invalid()
    out = []
    for item in raw:
        if not isinstance(item, dict) or not set(item) <= {"kind", "text", "json", "subjects"}:
            raise invalid()
        if item.get("kind") not in eventtypes.PAYLOAD_KINDS:
            raise invalid()
        if ("text" in item) == ("json" in item):
            raise invalid()
        subjects = item.get("subjects", [])
        if subjects is None:
            subjects = []
        if not isinstance(subjects, list) or len(subjects) > MAX_SUBJECTS_PER_PAYLOAD \
                or not all(is_subject(subject) for subject in subjects):
            raise invalid()
        if "text" in item:
            if not isinstance(item["text"], str):
                raise invalid()
            data = _utf8(item["text"])
        else:
            data = _canonical(item["json"])
        out.append(PayloadIn(item["kind"], data, tuple(dict.fromkeys(subjects))))
    return tuple(out)


def parse_event(body: object) -> EventIn:
    """Check 2 of POST /v1/events: the stated shape, no unknown field."""
    if not isinstance(body, dict):
        raise invalid()
    if not set(body) <= {"event_type", "outcome", "reason_code", "pair_of", "ids", "fields", "payloads",
                         "idempotency_key"}:
        raise invalid()
    event_type = body.get("event_type")
    if not isinstance(event_type, str) or len(event_type) > 100 or not _EVENT_TYPE.fullmatch(event_type):
        raise invalid()
    outcome, reason = _outcome_and_reason(body, OUTCOMES)
    pair_of = body.get("pair_of")
    if pair_of is not None and not ifp_ids.is_id(pair_of, "evt"):
        raise invalid()
    fields = body.get("fields")
    if fields is None:
        fields = {}
    if not isinstance(fields, dict):
        raise invalid()
    key = body.get("idempotency_key")
    if key is not None and not ifp_ids.is_request_id(key):
        raise invalid()
    return EventIn(event_type, outcome, reason, pair_of, _ids(body.get("ids")), fields,
                   _payloads(body.get("payloads")), key)


def check_pair_shape(event: EventIn) -> None:
    """Still check 2: pair_of belongs to closed events and only to them. session.closed may
    name its session instead."""
    closed = event.event_type in eventtypes.OPENED_OF
    if not closed:
        if event.pair_of is not None:
            raise invalid()
        return
    if event.pair_of is None and not (event.event_type == "session.closed" and event.ids.get("session_id")):
        raise invalid()


def check_fields(fields: dict, max_bytes: int) -> None:
    """Check 9: the content-free rules of 4.2. 422 fields_not_content_free."""
    refused = IfpError(422, "fields_not_content_free", FIELDS_MESSAGE)
    try:
        audit_rules.check_fields(fields)  # values: the one rule set, shared with the audit client
        _check_field_names(fields)
        size = len(canonical_json(fields))
    except (ValueError, TypeError, RecursionError):
        raise refused from None
    if size > max_bytes:
        raise refused


def _check_field_names(value: object) -> None:
    """A name is text of the same alphabet as a value: a sentence cannot hide in a key."""
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str) or not _PLAIN.fullmatch(key):
                raise ValueError("a field name is a code")
            _check_field_names(item)
    elif isinstance(value, list):
        for item in value:
            _check_field_names(item)


def check_payload_limits(payloads: tuple[PayloadIn, ...], actor: str | None, *, max_count: int,
                         max_bytes: int) -> None:
    """Check 10: count and sizes (413), then a person or system as actor (422)."""
    if len(payloads) > max_count or any(len(payload.data) > max_bytes for payload in payloads):
        raise IfpError(413, "payload_too_large", TOO_LARGE_MESSAGE)
    if payloads and not is_person_or_system(actor):
        raise IfpError(422, "payload_needs_subject", NEEDS_SUBJECT_MESSAGE)


def parse_answer(body: object) -> AnswerIn:
    """The shape of POST /v1/answers (5.2)."""
    if not isinstance(body, dict):
        raise invalid()
    if not set(body) <= {"question_ref", "outcome", "reason_code", "answer", "envelopes", "fields"}:
        raise invalid()
    if not {"question_ref", "answer", "envelopes"} <= set(body):
        raise invalid()
    if not ifp_ids.is_id(body["question_ref"], "evt"):
        raise invalid()
    outcome, reason = _outcome_and_reason(body, ("ok", "refused"))
    if outcome == "ok" and reason is not None:
        raise invalid()
    answer = body["answer"]
    if not isinstance(answer, dict) or set(answer) != {"text", "citations"}:
        raise invalid()
    if not isinstance(answer["text"], str):
        raise invalid()
    citations = answer["citations"]
    if not isinstance(citations, list) or len(citations) > MAX_CITATIONS:
        raise invalid()
    for citation in citations:
        if not isinstance(citation, dict) or set(citation) != {"marker", "fact_id"}:
            raise invalid()
        marker = citation["marker"]
        if isinstance(marker, bool) or not isinstance(marker, int) or not 0 <= marker <= 100000:
            raise invalid()
        if not isinstance(citation["fact_id"], str) or not _FACT_ID.fullmatch(citation["fact_id"]):
            raise invalid()
    envelopes = body["envelopes"]
    if not isinstance(envelopes, list) or len(envelopes) > MAX_ENVELOPES:
        raise invalid()
    fields = body.get("fields")
    if fields is None:
        fields = {}
    if not isinstance(fields, dict) or {"envelope_ids", "question_ref"} & set(fields):
        raise invalid()  # the two keys audit-service sets itself
    return AnswerIn(body["question_ref"], outcome, reason, answer, _canonical(answer), tuple(envelopes), fields)


def parse_erasure(body: object) -> str:
    """The shape of POST /v1/erasures (5.6); returns the subject id."""
    if not isinstance(body, dict) or set(body) != {"subject_id"} or not is_subject(body["subject_id"]):
        raise invalid()
    return body["subject_id"]
