"""The audit client (tokens.md, section 8.10; api/audit-service.md, section 5.1).

The only client of POST /v1/events of audit-service. It builds the event, signs the call with
a fresh service assertion, posts it and returns the receipt.

    audit = AuditClient("http://audit-service-eu:8000")
    opened = await audit.opened("query.opened", session_token=token, ids={"operation": "risk/x"})
    ...the work...
    await audit.closed(opened, "query.closed", fields={"fact_count": 1})

The rule is "write or refuse". Every method either returns the id of an event that
audit-service has stored, or raises IfpError(503, "audit_unavailable"). There is no other
outcome and no return value that means "not written". A caller that gets the exception must
refuse its own request; if it does nothing, the exception refuses it (the error handlers
turn it into 503 audit_unavailable).

What the client checks before it sends (a mistake here is a defect of the calling service,
so it is a ValueError, found by that service's tests):
- the ids are of the nine kinds audit-service knows;
- "fields" holds no floating-point number and no free text (api/audit-service.md, 4.2), so a
  question or a fact cannot slip into the trail by habit;
- a payload has a known kind and exactly one of "text" and "json".
"""

from __future__ import annotations

import asyncio
import re
import secrets
from dataclasses import dataclass

from ifp_common import ids as ids_module
from ifp_common.envelope import canonical_json
from ifp_common.errors import IfpError
from ifp_common.http import ServiceClient
from ifp_common.logging import log_event
from ifp_common.session import SessionClaims

AUDIENCE = "audit-service"
EVENTS_PATH = "/v1/events"
DEFAULT_TIMEOUT_SECONDS = 5.0
RETRY_PAUSE_SECONDS = 0.2
UNAVAILABLE_MESSAGE = "The audit trail cannot be written, so nothing may be done."

OUTCOMES = ("ok", "refused", "error")
ID_KEYS = frozenset({"actor", "session_id", "run_id", "turn_id", "conversation_id", "wall_scope",
                     "build_id", "operation", "decision_id"})
PAYLOAD_KINDS = ("question", "answer", "prompt", "response", "envelope", "parameters", "history")
MAX_FIELD_TEXT = 200
MAX_FIELD_DEPTH = 3

_EVENT_TYPE = re.compile(r"^[a-z][a-z_]*(\.[a-z][a-z_]*)+$")
_CODE = re.compile(r"^[a-z][a-z0-9_]*$")
_FIELD_TEXT = re.compile(r"^[A-Za-z0-9_.:/@+=,#-]*$")
_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


@dataclass(frozen=True)
class AuditReceipt:
    """What audit-service answers when it has stored an event."""

    event_id: str  # evt_ + 32 hex
    seq: int  # position in the chain
    event_time: str
    payload_refs: list  # one per payload: payload_id, kind, content_hmac


def _check_field_value(value: object, depth: int) -> None:
    if value is None or isinstance(value, bool):
        return
    if isinstance(value, int):
        return
    if isinstance(value, float):
        raise ValueError("audit fields hold no floating-point number; write a decimal as text")
    if isinstance(value, str):
        if len(value) > MAX_FIELD_TEXT or not _FIELD_TEXT.fullmatch(value):
            raise ValueError(
                "audit fields hold codes and identifiers only: at most 200 characters, no spaces. "
                "Text belongs in a payload"
            )
        return
    if isinstance(value, (list, dict)):
        if depth >= MAX_FIELD_DEPTH:
            raise ValueError("audit fields are at most three levels deep")
        items = value.values() if isinstance(value, dict) else value
        if isinstance(value, dict) and not all(isinstance(key, str) for key in value):
            raise ValueError("audit field names are text")
        for item in items:
            _check_field_value(item, depth + 1)
        return
    raise ValueError(f"audit fields hold numbers, true/false, null, codes, lists and objects; got {type(value).__name__}")


def check_fields(fields: dict) -> None:
    """Raise ValueError if `fields` breaks the content-free rules of api/audit-service.md, 4.2."""
    if not isinstance(fields, dict) or not all(isinstance(key, str) for key in fields):
        raise ValueError("audit fields are an object with text names")
    for value in fields.values():
        _check_field_value(value, 0)


def _check_payloads(payloads: list) -> list:
    out = []
    for payload in payloads:
        if not isinstance(payload, dict) or not set(payload) <= {"kind", "text", "json", "subjects"}:
            raise ValueError('an audit payload has "kind", one of "text" and "json", and "subjects"')
        if payload.get("kind") not in PAYLOAD_KINDS:
            raise ValueError("an audit payload kind is one of " + ", ".join(PAYLOAD_KINDS))
        if ("text" in payload) == ("json" in payload):
            raise ValueError('an audit payload has exactly one of "text" and "json"')
        subjects = payload.get("subjects", [])
        if not isinstance(subjects, list) or not all(isinstance(item, str) and item for item in subjects):
            raise ValueError("audit payload subjects are a list of subject ids")
        item = {"kind": payload["kind"], "subjects": list(subjects)}
        if "text" in payload:
            if not isinstance(payload["text"], str):
                raise ValueError('an audit payload "text" is text')
            item["text"] = payload["text"]
        else:
            canonical_json(payload["json"])  # TypeError on a float
            item["json"] = payload["json"]
        out.append(item)
    return out


def build_event(
    event_type: str,
    *,
    outcome: str = "ok",
    reason_code: str | None = None,
    pair_of: str | None = None,
    session: SessionClaims | None = None,
    ids: dict | None = None,
    fields: dict | None = None,
    payloads: list[dict] | None = None,
    idempotency_key: str | None = None,
) -> dict:
    """The request body of POST /v1/events, checked. `session` (checked claims) fills the ids
    actor, session_id, run_id, turn_id, conversation_id and wall_scope; use it when the event
    is written without the session token."""
    if not isinstance(event_type, str) or not _EVENT_TYPE.fullmatch(event_type):
        raise ValueError('an audit event type looks like "query.opened"')
    if outcome not in OUTCOMES:
        raise ValueError("an audit outcome is ok, refused or error")
    if reason_code is not None and not (isinstance(reason_code, str) and _CODE.fullmatch(reason_code)):
        raise ValueError("an audit reason code is snake_case")
    if outcome != "ok" and reason_code is None:
        raise ValueError("an audit event that is not ok needs a reason code")
    if pair_of is not None and not ids_module.is_id(pair_of, "evt"):
        raise ValueError("pair_of is the id of the opened event (evt_ + 32 hex)")

    all_ids: dict[str, str] = {}
    if session is not None:
        from_session = {
            "actor": session.sub, "session_id": session.sid, "run_id": session.run,
            "turn_id": session.trn, "conversation_id": session.cnv, "wall_scope": session.wall_scope,
        }
        all_ids.update({key: value for key, value in from_session.items() if value is not None})
    for key, value in (ids or {}).items():
        if key not in ID_KEYS:
            raise ValueError("audit ids are: " + ", ".join(sorted(ID_KEYS)))
        if value is None:
            continue
        if not isinstance(value, str) or not value:
            raise ValueError("an audit id is text")
        if key in all_ids and all_ids[key] != value:
            raise ValueError(f"the audit id {key} differs from the session's")
        all_ids[key] = value

    checked_fields = dict(fields or {})
    check_fields(checked_fields)
    key = idempotency_key or secrets.token_hex(16)
    if not ids_module.is_request_id(key):
        raise ValueError("an idempotency key is 32 lower-case hex characters")
    return {
        "event_type": event_type,
        "outcome": outcome,
        "reason_code": reason_code,
        "pair_of": pair_of,
        "ids": all_ids,
        "fields": checked_fields,
        "payloads": _check_payloads(list(payloads or [])),
        "idempotency_key": key,
    }


class AuditClient:
    """Writes audit events. Make one at start and keep it."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        attempts: int = 2,
        client: ServiceClient | None = None,
    ):
        if attempts < 1:
            raise ValueError("attempts is at least 1")
        self._client = client or ServiceClient(AUDIENCE, base_url, timeout=timeout)
        self._attempts = attempts

    def _unavailable(self, event_type: str, why: str, status: int | None = None, code: str | None = None) -> IfpError:
        log_event("audit_write_failed", "error", event_type=event_type, why=why, status=status, code=code)
        return IfpError(503, "audit_unavailable", UNAVAILABLE_MESSAGE)

    async def post(self, body: dict, *, session_token: str | None = None) -> AuditReceipt:
        """Post one built event (build_event). Returns the receipt or raises
        IfpError(503, "audit_unavailable"). A failed try is repeated once with the same
        idempotency key, so a repeat can never store the event twice."""
        event_type = body["event_type"]
        for attempt in range(1, self._attempts + 1):
            again = attempt < self._attempts
            try:
                response = await self._client.request("POST", EVENTS_PATH, json=body, bearer=session_token)
            except IfpError:
                if again:
                    await asyncio.sleep(RETRY_PAUSE_SECONDS)
                    continue
                raise self._unavailable(event_type, "unreachable") from None
            if response.status_code in (200, 201):
                try:
                    answer = response.json()
                    receipt = AuditReceipt(
                        event_id=answer["event_id"], seq=answer["seq"], event_time=answer["event_time"],
                        payload_refs=answer["payload_refs"],
                    )
                except Exception:
                    raise self._unavailable(event_type, "answer_not_understood", response.status_code) from None
                if (
                    not ids_module.is_id(receipt.event_id, "evt")
                    or isinstance(receipt.seq, bool) or not isinstance(receipt.seq, int) or receipt.seq < 1
                    or not (isinstance(receipt.event_time, str) and _TIMESTAMP.fullmatch(receipt.event_time))
                    or not isinstance(receipt.payload_refs, list)
                    or len(receipt.payload_refs) != len(body["payloads"])
                ):
                    raise self._unavailable(event_type, "answer_not_understood", response.status_code)
                return receipt
            if response.status_code >= 500 and again:
                await asyncio.sleep(RETRY_PAUSE_SECONDS)
                continue
            code = None
            try:
                code = response.json()["error"]["code"]
                if not (isinstance(code, str) and _CODE.fullmatch(code)):
                    code = None
            except Exception:
                code = None
            raise self._unavailable(event_type, "refused", response.status_code, code)
        raise self._unavailable(event_type, "unreachable")  # not reached: the loop returns or raises

    async def event(
        self,
        event_type: str,
        *,
        outcome: str = "ok",
        reason_code: str | None = None,
        session: SessionClaims | None = None,
        session_token: str | None = None,
        ids: dict | None = None,
        fields: dict | None = None,
        payloads: list[dict] | None = None,
        pair_of: str | None = None,
    ) -> str:
        """Write one event and return its id (evt_...).

        `session_token`: the session token of the request, for the event types that need one
        (api/audit-service.md, section 6, "A+S"); audit-service then takes the session's ids
        from the token. `session`: checked claims, to give the same ids on an event that is
        written with the assertion alone.
        """
        return (await self.event_receipt(
            event_type, outcome=outcome, reason_code=reason_code, session=session,
            session_token=session_token, ids=ids, fields=fields, payloads=payloads, pair_of=pair_of,
        )).event_id

    async def event_receipt(self, event_type: str, *, session_token: str | None = None, **kw) -> AuditReceipt:
        """event(), but returns the whole receipt: event id, chain position, time, and the
        keyed hash of each payload."""
        if session_token is not None and kw.get("session") is not None:
            raise ValueError("give the session token or the claims, not both: the token carries the ids")
        return await self.post(build_event(event_type, **kw), session_token=session_token)

    async def opened(self, event_type: str, **kw) -> str:
        """Write an "opened" event ("query.opened") and return its id. It must succeed before
        any work starts: on failure this raises and the caller's request is refused."""
        if not event_type.endswith(".opened"):
            raise ValueError('an opened event type ends in ".opened"')
        return await self.event(event_type, **kw)

    async def closed(self, opened_ref: str, event_type: str, **kw) -> str:
        """Write the "closed" event of the opened event `opened_ref` and return its id. It
        needs the assertion only, so it can still be written after the session has expired.
        Written whatever the result of the work: give outcome="refused" or "error" with a
        reason_code when the work did not succeed."""
        if not event_type.endswith(".closed"):
            raise ValueError('a closed event type ends in ".closed"')
        if not ids_module.is_id(opened_ref, "evt"):
            raise ValueError("opened_ref is the id that opened() returned")
        if kw.get("session_token") is not None:
            raise ValueError("a closed event needs the assertion only")
        return await self.event(event_type, pair_of=opened_ref, **kw)

    async def release_loaded(self, release: dict) -> str:
        """Write "release.loaded" at every start, from generated/release.json
        (ifp_common.release.load_release)."""
        fields = {
            "release": release["release"],
            "ontology_version": release["ontology_version"],
            "compiler_version": release["compiler_version"],
            "parts": release["parts"],
            "contract_versions": release["contract_versions"],
        }
        return await self.event("release.loaded", fields=fields)

    async def aclose(self) -> None:
        await self._client.aclose()
