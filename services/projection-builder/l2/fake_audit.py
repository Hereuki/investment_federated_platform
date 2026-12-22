"""A stand-in for audit-service, for the L2 project of the builder (api/audit-service.md, 5.1, as
far as a writer can see it): the service assertion is checked (audience audit-service), the body
must have the stated shape and content-free fields (4.2), and the answer is 201 with event_id,
seq, event_time and payload_refs. Every service of the project may write here.

It can be told to fail, through paths under /_test/ the real service does not have (no
credential: this container exists only inside the throw-away project):

    POST /_test/mode     {"mode": "ok" | "unavailable", "only": <caller, optional>}
    GET  /_test/events   everything stored, in order (event_type, outcome, reason_code, ids,
                         fields, service)
"""

from __future__ import annotations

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

BODY_KEYS = {"event_type", "outcome", "reason_code", "pair_of", "ids", "fields", "payloads", "idempotency_key"}
_CODE = re.compile(r"^[a-z][a-z0-9_]*$")
_EVENT_TYPE = re.compile(r"^[a-z][a-z_]*(\.[a-z][a-z_]*)+$")
SERVICE_ACTORS = {
    ("registry-api", "build.requested"): ("service:first-builds", "service:projection-builder"),
    ("session-service", "session.opened"): ("service:projection-builder",),
    ("session-service", "session.refused"): ("service:projection-builder",),
}
state = {"events": [], "mode": "ok", "only": None, "keys": {}}
app = create_app(load(BaseSettings))


def _refuse(status: int, code: str) -> IfpError:
    return IfpError(status, code, "The audit stand-in refused the event.")


@app.post("/v1/events")
async def append(request: Request, caller: Caller = Depends(caller_of)) -> JSONResponse:
    try:
        body = await request.json()
    except Exception:
        raise _refuse(422, "validation_failed") from None
    if not isinstance(body, dict) or not set(body) <= BODY_KEYS or "event_type" not in body:
        raise _refuse(422, "validation_failed")
    outcome, reason_code = body.get("outcome", "ok"), body.get("reason_code")
    ids, fields = body.get("ids") or {}, body.get("fields") or {}
    if (not _EVENT_TYPE.fullmatch(str(body["event_type"])) or outcome not in OUTCOMES
            or (outcome != "ok" and not (isinstance(reason_code, str) and _CODE.fullmatch(reason_code)))
            or not isinstance(ids, dict) or not set(ids) <= ID_KEYS):
        raise _refuse(422, "validation_failed")
    # As the real service (services/audit-service, trail._ids_of_event): without a session token
    # a service names only itself as actor, except where the contracts say otherwise.
    actor = ids.get("actor", "service:" + caller.identity)
    if (actor.startswith("service:") and actor != "service:" + caller.identity
            and actor not in SERVICE_ACTORS.get((caller.identity, body["event_type"]), ())):
        raise _refuse(422, "ids_conflict")
    try:
        check_fields(fields)
    except (ValueError, TypeError):
        raise _refuse(422, "fields_not_content_free") from None
    if state["mode"] == "unavailable" and state["only"] in (None, caller.identity):
        raise _refuse(503, "audit_unavailable")
    key = (caller.identity, body.get("idempotency_key"))
    if key in state["keys"]:
        stored = state["keys"][key]
    else:
        stored = {"seq": len(state["events"]) + 1, "event_id": "evt_" + secrets.token_hex(16),
                  "event_time": clock.ts(clock.now()), "service": caller.identity, "event_type": body["event_type"],
                  "outcome": outcome, "reason_code": reason_code, "ids": ids, "fields": fields}
        state["events"].append(stored)
        state["keys"][key] = stored
    refs = [{"payload_id": "pay_" + secrets.token_hex(16), "kind": p.get("kind"), "content_hmac": "x"}
            for p in body.get("payloads") or []]
    return JSONResponse(status_code=201, content={"event_id": stored["event_id"], "seq": stored["seq"],
                                                  "event_time": stored["event_time"], "payload_refs": refs})


@app.post("/_test/mode")
async def set_mode(request: Request) -> dict:
    body = await request.json()
    state["mode"], state["only"] = body["mode"], body.get("only")
    return {"mode": state["mode"]}


@app.get("/_test/events")
async def events() -> dict:
    return {"items": state["events"]}
