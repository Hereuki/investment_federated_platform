"""A stand-in for audit-service, for the database tests of session-service only.

It follows docs/contracts/api/audit-service.md, section 5.1, as far as a writer can see it:
the service assertion is checked (audience audit-service), the event type must be one
session-service may write (section 6), the fields must be free of content (4.2), and the
answer is 201 with event_id, seq, event_time and payload_refs.

It can be told to fail, through paths under /_test/ that the real service does not have.
They take no credential: this container exists only inside the throw-away test project.

    POST /_test/mode     {"mode": "ok" | "unavailable", "event_types": [...] or null}
    POST /_test/reset    forget every event, mode ok
    GET  /_test/events   everything stored, in order, with the caller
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

ALLOWED = {"release.loaded", "call.refused", "session.opened", "session.refused", "session.closed",
           "approval.requested", "approval.decided", "approval.refused"}
BODY_KEYS = {"event_type", "outcome", "reason_code", "pair_of", "ids", "fields", "payloads", "idempotency_key"}
_CODE = re.compile(r"^[a-z][a-z0-9_]*$")


class State:
    def __init__(self):
        self.events: list[dict] = []
        self.mode = "ok"
        self.event_types: list[str] | None = None
        self.seq = 0


state = State()
app = create_app(load(BaseSettings))


def invalid() -> IfpError:
    return IfpError(422, "validation_failed", "The request does not have the expected shape.")


@app.post("/v1/events", status_code=201)
async def events(request: Request, caller: Caller = Depends(caller_of)) -> dict:
    body = await request.json()
    if not isinstance(body, dict) or set(body) - BODY_KEYS:
        raise invalid()
    event_type = body.get("event_type")
    if event_type not in ALLOWED or caller.identity != "session-service":
        raise IfpError(403, "event_type_not_allowed", "This caller may not write this event type.")
    if body.get("outcome", "ok") not in OUTCOMES or not set(body.get("ids") or {}) <= ID_KEYS:
        raise invalid()
    if body.get("outcome", "ok") != "ok" and not (isinstance(body.get("reason_code"), str)
                                                  and _CODE.fullmatch(body["reason_code"])):
        raise invalid()
    try:
        check_fields(body.get("fields") or {})
    except ValueError:
        raise IfpError(422, "fields_not_content_free", "An event holds counts, codes and identifiers only.") from None
    if state.mode == "unavailable" and (state.event_types is None or event_type in state.event_types):
        raise IfpError(503, "audit_unavailable", "The audit trail cannot be written at the moment.")
    if request.headers.get("Authorization"):
        raise invalid()  # session-service writes with the assertion only (section 6)
    state.seq += 1
    event_id = "evt_" + secrets.token_hex(16)
    state.events.append(dict(body, event_id=event_id, seq=state.seq, caller=caller.identity))
    return {"event_id": event_id, "seq": state.seq, "event_time": clock.ts(clock.now()), "payload_refs": []}


@app.post("/_test/mode")
async def set_mode(request: Request) -> dict:
    body = await request.json()
    state.mode = body["mode"]
    state.event_types = body.get("event_types")
    return {"mode": state.mode}


@app.post("/_test/reset")
async def reset() -> dict:
    state.events.clear()
    state.mode, state.event_types = "ok", None
    return {"ok": True}


@app.get("/_test/events")
async def stored() -> JSONResponse:
    return JSONResponse(state.events)
