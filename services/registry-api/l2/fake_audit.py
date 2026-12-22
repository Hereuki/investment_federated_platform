"""A stand-in for audit-service, for the tests of registry-api only.

It follows docs/contracts/api/audit-service.md, section 5.1, as far as a writer can see it:
the service assertion is checked (audience audit-service), the body must have the stated
shape, the event type must be one registry-api may write (section 6), the fields must be
free of content (4.2), a repeat with the same idempotency key returns the first answer and
stores nothing, and the answer is 201 with event_id, seq, event_time and payload_refs.

It can be told to fail, through paths under /_test/ that the real service does not have.
They take no credential: this container exists only inside the throw-away test project.

    POST /_test/mode   {"mode": "...", "event_types": [...] or null, "times": n or null}
        ok              store and answer 201 (the default)
        unavailable     answer 503 audit_unavailable, store nothing
        refuse          answer 403 event_type_not_allowed, store nothing
        hang            do not answer for 30 seconds (the client gives up after 5)
        store_then_503  store the event, then answer 503: the answer was lost on the way
                        (a repeat with the same key is given the first answer, 201)
        answers_lost    store the event (once), and answer 503 to it and to every repeat: the
                        writer gives up although the event is in the trail
        hold            do not answer until POST /_test/release; then store and answer 201
      "event_types": the mode is for these types only; other events are stored as usual.
      "times": after this many events the mode is "ok" again.
    POST /_test/release   let every held request go on
    POST /_test/reset     forget every event, mode ok
    GET  /_test/events    everything stored, in order
    GET  /_test/state     {"mode": ..., "held": n, "received": n}
"""

from __future__ import annotations

import asyncio
import datetime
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

# Section 6: what registry-api may write. Nothing else calls this stand-in.
ALLOWED = {
    "registry-api": {"release.loaded", "call.refused", "build.requested", "build.switched", "restriction.added",
                     "restriction.removed"},
}
BODY_KEYS = {"event_type", "outcome", "reason_code", "pair_of", "ids", "fields", "payloads", "idempotency_key"}
MODES = ("ok", "unavailable", "refuse", "hang", "store_then_503", "answers_lost", "hold")
_CODE = re.compile(r"^[a-z][a-z0-9_]*$")
_KEY = re.compile(r"^[0-9a-f]{32}$")
_EVENT_TYPE = re.compile(r"^[a-z][a-z_]*(\.[a-z][a-z_]*)+$")


class State:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.events: list[dict] = []
        self.answers: dict[tuple[str, str], dict] = {}  # (caller, idempotency key) -> first answer
        self.mode = "ok"
        self.event_types: list[str] | None = None
        self.times: int | None = None
        self.held = 0
        self.received = 0
        self.gate = asyncio.Event()

    def mode_for(self, event_type: str) -> str:
        if self.mode == "ok" or (self.event_types is not None and event_type not in self.event_types):
            return "ok"
        mode = self.mode
        if self.times is not None:
            self.times -= 1
            if self.times <= 0:
                self.mode, self.times, self.event_types = "ok", None, None
        return mode


state = State()
app = create_app(load(BaseSettings))


def _refuse(status: int, code: str) -> IfpError:
    return IfpError(status, code, "The audit stand-in refused the event.")


def _check(body: object, caller: Caller) -> dict:
    """Checks 2, 3, 4, 6 and 9 of section 5.1."""
    if not isinstance(body, dict) or not set(body) <= BODY_KEYS or "event_type" not in body:
        raise _refuse(422, "validation_failed")
    event_type = body["event_type"]
    outcome, reason_code = body.get("outcome", "ok"), body.get("reason_code")
    ids, fields, payloads = body.get("ids", {}), body.get("fields", {}), body.get("payloads", [])
    key = body.get("idempotency_key")
    if (
        not isinstance(event_type, str) or not _EVENT_TYPE.fullmatch(event_type)
        or outcome not in OUTCOMES
        or not (reason_code is None or (isinstance(reason_code, str) and _CODE.fullmatch(reason_code)))
        or (outcome != "ok" and reason_code is None)
        or body.get("pair_of") is not None
        or not isinstance(ids, dict) or not set(ids) <= ID_KEYS
        or not all(isinstance(value, str) and value for value in ids.values())
        or not isinstance(fields, dict)
        or payloads != []
        or not (key is None or (isinstance(key, str) and _KEY.fullmatch(key)))
    ):
        raise _refuse(422, "validation_failed")
    if event_type not in set().union(*ALLOWED.values()):
        raise _refuse(422, "event_type_unknown")
    if event_type not in ALLOWED.get(caller.identity, ()):
        raise _refuse(403, "event_type_not_allowed")
    try:
        check_fields(fields)
    except (ValueError, TypeError):
        raise _refuse(422, "fields_not_content_free") from None
    return {
        "event_type": event_type, "outcome": outcome, "reason_code": reason_code, "pair_of": None,
        "ids": {"actor": "service:" + caller.identity, **ids}, "fields": fields, "idempotency_key": key,
    }


def _store(event: dict, caller: Caller) -> dict:
    # Two tries of one event can both be waiting here (mode "hold"): the second one to arrive
    # at this point gets the answer of the first, as audit-service does (section 5.1, check 8).
    first = state.answers.get((caller.identity, event["idempotency_key"]))
    if first is not None:
        return first
    stored = {
        "seq": len(state.events) + 1,
        "event_id": "evt_" + secrets.token_hex(16),
        "event_time": clock.ts(clock.now()),
        "service": caller.identity,
        **event,
    }
    state.events.append(stored)
    answer = {"event_id": stored["event_id"], "seq": stored["seq"], "event_time": stored["event_time"],
              "payload_refs": []}
    if event["idempotency_key"] is not None:
        state.answers[(caller.identity, event["idempotency_key"])] = answer
    return answer


@app.post("/v1/events")
async def append(request: Request, caller: Caller = Depends(caller_of)) -> JSONResponse:
    try:
        body = await request.json()
    except Exception:
        raise _refuse(422, "validation_failed") from None
    event = _check(body, caller)
    state.received += 1
    mode = state.mode_for(event["event_type"])
    if mode == "answers_lost":
        _store(event, caller)  # a repeat appends nothing
        raise _refuse(503, "audit_unavailable")
    first = state.answers.get((caller.identity, event["idempotency_key"]))
    if first is not None:
        return JSONResponse(status_code=201, content=first)  # a repeat: the first answer, nothing appended
    if mode == "unavailable":
        raise _refuse(503, "audit_unavailable")
    if mode == "refuse":
        raise _refuse(403, "event_type_not_allowed")
    if mode == "hang":
        await asyncio.sleep(30)
        raise _refuse(503, "audit_unavailable")
    if mode == "store_then_503":
        _store(event, caller)
        raise _refuse(503, "audit_unavailable")
    if mode == "hold":
        gate = state.gate
        state.held += 1
        try:
            await gate.wait()
        finally:
            state.held -= 1
    return JSONResponse(status_code=201, content=_store(event, caller))


@app.post("/_test/mode")
async def set_mode(request: Request) -> dict:
    body = await request.json()
    if body.get("mode") not in MODES:
        raise _refuse(422, "validation_failed")
    state.mode, state.event_types, state.times = body["mode"], body.get("event_types"), body.get("times")
    return {"mode": state.mode}


@app.post("/_test/release")
async def release() -> dict:
    held = state.held
    state.gate.set()
    state.gate = asyncio.Event()
    if state.mode == "hold":
        state.mode, state.event_types, state.times = "ok", None, None
    return {"released": held}


@app.post("/_test/reset")
async def reset() -> dict:
    state.gate.set()
    state.reset()
    return {"mode": state.mode}


@app.get("/_test/events")
async def events() -> dict:
    return {"items": state.events}


@app.get("/_test/state")
async def get_state() -> dict:
    return {"mode": state.mode, "held": state.held, "received": state.received,
            "time": datetime.datetime.now(datetime.timezone.utc).isoformat()}
