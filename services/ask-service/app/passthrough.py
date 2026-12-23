"""5.9: steward and oversight requests, passed on to oversight-service (api/ask-service.md, 5.9).

    /v1/steward/<rest>, /v1/oversight/<rest>   GET, POST, DELETE   ->   oversight-service, the same

The portal's assertion and the person's Keycloak token are checked first (the route's
dependencies, section 4); nothing else is decided here. What is sent on: the same method, the
path exactly as it was received (never decoded and encoded again), the query string and the body
unchanged, the person's token in Authorization, X-IFP-Request-Id unchanged, and a NEW assertion
signed by ask-service for oversight-service. The answer (status and body) is returned unchanged,
whatever it is. Nothing of these requests is stored or logged but the method, the area and the
status.

oversight-service not reachable, or no answer within RELAY_TIMEOUT_SECONDS (150): 503
oversight_service_unavailable. A connection that cannot be made is tried again for a short while
(the service may be starting); an answer, even a 503, is never asked again: a decision may have
been carried out.
"""

from __future__ import annotations

import asyncio
import time

import httpx
from fastapi import Request
from fastapi.responses import Response

from ifp_common import request_id as request_id_module
from ifp_common.assertion import HEADER as ASSERTION_HEADER
from ifp_common.logging import log_event

CONNECT_WAIT_SECONDS = 5.0
FIRST_PAUSE_SECONDS = 0.25
MAX_BODY_BYTES = 64 * 1024


def received_path(request: Request) -> str:
    """The path as it came on the wire, without the query string."""
    raw = request.scope.get("raw_path") or request.url.path.encode("ascii")
    return raw.split(b"?", 1)[0].decode("ascii")


async def pass_on(callee, request: Request, *, wait: float | None = None) -> Response:
    """`callee`: the ServiceClient of oversight-service (app.clients.Neighbours.oversight)."""
    wait = CONNECT_WAIT_SECONDS if wait is None else wait
    path = received_path(request)
    query = request.scope.get("query_string") or b""
    body = await request.body()
    if len(body) > MAX_BODY_BYTES:
        raise _too_large()
    target = path + ("?" + query.decode("ascii") if query else "")
    deadline = time.monotonic() + wait
    pause = FIRST_PAUSE_SECONDS
    while True:
        outgoing = callee._client.build_request(request.method, target, content=body or None)
        wire_path = outgoing.url.raw_path.split(b"?", 1)[0].decode("ascii")
        outgoing.headers[ASSERTION_HEADER] = callee._assertion(request.method, wire_path)
        outgoing.headers[request_id_module.HEADER] = request_id_module.accept_or_new(
            request_id_module.current_request_id())
        authorization = request.headers.get("Authorization")
        if authorization:
            outgoing.headers["Authorization"] = authorization
        if body:
            outgoing.headers["Content-Type"] = request.headers.get("Content-Type") or "application/json"
        try:
            answer = await callee._client.send(outgoing)
        except httpx.ConnectError:
            if time.monotonic() + pause >= deadline:
                log_event("oversight_unreachable", "warning", method=request.method)
                raise callee.unavailable() from None
            await asyncio.sleep(pause)
            pause = min(pause * 2, 1.0)
            continue
        except (httpx.TransportError, httpx.InvalidURL):
            log_event("oversight_unreachable", "warning", method=request.method)
            raise callee.unavailable() from None
        area = "steward" if path.startswith("/v1/steward/") else "oversight"
        log_event("passed_on", area=area, method=request.method, status=answer.status_code)
        headers = {}
        if answer.headers.get("content-type"):
            headers["Content-Type"] = answer.headers["content-type"]
        return Response(content=answer.content, status_code=answer.status_code, headers=headers)


def _too_large():
    from ifp_common.errors import IfpError

    return IfpError(413, "payload_too_large", "The request body is too large.")
