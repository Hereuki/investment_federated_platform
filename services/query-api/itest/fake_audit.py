"""A fake audit-service (api/audit-service.md, 5.1 only) for compose.test.yaml. Events are kept
in memory. It checks the assertion and, where one is sent, the session token (audience
audit-service; not whether it is open).

    python -m ifp_common.serve itest.fake_audit:app      (IFP_SERVICE=audit-service)
GET /_events: what was stored.
"""

from fastapi import Depends, Request

from ifp_common import settings as ifp_settings
from ifp_common.app import create_app
from ifp_common.assertion import Caller
from ifp_common.clock import now, ts
from ifp_common.deps import bearer_token, keyset_of, require_caller
from ifp_common.ids import new_id
from ifp_common.session import verify_session_token
from ifp_common.settings import BaseSettings


class Settings(BaseSettings):
    pass


app = create_app(ifp_settings.load(Settings))
events: list = []


@app.post("/v1/events", status_code=201)
async def post_event(request: Request, caller: Caller = Depends(require_caller("session-service", "query-api"))):
    body = await request.json()
    token, _ = bearer_token(request)
    ids = dict(body.get("ids") or {})
    if token:
        claims = verify_session_token(token, "audit-service", keyset_of(request.app), caller)
        ids.update({"actor": claims.sub, "session_id": claims.sid, "run_id": claims.run,
                    "wall_scope": claims.wall_scope})
    event_id = new_id("evt")
    events.append({**body, "ids": ids, "event_id": event_id, "caller": caller.identity, "with_session": bool(token)})
    return {"event_id": event_id, "seq": len(events), "event_time": ts(now()),
            "payload_refs": [{"payload_id": new_id("pay"), "kind": p["kind"], "content_hmac": "x" * 43}
                             for p in body.get("payloads", [])]}


@app.get("/_events")
async def list_events():
    return events
