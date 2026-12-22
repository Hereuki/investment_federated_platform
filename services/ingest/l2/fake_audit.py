"""A stand-in for audit-service, for the database tests of ingest-batch only.

It follows docs/contracts/api/audit-service.md, section 5.1, as far as a writer can see it: the
service assertion is checked (audience audit-service), the body must have the stated shape, the
event type must be one the caller may write (catalog-api and ingest-batch), the fields must be free of content (4.2), and the answer is 201 with event_id,
seq, event_time and payload_refs.

It can be told to fail, through paths under /_test/ that the real service does not have. They
take no credential: this container exists only inside the throw-away test project.

    POST /_test/mode     {"mode": "ok" | "unavailable", "only": <caller, optional>}
                         with "only", the mode holds for that caller; the others are served
    POST /_test/reset    forget every event, mode ok
    GET  /_test/events   everything stored, in order

(The stand-in of services/catalog-api/l2/fake_audit.py, with the events of ingest-batch added:
release.loaded, ingest.batch.opened and ingest.batch.closed, api/audit-service.md section 6. A
closed event must name its opened event in pair_of.)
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

ALLOWED = {"catalog-api": {"release.loaded", "call.refused"},
           "ingest-batch": {"release.loaded", "ingest.batch.opened", "ingest.batch.closed"}}
BODY_KEYS = {"event_type", "outcome", "reason_code", "pair_of", "ids", "fields", "payloads", "idempotency_key"}
_CODE = re.compile(r"^[a-z][a-z0-9_]*$")
_EVENT_TYPE = re.compile(r"^[a-z][a-z_]*(\.[a-z][a-z_]*)+$")


class State:
    def __init__(self) -> None:
        self.events: list[dict] = []
        self.mode = "ok"
        self.only: str | None = None


state = State()
app = create_app(load(BaseSettings))


def _refuse(status: int, code: str) -> IfpError:
    return IfpError(status, code, "The audit stand-in refused the event.")


def _check(body: object, caller: Caller) -> dict:
    if not isinstance(body, dict) or not set(body) <= BODY_KEYS or "event_type" not in body:
        raise _refuse(422, "validation_failed")
    event_type = body["event_type"]
    outcome, reason_code = body.get("outcome", "ok"), body.get("reason_code")
    ids, fields, payloads = body.get("ids", {}), body.get("fields", {}), body.get("payloads", [])
    if (
        not isinstance(event_type, str) or not _EVENT_TYPE.fullmatch(event_type)
        or outcome not in OUTCOMES
        or not (reason_code is None or (isinstance(reason_code, str) and _CODE.fullmatch(reason_code)))
        or (outcome != "ok" and reason_code is None)
        or not isinstance(ids, dict) or not set(ids) <= ID_KEYS
        or not isinstance(fields, dict)
        or payloads != []
    ):
        raise _refuse(422, "validation_failed")
    if event_type not in ALLOWED.get(caller.identity, ()):
        raise _refuse(403, "event_type_not_allowed")
    pair_of = body.get("pair_of")
    if event_type.endswith(".closed") != (pair_of is not None):
        raise _refuse(422, "validation_failed")
    if pair_of is not None and not any(e["event_id"] == pair_of for e in state.events):
        raise _refuse(422, "pair_unknown")
    try:
        check_fields(fields)
    except (ValueError, TypeError):
        raise _refuse(422, "fields_not_content_free") from None
    return {"event_type": event_type, "outcome": outcome, "reason_code": reason_code,
            "ids": {"actor": "service:" + caller.identity, **ids}, "fields": fields, "pair_of": pair_of}


@app.post("/v1/events")
async def append(request: Request, caller: Caller = Depends(caller_of)) -> JSONResponse:
    try:
        body = await request.json()
    except Exception:
        raise _refuse(422, "validation_failed") from None
    event = _check(body, caller)
    if state.mode == "unavailable" and state.only in (None, caller.identity):
        raise _refuse(503, "audit_unavailable")
    stored = {"seq": len(state.events) + 1, "event_id": "evt_" + secrets.token_hex(16),
              "event_time": clock.ts(clock.now()), "service": caller.identity, **event}
    state.events.append(stored)
    return JSONResponse(status_code=201, content={"event_id": stored["event_id"], "seq": stored["seq"],
                                                  "event_time": stored["event_time"], "payload_refs": []})


@app.post("/_test/mode")
async def set_mode(request: Request) -> dict:
    body = await request.json()
    if body.get("mode") not in ("ok", "unavailable") or not isinstance(body.get("only"), (str, type(None))):
        raise _refuse(422, "validation_failed")
    state.mode = body["mode"]
    state.only = body.get("only")
    return {"mode": state.mode}


@app.post("/_test/reset")
async def reset() -> dict:
    state.events.clear()
    state.mode = "ok"
    state.only = None
    return {"mode": state.mode}


@app.get("/_test/events")
async def events() -> dict:
    return {"items": state.events}
