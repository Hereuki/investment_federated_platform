"""The HTTP paths of audit-service (docs/contracts/api/audit-service.md, section 5).

Every path has an allow-list of callers (require_caller) and checks its credentials before
it looks at anything the caller sent: a body is read by hand, after the assertion, so a
caller that is not allowed never gets a remark about its body.

The work itself is in app/trail.py; it runs in a worker thread, because the database driver
is synchronous.
"""

from __future__ import annotations

import asyncio
import json
import re
import time

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse

from ifp_common import deps
from ifp_common.assertion import Caller
from ifp_common.errors import IfpError
from ifp_common.http import APPROVAL_HEADER
from ifp_common.session import SessionClaims, verify_approval_token

from app import anchoring, eventtypes, validation
from app.trail import Trail, require_steward

AUDIENCE = "audit-service"
DEFAULT_PAGE = 100
MAX_PAGE = 500
MAX_IDEMPOTENCY_ENTRIES = 50000
# A JSON text can be several times larger than the bytes it carries (escapes).
BODY_BYTES_PER_PAYLOAD_BYTE = 2
BODY_SLACK_BYTES = 1024 * 1024

_PLAIN = re.compile(r"^[A-Za-z0-9_.:/@+=,#-]{1,200}$")
_CURSOR = re.compile(r"^[0-9]{1,18}$")
_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_SEARCH_TEXT = ("session_id", "run_id", "turn_id", "conversation_id", "build_id", "event_type", "service")
_SEARCH_TIME = ("from", "to")
_SEARCH_OTHER = ("limit", "cursor")

UNKNOWN_TYPE_MESSAGE = "This event type is not known."
TYPE_NOT_ALLOWED_MESSAGE = "The calling service may not write this event type."
APPROVAL_MESSAGE = "The approval could not be verified."


class Idempotency:
    """A repeated idempotency_key of the same caller returns the first response and appends
    nothing (5.1). Kept in memory for AUDIT_IDEMPOTENCY_SECONDS; a repeat that arrives while
    the first call is still at work waits for it."""

    def __init__(self, seconds: int, monotonic=time.monotonic):
        self._seconds = seconds
        self._monotonic = monotonic
        self._entries: dict[tuple[str, str], tuple[float, asyncio.Future]] = {}

    def _prune(self) -> None:
        now = self._monotonic()
        for key in [key for key, (until, _) in self._entries.items() if until <= now]:
            del self._entries[key]
        while len(self._entries) >= MAX_IDEMPOTENCY_ENTRIES:
            del self._entries[next(iter(self._entries))]

    async def once(self, caller: str, key: str | None, work) -> dict:
        if key is None:
            return await work()
        found = self._entries.get((caller, key))
        if found is not None and found[0] > self._monotonic():
            return await asyncio.shield(found[1])
        self._prune()
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self._entries[(caller, key)] = (self._monotonic() + self._seconds, future)
        try:
            result = await work()
        except BaseException as error:
            # A call that failed appended nothing: the key is free again.
            self._entries.pop((caller, key), None)
            if isinstance(error, Exception):
                future.set_exception(error)
                future.exception()  # marks it as seen: no "never retrieved" warning
            else:
                future.cancel()
            raise
        future.set_result(result)
        return result


async def read_json(request: Request, max_bytes: int) -> object:
    """The JSON value of the request body. 413 when it is larger than any allowed request,
    422 when it is not JSON."""
    too_large = IfpError(413, "payload_too_large", validation.TOO_LARGE_MESSAGE)
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > max_bytes:
        raise too_large
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > max_bytes:
            raise too_large
        chunks.append(chunk)
    try:
        return json.loads(b"".join(chunks).decode("utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise validation.invalid() from None


def _one_query_value(request: Request, name: str) -> str | None:
    values = request.query_params.getlist(name)
    if len(values) > 1:
        raise validation.invalid()
    return values[0] if values else None


def _search_arguments(request: Request) -> tuple[dict, int, int]:
    """The filters, the limit and the cursor of GET /v1/events. 422 for anything else."""
    if not set(request.query_params.keys()) <= set(_SEARCH_TEXT + _SEARCH_TIME + _SEARCH_OTHER):
        raise validation.invalid()
    filters: dict = {}
    for name in _SEARCH_TEXT:
        value = _one_query_value(request, name)
        if value is not None:
            if not _PLAIN.fullmatch(value):
                raise validation.invalid()
            filters[name] = value
    for name in _SEARCH_TIME:
        value = _one_query_value(request, name)
        if value is not None:
            if not _TIMESTAMP.fullmatch(value):
                raise validation.invalid()
            try:
                filters[name] = anchoring.parse_time(value)
            except ValueError:
                raise validation.invalid() from None
    limit_text = _one_query_value(request, "limit")
    if limit_text is None:
        limit = DEFAULT_PAGE
    elif limit_text.isdigit() and 1 <= int(limit_text) <= MAX_PAGE:
        limit = int(limit_text)
    else:
        raise validation.invalid()
    cursor = _one_query_value(request, "cursor")
    if cursor is not None and not _CURSOR.fullmatch(cursor):
        raise validation.invalid()
    return filters, limit, int(cursor) if cursor is not None else 0


def install_routes(app: FastAPI, trail: Trail, settings) -> None:
    session_of = deps.require_session(AUDIENCE)
    any_caller = deps.require_caller(*eventtypes.CALLERS)
    ask_only = deps.require_caller("ask-service")
    oversight_only = deps.require_caller("oversight-service")
    idempotency = Idempotency(settings.audit_idempotency_seconds)
    max_event_body = (settings.audit_max_payload_bytes * settings.audit_max_payloads_per_event
                      * BODY_BYTES_PER_PAYLOAD_BYTE + BODY_SLACK_BYTES)
    max_answer_body = (settings.audit_max_payload_bytes * (validation.MAX_ENVELOPES + 1)
                       * BODY_BYTES_PER_PAYLOAD_BYTE + BODY_SLACK_BYTES)

    @app.post("/v1/events")
    async def post_event(request: Request, caller: Caller = Depends(any_caller)) -> JSONResponse:   # check 1
        event = validation.parse_event(await read_json(request, max_event_body))                # 2
        if not eventtypes.is_known(event.event_type):                                           # 3
            raise IfpError(422, "event_type_unknown", UNKNOWN_TYPE_MESSAGE)
        credential = eventtypes.credential(event.event_type, caller.identity)
        if credential is None:                                                                  # 4
            raise IfpError(403, "event_type_not_allowed", TYPE_NOT_ALLOWED_MESSAGE)
        validation.check_pair_shape(event)                                                      # 2, needs the type
        # A type that needs the assertion only never looks at a session token: a closed event
        # must still be accepted after its session has expired.
        session: SessionClaims | None = await session_of(request) if credential == eventtypes.AS else None   # 5

        async def work() -> dict:
            return await asyncio.to_thread(trail.write_event, caller.identity, event, session)  # 6 to 11

        return JSONResponse(status_code=201, content=await idempotency.once(caller.identity, event.idempotency_key, work))

    @app.post("/v1/answers", dependencies=[Depends(ask_only)])
    async def post_answer(request: Request) -> JSONResponse:
        session = await session_of(request)
        answer = validation.parse_answer(await read_json(request, max_answer_body))
        return JSONResponse(status_code=201, content=await asyncio.to_thread(trail.file_answer, session, answer))

    @app.get("/v1/receipts/{answer_ref}", dependencies=[Depends(ask_only)])
    async def get_receipt(request: Request, answer_ref: str) -> dict:
        session = await session_of(request)
        return await asyncio.to_thread(trail.receipt, session, answer_ref)

    @app.get("/v1/answers/{answer_ref}", dependencies=[Depends(ask_only)])
    async def get_answer(request: Request, answer_ref: str) -> dict:
        session = await session_of(request)                                # check 1: never without a session
        purpose = _one_query_value(request, "purpose") or "reopen"
        if purpose not in ("reopen", "history") or set(request.query_params.keys()) - {"purpose"}:
            raise validation.invalid()
        return await asyncio.to_thread(trail.release, session, answer_ref, purpose)

    @app.get("/v1/events", dependencies=[Depends(oversight_only)])
    async def search_events(request: Request) -> dict:
        session = await session_of(request)
        require_steward(session)
        filters, limit, after_seq = _search_arguments(request)
        return await asyncio.to_thread(trail.search, session, filters, limit, after_seq)

    @app.get("/v1/events/{event_id}", dependencies=[Depends(oversight_only)])
    async def get_event(request: Request, event_id: str) -> dict:
        session = await session_of(request)
        return await asyncio.to_thread(trail.lookup, session, event_id)

    @app.post("/v1/erasures", dependencies=[Depends(oversight_only)])
    async def post_erasure(request: Request) -> dict:
        session = await session_of(request)
        require_steward(session)
        subject_id = validation.parse_erasure(await read_json(request, BODY_SLACK_BYTES))
        tokens = request.headers.getlist(APPROVAL_HEADER)
        refused = IfpError(403, "approval_invalid", APPROVAL_MESSAGE)
        if len(tokens) != 1:
            raise refused
        # Signature, type, cell, audience, expiry, two different people: all 403 approval_invalid.
        approval = verify_approval_token(tokens[0], AUDIENCE, deps.keyset_of(request.app), cell=settings.ifp_cell)
        target = approval["target"]
        if approval["kind"] != "erasure" or not isinstance(target, dict) or target.get("subject_id") != subject_id:
            raise refused
        return await asyncio.to_thread(trail.erase, session, approval, subject_id)
