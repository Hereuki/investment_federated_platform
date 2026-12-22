"""Stand-ins for session-service and audit-service, for the container tests (L2) of
llm-gateway only. Started as `python -m ifp_common.serve fakes:<app>`; IFP_SERVICE says which
one this container is.

session-service (api/session-service.md, 5.8), as far as the gateway can see it:
    GET  /v1/sessions/{sid}/state     the caller's assertion is checked (llm-gateway only)
    POST /_test/close {"sid": ...}    the session is closed from now on

audit-service (api/audit-service.md, 5.1 and 6), as far as a writer can see it: the assertion
is checked (audience audit-service, caller llm-gateway); run.opened and model.call.opened must
carry a session token that verifies (audience audit-service; this image holds no policy data:
NOT_HELD), every other type must not; a closed event names an opened event of its type that
is not closed yet; fields are content-free (the shared library's rule).
    GET  /_test/events                everything stored, in order
    POST /_test/reset                 forget every event

The /_test/ paths take no credential: these containers exist only in the throw-away project.
"""

from __future__ import annotations

import os
import secrets

from fastapi import Depends, Request

from ifp_common import clock
from ifp_common.app import create_app
from ifp_common.assertion import Caller, require_caller
from ifp_common.audit import check_fields
from ifp_common.deps import bearer_token, keyset_of
from ifp_common.errors import IfpError
from ifp_common.session import verify_session_token
from ifp_common.settings import BaseSettings, load
from ifp_common.walls import NOT_HELD

WITH_SESSION = ("run.opened", "model.call.opened")
OPENED_OF = {"run.closed": "run.opened", "model.call.closed": "model.call.opened"}
TYPES = ("release.loaded", "call.refused", *WITH_SESSION, *OPENED_OF)

settings = load(BaseSettings)
app = create_app(settings)
closed_sessions: set[str] = set()
events: list[dict] = []


def invalid() -> IfpError:
    return IfpError(422, "validation_failed", "The request does not have the expected shape.")


if os.environ.get("IFP_SERVICE") == "session-service":

    @app.get("/v1/sessions/{sid}/state")
    async def state(sid: str, caller: Caller = Depends(require_caller("llm-gateway"))) -> dict:
        is_open = sid not in closed_sessions
        return {"sid": sid, "open": is_open, "expires_at": "2099-01-01T00:00:00Z",
                "closed_at": None if is_open else clock.ts(clock.now()),
                "close_reason": None if is_open else "answer_filed"}

    @app.post("/_test/close")
    async def close(request: Request) -> dict:
        closed_sessions.add((await request.json())["sid"])
        return {"closed": len(closed_sessions)}

else:

    @app.post("/v1/events", status_code=201)
    async def post_event(request: Request, caller: Caller = Depends(require_caller("llm-gateway"))) -> dict:
        body = await request.json()
        if not isinstance(body, dict) or body.get("event_type") not in TYPES:
            raise IfpError(403, "event_type_not_allowed", "This caller may not write this event type.")
        event_type = body["event_type"]
        token, _ = bearer_token(request)
        if (event_type in WITH_SESSION) != (token is not None):
            raise invalid()
        session = None
        if token is not None:
            session = verify_session_token(token, "audit-service", keyset_of(request.app), caller, scopes=NOT_HELD)
        if event_type in OPENED_OF:
            opened = [e for e in events if e["event_id"] == body.get("pair_of")]
            if not opened or opened[0]["event_type"] != OPENED_OF[event_type]:
                raise IfpError(422, "pair_not_found", "The opened event of this pair was not found.")
            if any(e.get("pair_of") == body["pair_of"] for e in events):
                raise IfpError(409, "pair_already_closed", "This pair is already closed.")
        try:
            check_fields(body.get("fields") or {})
        except ValueError:
            raise IfpError(422, "fields_not_content_free", "An event holds counts, codes and identifiers only.") \
                from None
        event_id = "evt_" + secrets.token_hex(16)
        stored = dict(body, event_id=event_id, caller=caller.identity,
                      session_id=session.sid if session else None, run_id=session.run if session else None)
        events.append(stored)
        return {"event_id": event_id, "seq": len(events), "event_time": clock.ts(clock.now()),
                "payload_refs": [{"payload_id": "pay_" + secrets.token_hex(16), "kind": p.get("kind"),
                                  "content_hmac": "x"} for p in body.get("payloads") or []]}

    @app.get("/_test/events")
    async def all_events() -> list[dict]:
        return events

    @app.post("/_test/reset")
    async def reset() -> dict:
        events.clear()
        return {"events": 0}
