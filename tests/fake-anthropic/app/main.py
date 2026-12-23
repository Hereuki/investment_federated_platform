"""fake-anthropic: the stand-in for the hosted model API (docs/contracts/api/llm-gateway.md, 8).

Profile `test` only, on `<cell>-egress` with the alias `fake-anthropic`, port 8000. It lets
the real hosted code path of the gateway run without a key: the vendor's SDK, the proxy
llm-egress, streaming, errors and refusals.

    GET    /healthz, /readyz      health (ifp_common.app)
    POST   /v1/messages           the vendor's Messages API, checked and scripted (app.vendor)
    GET    /_test/requests        the requests received: headers (never the key) and bodies
    DELETE /_test/requests        clears that list and the attempt counters

Started with: python -m ifp_common.serve app.main:app
"""

from __future__ import annotations

import asyncio
import hashlib
import json

from fastapi import Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from ifp_common.app import create_app
from ifp_common.logging import log_event

from app import vendor
from app.config import load_settings

settings = load_settings()
app = create_app(settings)

# Headers that are never kept in the record: the credential, and what only the transport needs.
HIDDEN_HEADERS = frozenset({"x-api-key", "authorization", "proxy-authorization", "cookie"})


class State:
    """What the fake remembers between requests; cleared by DELETE /_test/requests."""

    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.attempts: dict[str, int] = {}
        self.answers = 0

    def clear(self) -> None:
        self.requests.clear()
        self.attempts.clear()


state = State()
app.state.fake = state


def _error(status: int, error_type: str, message: str, *, retry_after: str | None = None) -> JSONResponse:
    headers = {"request-id": "req_fake"}
    if retry_after is not None:
        headers["retry-after"] = retry_after
    return JSONResponse(vendor.error_body(error_type, message), status_code=status, headers=headers)


class _CutStream(Exception):
    """Raised inside the stream on purpose: the server then closes the connection without
    ending the chunked body, as a dropped connection looks to the client."""


@app.post("/v1/messages")
async def messages(request: Request) -> Response:
    headers = {name.lower(): value for name, value in request.headers.items()}
    raw = await request.body()
    try:
        body = json.loads(raw)
    except ValueError:
        body = None
    state.requests.append({"headers": {name: value for name, value in headers.items() if name not in HIDDEN_HEADERS},
                           "body": body})
    problem = vendor.check_request(headers, body)
    if problem is not None:
        log_event("fake.refused", "info", status=problem[0], error_type=problem[1])
        return _error(*problem)
    key = hashlib.sha256(vendor.question_of(body).encode("utf-8")).hexdigest()
    state.attempts[key] = state.attempts.get(key, 0) + 1
    plan = vendor.plan_answer(body, state.attempts[key])
    if plan.slow:
        await asyncio.sleep(plan.slow)
    if plan.error is not None:
        log_event("fake.error", "info", status=plan.error[0], error_type=plan.error[1])
        return _error(*plan.error, retry_after=plan.retry_after)
    state.answers += 1
    message = vendor.message_of(plan, state.answers, body["model"])
    stream = body.get("stream") is True
    log_event("fake.answer", "info", stream=stream, stop_reason=message["stop_reason"], blocks=len(message["content"]),
              cut=plan.cut, malformed=plan.malformed)
    if not stream:
        if plan.cut or plan.malformed:
            return Response(b'{"id": "msg_fake", "type": "message", "content": [', media_type="application/json")
        return JSONResponse(message)

    async def events():
        if plan.cut:
            yield vendor.sse(*vendor.stream_events(message)[0])
            await asyncio.sleep(0.2)  # let message_start reach the client before the connection drops
            raise _CutStream()
        if plan.malformed:
            yield vendor.sse(*vendor.stream_events(message)[0])
            yield b"event: content_block_start\ndata: {not json\n\n"
            return
        for name, data in vendor.stream_events(message):
            yield vendor.sse(name, data)

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"request-id": "req_fake", "cache-control": "no-cache"})


@app.get("/_test/requests")
async def recorded() -> list[dict]:
    return list(state.requests)


@app.delete("/_test/requests")
async def cleared() -> dict:
    state.clear()
    return {"cleared": True}
