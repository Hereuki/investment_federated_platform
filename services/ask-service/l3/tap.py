"""A tap in front of the agent container agent-risk-m001-eu, for the stack test (level L3, ASK-16).

It passes every request on to the real container unchanged (method, path, headers, body) and its
answer back as it arrives (the event stream included), and it keeps the session token of each
POST /v1/runs in memory: what a hostile agent could keep. GET /_tap/tokens hands them to the test
runner, which then shows that the token is refused once ask-service has filed the answer and
closed the session (401 session_closed at query-api and at llm-gateway).

The tap sees only what the agent itself receives. Nothing here is part of the platform.

Started with: python -m ifp_common.serve tap:app
"""

from __future__ import annotations

import json
import os

import httpx

TARGET = os.environ.get("TAP_TARGET", "http://agent-risk-m001-eu:8000").rstrip("/")
seen: list[dict] = []
client = httpx.AsyncClient(timeout=httpx.Timeout(connect=5.0, read=600.0, write=10.0, pool=5.0),
                           follow_redirects=False, trust_env=False)
HOP = {"host", "content-length", "transfer-encoding", "connection"}


async def app(scope, receive, send):
    if scope["type"] == "lifespan":
        while True:
            message = await receive()
            if message["type"] == "lifespan.startup":
                await send({"type": "lifespan.startup.complete"})
            elif message["type"] == "lifespan.shutdown":
                await send({"type": "lifespan.shutdown.complete"})
                return
    body = b""
    while True:
        message = await receive()
        body += message.get("body", b"")
        if not message.get("more_body"):
            break
    path = scope["path"]
    if path in ("/healthz", "/_tap/tokens"):
        answer = {"status": "ok"} if path == "/healthz" else seen
        data = json.dumps(answer).encode()
        await send({"type": "http.response.start", "status": 200,
                    "headers": [(b"content-type", b"application/json")]})
        await send({"type": "http.response.body", "body": data})
        return
    headers = [(k.decode("latin-1"), v.decode("latin-1")) for k, v in scope["headers"]
               if k.decode("latin-1").lower() not in HOP]
    if scope["method"] == "POST" and path == "/v1/runs":
        authorization = next((v for k, v in headers if k.lower() == "authorization"), "")
        try:
            run_id = json.loads(body).get("run_id")
        except ValueError:
            run_id = None
        seen.append({"run_id": run_id, "token": authorization.removeprefix("Bearer ")})
    raw = scope.get("raw_path") or path.encode()
    query = scope.get("query_string") or b""
    url = TARGET + raw.decode("latin-1") + (("?" + query.decode("latin-1")) if query else "")
    request = client.build_request(scope["method"], url, headers=headers, content=body)
    response = await client.send(request, stream=True)
    try:
        await send({"type": "http.response.start", "status": response.status_code,
                    "headers": [(k.encode(), v.encode()) for k, v in response.headers.items()
                                if k.lower() not in HOP]})
        async for chunk in response.aiter_raw():
            await send({"type": "http.response.body", "body": chunk, "more_body": True})
        await send({"type": "http.response.body", "body": b"", "more_body": False})
    finally:
        await response.aclose()
