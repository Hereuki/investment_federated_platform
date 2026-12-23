"""The event stream relay: GET /api/v1/turns/{turn_id}/events (docs/contracts/api/portal.md, 8).

The portal opens GET /v1/turns/{turn_id}/events at ask-service with a fresh exchanged token and
relays what arrives byte for byte, as it arrives: no buffering, no change, nothing logged.
Resuming: the request header Last-Event-ID (a browser sends it when it reconnects) wins over the
query parameter `after`; the number goes upstream as Last-Event-ID and as ?after=<seq>.

    before the stream starts   ordinary JSON errors (401, 403, 404, 503 ...), passed on unchanged
    an event                   relayed as received; the portal reads along only to see `done`
    done                       the pointer's status and receipt_ref are written; the response ends
    the browser goes away      the upstream stream is closed; the run goes on
    the upstream breaks, ends  one `error` event without an id: line (code stream_interrupted,
    early or is silent for     fatal false), then the response ends. The browser reconnects and
    STREAM_SILENCE_SECONDS     resumes
"""

from __future__ import annotations

import asyncio
import json
import re

from asgiref.sync import sync_to_async
from django.conf import settings
from django.http import HttpResponse, StreamingHttpResponse

from ifp_common import clock
from ifp_common.logging import log_event

from accounts import tokens
from ask.relay import TOKEN_INVALID
from conversations import index
from core.errors import error_response, portal_error
from core.schemas import TURN_ID
from platform_client import ask

MEDIA_TYPE = "text/event-stream; charset=utf-8"
MAX_SEQ_DIGITS = 9
INTERRUPTED_MESSAGE = "The connection to the platform was interrupted. Reconnecting resumes the stream."


class EventReader:
    """Reads Server-Sent Events along a byte stream, to see which events went by."""

    def __init__(self):
        self._buffer = b""

    def feed(self, chunk: bytes) -> list[tuple[str, dict | None]]:
        self._buffer += chunk
        events = []
        while True:
            match = re.search(rb"\r?\n\r?\n", self._buffer)
            if match is None:
                break
            block, self._buffer = self._buffer[:match.start()], self._buffer[match.end():]
            kind, data = None, []
            for line in block.decode("utf-8", "replace").splitlines():
                if line.startswith("event:"):
                    kind = line[6:].strip()
                elif line.startswith("data:"):
                    data.append(line[5:].lstrip(" "))
            if kind is None:
                continue
            try:
                parsed = json.loads("\n".join(data)) if data else None
            except ValueError:
                parsed = None
            events.append((kind, parsed if isinstance(parsed, dict) else None))
        return events


def interrupted_event(turn_id: str) -> bytes:
    data = {"turn_id": turn_id, "seq": None, "at": clock.ts(clock.now()), "code": "stream_interrupted",
            "message": INTERRUPTED_MESSAGE, "audit_ref": None, "fatal": False, "can_build": False}
    return ("event: error\ndata: " + json.dumps(data, separators=(",", ":")) + "\n\n").encode("utf-8")


def resume_point(request) -> int | None | str:
    """The number after which the stream starts; None for the start; "invalid" when malformed."""
    if set(request.GET) - {"after"}:
        return "invalid"
    header = request.headers.get("Last-Event-ID")
    raw = header if header not in (None, "") else request.GET.get("after")
    if raw in (None, ""):
        return None
    if not raw.isdigit() or len(raw) > MAX_SEQ_DIGITS:
        return "invalid"
    return int(raw)


async def _open(request, path: str, after: int | None):
    """Opens the upstream stream; repeats once after 401 keycloak_token_invalid (portal.md, 5.4)."""
    for attempt in range(2):
        bearer = await sync_to_async(tokens.platform_token)(request, force_refresh=attempt == 1)
        upstream = await ask.open_stream(path, bearer=bearer, after=after)
        if upstream.status_code == 200:
            return upstream, None
        try:
            body = await upstream.body()
        except ask.StreamLost:
            await upstream.aclose()
            raise portal_error("ask_service_unavailable") from None
        await upstream.aclose()
        if upstream.status_code == 401 and attempt == 0 and _code(body) == TOKEN_INVALID:
            continue
        return None, (upstream.status_code, body, upstream.headers.get("content-type") or "application/json")
    return None, None  # not reached


def _code(body: bytes) -> str | None:
    try:
        return json.loads(body)["error"]["code"]
    except (ValueError, KeyError, TypeError):
        return None


async def relay(upstream: ask.UpstreamStream, turn_id: str, user_sub: str):
    silence = settings.IFP.stream_silence_seconds
    reader = EventReader()
    done = None
    chunks = upstream.chunks()
    try:
        while done is None:
            try:
                chunk = await asyncio.wait_for(chunks.__anext__(), timeout=silence)
            except StopAsyncIteration:
                break
            except (asyncio.TimeoutError, ask.StreamLost):
                break
            yield chunk
            for kind, data in reader.feed(chunk):
                if kind == "done":
                    done = data or {}
        if done is None:
            log_event("stream_interrupted", "warning", ids={"turn_id": turn_id})
            yield interrupted_event(turn_id)
            return
        status = done.get("status")
        if isinstance(status, str):
            receipt_ref = done.get("receipt_ref") if isinstance(done.get("receipt_ref"), str) else None
            try:
                await sync_to_async(index.record_status)(user_sub, turn_id, status, receipt_ref)
            except Exception as exc:  # the answer is filed on the platform either way
                log_event("pointer_write_failed", "error", ids={"turn_id": turn_id}, exception=type(exc).__name__)
    finally:
        await chunks.aclose()
        await upstream.aclose()


async def turn_events(request, turn_id: str):
    if not re.fullmatch(TURN_ID, turn_id):
        return error_response("not_found")
    after = resume_point(request)
    if after == "invalid":
        return error_response("validation_failed")
    path = f"/v1/turns/{turn_id}/events"
    upstream, refused = await _open(request, path, after)
    if upstream is None:
        status, body, content_type = refused
        return HttpResponse(body, status=status, content_type=content_type)
    response = StreamingHttpResponse(relay(upstream, turn_id, request.web_session.user_sub), content_type=MEDIA_TYPE)
    response["X-Accel-Buffering"] = "no"
    response["Cache-Control"] = "no-store"
    return response
