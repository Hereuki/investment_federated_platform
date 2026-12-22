"""A registry-api that points a session at the wrong build (QRY-12; api/query-api.md, case 13).

It answers POST /v1/builds/resolve and GET /v1/restrictions as registry-api does for the query
API instances (api/registry-api.md 5.2, 5.4) and checks what the real one checks of this
caller: the assertion (audience registry-api, this cell, method and path, one use), the caller
query-api, and exactly the three fields of 5.2 (422 validation_failed otherwise). What it
answers is set by the test through a path the real service does not have (no credential: this
container exists only inside the throw-away project):

    POST /_test/answer   {"build": {...} or null, "restricted_entities": [...], ...}
                         the answer of 5.2; null = 404 no_live_build
"""

from __future__ import annotations

from fastapi import Depends, Request

from ifp_common.app import create_app
from ifp_common.deps import require_caller
from ifp_common.errors import IfpError
from ifp_common.settings import BaseSettings, load

app = create_app(load(BaseSettings))
state: dict = {"answer": None, "calls": 0}


@app.post("/_test/answer")
async def set_answer(request: Request) -> dict:
    state["answer"] = await request.json()
    return {"ok": True}


@app.get("/_test/calls")
async def calls() -> dict:
    return {"calls": state["calls"]}


@app.post("/v1/builds/resolve")
async def resolve(request: Request, caller=Depends(require_caller("query-api", "systems-query", "xregion-query"))):
    body = await request.json()
    if not isinstance(body, dict) or set(body) != {"projection", "wall_scope", "time_pair"} \
            or not all(isinstance(body[name], str) for name in ("projection", "wall_scope")) \
            or not isinstance(body["time_pair"], dict):
        raise IfpError(422, "validation_failed", "The request does not have the expected shape.")
    state["calls"] += 1
    answer = state["answer"]
    if answer is None or answer.get("build") is None:
        raise IfpError(404, "no_live_build", "There is no live build for this projection, scope and time pair.")
    return answer


@app.get("/v1/restrictions")
async def restrictions(caller=Depends(require_caller("query-api", "steward-query", "systems-query", "xregion-query"))):
    return {"items": [], "next_cursor": None, "last_restriction_change_at": None}
