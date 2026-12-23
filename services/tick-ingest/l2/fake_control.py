"""A stand-in for audit-service and catalog-api, for the L2 tests of tick-ingest only.

Run twice from one image: as audit-service-eu (IFP_SERVICE=audit-service) and as catalog-api-eu
(IFP_SERVICE=catalog-api). Both check the service assertion of the caller (ifp_common.deps).

audit-service (api/audit-service.md 5.1 and 6, as far as a writer sees it): tick-ingest may write
release.loaded and tick.window; the body has the stated shape; fields are content-free (4.2); a
repeated idempotency_key from the same caller returns the first answer and stores nothing (the
real service remembers it 120 seconds; this stand-in for its whole life). Answer 201.

catalog-api (api/catalog-api.md 5.5): PUT /v1/products/market.ticks/freshness by tick-ingest;
another product: 403 caller_not_allowed. Answer 200.

Paths under /_test/ (no credential: this container exists only inside the throw-away project):
    POST /_test/mode     {"mode": "ok" | "unavailable"}   unavailable: every write answers 503
    GET  /_test/events   the stored audit events, in order
    GET  /_test/freshness  the freshness calls, in order
"""

from __future__ import annotations

import os
import re
import secrets

from fastapi import Depends, Request
from fastapi.responses import JSONResponse

from ifp_common import clock
from ifp_common.app import create_app
from ifp_common.assertion import Caller
from ifp_common.audit import ID_KEYS, OUTCOMES, check_fields
from ifp_common.deps import caller_of
from ifp_common.errors import IfpError
from ifp_common.settings import BaseSettings, load

ALLOWED = {"tick-ingest": {"release.loaded", "tick.window"}}
BODY_KEYS = {"event_type", "outcome", "reason_code", "pair_of", "ids", "fields", "payloads", "idempotency_key"}
TICK_WINDOW_FIELDS = {"window_id", "topic", "partition", "first_offset", "last_offset", "ticks_read", "ticks_stored",
                      "ticks_duplicate", "ticks_rejected", "window_start", "window_end"}
_EVENT_TYPE = re.compile(r"^[a-z][a-z_]*(\.[a-z][a-z_]*)+$")
_KEY = re.compile(r"^[0-9a-f]{32}$")


class State:
    def __init__(self) -> None:
        self.events: list[dict] = []
        self.answers: dict[tuple, dict] = {}
        self.freshness: list[dict] = []
        self.mode = "ok"


state = State()
app = create_app(load(BaseSettings))
ROLE = os.environ.get("IFP_SERVICE", "")


def _refuse(status: int, code: str) -> IfpError:
    return IfpError(status, code, "The stand-in refused the call.")


@app.post("/v1/events")
async def append(request: Request, caller: Caller = Depends(caller_of)) -> JSONResponse:
    if ROLE != "audit-service":
        raise _refuse(404, "not_found")
    try:
        body = await request.json()
    except Exception:
        raise _refuse(422, "validation_failed") from None
    if not isinstance(body, dict) or not set(body) <= BODY_KEYS or not _EVENT_TYPE.fullmatch(str(body.get("event_type"))):
        raise _refuse(422, "validation_failed")
    event_type = body["event_type"]
    if event_type not in ALLOWED.get(caller.identity, ()):
        raise _refuse(403, "event_type_not_allowed")
    if body.get("outcome", "ok") not in OUTCOMES or body.get("payloads", []) != [] or body.get("pair_of") is not None:
        raise _refuse(422, "validation_failed")
    if not isinstance(body.get("ids", {}), dict) or not set(body.get("ids", {})) <= ID_KEYS:
        raise _refuse(422, "validation_failed")
    fields = body.get("fields", {})
    try:
        check_fields(fields)
    except (ValueError, TypeError):
        raise _refuse(422, "fields_not_content_free") from None
    if event_type == "tick.window" and set(fields) != TICK_WINDOW_FIELDS:
        raise _refuse(422, "validation_failed")
    key = body.get("idempotency_key")
    if key is not None and not _KEY.fullmatch(str(key)):
        raise _refuse(422, "validation_failed")
    if state.mode == "unavailable":
        raise _refuse(503, "audit_unavailable")
    if key is not None and (caller.identity, key) in state.answers:
        return JSONResponse(status_code=201, content=state.answers[(caller.identity, key)])
    stored = {"seq": len(state.events) + 1, "event_id": "evt_" + secrets.token_hex(16),
              "event_time": clock.ts(clock.now()), "service": caller.identity, "event_type": event_type,
              "fields": fields, "idempotency_key": key}
    state.events.append(stored)
    answer = {"event_id": stored["event_id"], "seq": stored["seq"], "event_time": stored["event_time"],
              "payload_refs": []}
    if key is not None:
        state.answers[(caller.identity, key)] = answer
    return JSONResponse(status_code=201, content=answer)


@app.put("/v1/products/{product_id}/freshness")
async def freshness(product_id: str, request: Request, caller: Caller = Depends(caller_of)) -> dict:
    if ROLE != "catalog-api":
        raise _refuse(404, "not_found")
    if caller.identity != "tick-ingest" or product_id != "market.ticks":
        raise _refuse(403, "caller_not_allowed")
    body = await request.json()
    if not isinstance(body, dict) or set(body) != {"last_loaded_at", "last_known_at"}:
        raise _refuse(422, "validation_failed")
    if state.mode == "unavailable":
        raise _refuse(503, "catalog_api_unavailable")
    state.freshness.append(body)
    return {"product_id": product_id, "target_seconds": 300, **body, "freshness_ok": True}


@app.post("/_test/mode")
async def set_mode(request: Request) -> dict:
    body = await request.json()
    if body.get("mode") not in ("ok", "unavailable"):
        raise _refuse(422, "validation_failed")
    state.mode = body["mode"]
    return {"mode": state.mode}


@app.get("/_test/events")
async def events() -> dict:
    return {"items": state.events}


@app.get("/_test/freshness")
async def freshness_calls() -> dict:
    return {"items": state.freshness}
