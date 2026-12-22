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
from ifp_common.errors import IfpError, error_body
from ifp_common.http import APPROVAL_HEADER
from ifp_common.session import SessionClaims, verify_approval_token

from app import anchoring, eventtypes, validation
from app.store import UNAVAILABLE_MESSAGE
from app.trail import Trail, require_steward

AUDIENCE = "audit-service"
DEFAULT_PAGE = 100
MAX_PAGE = 500
MAX_IDEMPOTENCY_ENTRIES = 50000
# A JSON text can be several times larger than the bytes it carries (escapes).
BODY_BYTES_PER_PAYLOAD_BYTE = 2
BODY_SLACK_BYTES = 1024 * 1024

# Memory. The service has 160 MiB, without swap on some hosts, and uses about 55 MiB when
# idle. To be parsed, a request body is held as bytes, then as one text, then as the parsed
# values. Python keeps a text with one, two or four bytes per character, decided by its
# widest character, and builds a text that holds escapes in a buffer that is a quarter too
# large and is copied when it widens: a body of plain ASCII costs twice its size, a body
# with one character outside the Basic Multilingual Plane and escapes up to 11.5 times
# (body_cost below, measured with Python 3.13 by tests/test_memory.py).
#   BODY_MEMORY_BYTES    what the bodies in work at one moment may cost together, and the
#                        most a single body may cost (above it: 413 payload_too_large).
#                        Enough for the largest event body (33 MiB) of ASCII with escapes.
#   BODY_COST_PER_BYTE   what a body is charged per declared byte before it is read; once
#                        it is read and body_cost says more, the charge is raised to that
#   VALUE_MEMORY_BYTES   what one parsed value (object, array, text, number, with its key
#                        and its place in the value around it) takes besides its characters
#   PARSER_MEMORY_BYTES  what the parser itself takes
#   SMALL_BODY_BYTES     a body up to this size is not counted (nearly every event)
#   BODY_WAIT_SECONDS    how long a body waits for its turn before 503 audit_unavailable;
#                        shorter than the 5 seconds the audit client waits for an answer
#   MAX_WAITING_BODIES   more waiting bodies than this are refused at once (503)
BODY_MEMORY_BYTES = 76 * 1024 * 1024
BODY_COST_PER_BYTE = 12
VALUE_MEMORY_BYTES = 256
PARSER_MEMORY_BYTES = 4096
SMALL_BODY_BYTES = 64 * 1024
BODY_WAIT_SECONDS = 4.0
MAX_WAITING_BODIES = 32
RETRY_AFTER_SECONDS = "1"
_CONTINUATION_BYTES = bytes(range(0x80, 0xC0))
_WIDE = re.compile(rb"[\xf0-\xff]")       # the first byte of a character outside the Basic Multilingual Plane
_MIDDLE = re.compile(rb"[\xc4-\xef]")     # the first byte of a character from U+0100 on
_SURROGATE_ESCAPE = re.compile(rb"\\u[dD][89abAB]")   # the escape of half a character outside that plane
# A JSON text, also one that is not closed: every quotation mark starts a match, so the
# search never reads a byte twice.
_JSON_TEXT = re.compile(rb'"[^"\\]*+(?:\\.[^"\\]*+)*+(?:"|\\?\Z)', re.DOTALL)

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


class Busy(Exception):
    """Too many large request bodies are in work: this one is not taken now."""


def busy_response() -> JSONResponse:
    """503 audit_unavailable with Retry-After: nothing was appended."""
    return JSONResponse(status_code=503, content=error_body("audit_unavailable", UNAVAILABLE_MESSAGE),
                        headers={"Retry-After": RETRY_AFTER_SECONDS})


class BodyBudget:
    """Bounds the memory that request bodies in work at the same moment can take.

    Each body is charged its worst cost as a text (12 bytes per declared byte; a body
    without a declared length: the whole budget) and waits until the charge fits. So one
    event of the largest size is worked on alone, and many small ones together. A body up to
    SMALL_BODY_BYTES is never charged and never waits. While a body waits it has not been
    read: it stays with the sender. Once it is read, its charge is raised when parsing it
    takes more (BodyLease.settle): that is so only for a body of very many values. It is
    never lowered: what is done with the parsed body afterwards (the bytes of each payload,
    the ciphertext, the statement for the database) takes memory too.
    """

    def __init__(self, total_bytes: int | None = None, *, wait_seconds: float = BODY_WAIT_SECONDS,
                 max_waiting: int = MAX_WAITING_BODIES, small_bytes: int = SMALL_BODY_BYTES):
        self.total = BODY_MEMORY_BYTES if total_bytes is None else total_bytes
        self.in_use = 0
        self.waiting = 0
        self._wait = wait_seconds
        self._max_waiting = max_waiting
        self._small = small_bytes
        self._waiters: list[asyncio.Future] = []

    def charge_of(self, declared: str | None) -> int:
        if declared is None or not (declared.isascii() and declared.isdigit()):
            return self.total
        size = int(declared)
        return 0 if size <= self._small else min(size * BODY_COST_PER_BYTE, self.total)

    async def take(self, charge: int) -> None:
        """Returns when `charge` fits. Busy after the wait, or at once when too many wait."""
        if charge <= 0:
            return
        if self.in_use + charge > self.total:
            if self.waiting >= self._max_waiting:
                raise Busy()
            loop = asyncio.get_running_loop()
            deadline = loop.time() + self._wait
            self.waiting += 1
            try:
                while self.in_use + charge > self.total:
                    left = deadline - loop.time()
                    if left <= 0:
                        raise Busy()
                    waiter = loop.create_future()
                    self._waiters.append(waiter)
                    try:
                        await asyncio.wait_for(waiter, left)
                    except asyncio.TimeoutError:
                        raise Busy() from None
                    finally:
                        if waiter in self._waiters:
                            self._waiters.remove(waiter)
            finally:
                self.waiting -= 1
        self.in_use += charge

    def give_back(self, charge: int) -> None:
        if charge <= 0:
            return
        self.in_use -= charge
        waiters, self._waiters = self._waiters, []
        for waiter in waiters:
            if not waiter.done():
                waiter.set_result(None)

    async def lease(self, declared: str | None) -> "BodyLease":
        """What a request with this declared Content-Length holds until it is answered."""
        charge = self.charge_of(declared)
        await self.take(charge)
        return BodyLease(self, charge)


class BodyLease:
    """The part of the budget one request holds."""

    def __init__(self, budget: BodyBudget, charge: int):
        self._budget = budget
        self.charge = charge

    async def settle(self, cost: int) -> None:
        """The body was read and parsing it takes `cost`. Busy when that is more than was
        charged and the rest does not come free in time: the lease then stays as it was."""
        if self.charge <= 0:
            return   # a small body is never counted
        cost = min(cost, self._budget.total)
        if cost > self.charge:
            await self._budget.take(cost - self.charge)
            self.charge = cost

    def release(self) -> None:
        charge, self.charge = self.charge, 0
        self._budget.give_back(charge)


def body_cost(data: bytes | bytearray) -> int:
    """An upper bound of the memory it takes to parse this UTF-8 JSON body, counted without
    decoding it: the larger of "the bytes and the text while it is decoded" and "the text
    and the parsed values".

    The text takes its characters times the width of its widest character (1, 2 or 4
    bytes). While a body that is not ASCII is decoded, the text has one place per byte, and
    is copied each time it widens. A parsed text without a backslash is cut out of the text;
    one with a backslash is built in a buffer a quarter too large, which is copied when it
    widens, and can be wider than the text through \\u escapes. Every value takes
    VALUE_MEMORY_BYTES besides its characters."""
    size = len(data)
    plain = data.isascii()
    if plain:
        characters, raw = size, 1
        decoding = 2 * size
    else:
        raw = 4 if _WIDE.search(data) else 2 if _MIDDLE.search(data) else 1
        view, characters, step = memoryview(data), 0, 1024 * 1024
        for start in range(0, size, step):
            characters += len(bytes(view[start:start + step]).translate(None, _CONTINUATION_BYTES))
        decoding = size * (1 + raw + max(raw // 2, 1))
    text = characters * raw
    if b"\\" not in data:
        texts = characters * raw
    else:
        widest = 4 if _SURROGATE_ESCAPE.search(data) else max(raw, 2) if b"\\u" in data else raw
        widths = widest if plain and widest == 1 else widest + max(widest // 2, 1)
        texts = characters * 5 * widths // 4 + 1
    structure = _JSON_TEXT.sub(b"", data)   # what is left holds no text: no longer than the body
    values = structure.count(b",") + structure.count(b"[") + structure.count(b"{") + 1
    return max(decoding, text + texts + values * VALUE_MEMORY_BYTES) + PARSER_MEMORY_BYTES


async def read_json(request: Request, max_bytes: int, max_memory: int | None = None, settle=None) -> object:
    """The JSON value of the request body. 413 when it is larger than any allowed request,
    or when parsing it would take more than `max_memory` (BODY_MEMORY_BYTES, body_cost);
    422 when it is not JSON. `settle` is told what parsing takes before the body is parsed
    (BodyLease.settle)."""
    too_large = IfpError(413, "payload_too_large", validation.TOO_LARGE_MESSAGE)
    if max_memory is None:
        max_memory = BODY_MEMORY_BYTES
    # A body costs at least twice its size, so one over half of max_memory can never fit:
    # it is refused before it is read.
    max_bytes = min(max_bytes, max_memory // 2)
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > max_bytes:
        raise too_large
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > max_bytes:
            raise too_large
        data += chunk
    cost = body_cost(data)
    if cost > max_memory:
        raise too_large
    if settle is not None:
        await settle(cost)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise validation.invalid() from None
    del data  # the bytes are not needed while the text is parsed
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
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
    bodies = BodyBudget()
    app.state.body_budget = bodies
    max_event_body = (settings.audit_max_payload_bytes * settings.audit_max_payloads_per_event
                      * BODY_BYTES_PER_PAYLOAD_BYTE + BODY_SLACK_BYTES)
    max_answer_body = (settings.audit_max_payload_bytes * (validation.MAX_ENVELOPES + 1)
                       * BODY_BYTES_PER_PAYLOAD_BYTE + BODY_SLACK_BYTES)

    @app.post("/v1/events")
    async def post_event(request: Request, caller: Caller = Depends(any_caller)) -> JSONResponse:   # check 1
        try:   # a large body waits here, unread, until it fits (memory)
            lease = await bodies.lease(request.headers.get("content-length"))
        except Busy:
            return busy_response()
        try:
            event = validation.parse_event(await read_json(request, max_event_body, settle=lease.settle))  # 2
            if not eventtypes.is_known(event.event_type):                                       # 3
                raise IfpError(422, "event_type_unknown", UNKNOWN_TYPE_MESSAGE)
            credential = eventtypes.credential(event.event_type, caller.identity)
            if credential is None:                                                              # 4
                raise IfpError(403, "event_type_not_allowed", TYPE_NOT_ALLOWED_MESSAGE)
            validation.check_pair_shape(event)                                                  # 2, needs the type
            # A type that needs the assertion only never looks at a session token: a closed
            # event must still be accepted after its session has expired.
            session: SessionClaims | None = await session_of(request) if credential == eventtypes.AS else None  # 5

            async def work() -> dict:
                return await asyncio.to_thread(trail.write_event, caller.identity, event, session)  # 6 to 11

            return JSONResponse(status_code=201,
                                content=await idempotency.once(caller.identity, event.idempotency_key, work))
        except Busy:
            return busy_response()
        finally:
            lease.release()

    @app.post("/v1/answers", dependencies=[Depends(ask_only)])
    async def post_answer(request: Request) -> JSONResponse:
        session = await session_of(request)
        try:
            lease = await bodies.lease(request.headers.get("content-length"))
        except Busy:
            return busy_response()
        try:
            answer = validation.parse_answer(await read_json(request, max_answer_body, settle=lease.settle))
            return JSONResponse(status_code=201, content=await asyncio.to_thread(trail.file_answer, session, answer))
        except Busy:
            return busy_response()
        finally:
            lease.release()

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
