"""A fake audit-service for the compose test: stores events in memory.
POST /v1/events -> receipt; GET /_events -> the stored events; POST /_fail/{on|off}."""

import datetime
import secrets

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
events: list = []
state = {"fail": False}


@app.get("/healthz")
async def healthz():
    return {"status": "ok"}


@app.post("/v1/events", status_code=201)
async def post_event(request: Request):
    if state["fail"]:
        return JSONResponse({"error": {"code": "audit_store_unavailable", "message": "down", "audit_ref": None}}, 503)
    body = await request.json()
    body["_assertion_present"] = bool(request.headers.get("X-IFP-Assertion"))
    events.append(body)
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"event_id": "evt_" + secrets.token_hex(16), "seq": len(events), "event_time": now,
            "payload_refs": [None for _ in body.get("payloads", [])]}


@app.get("/_events")
async def list_events():
    return events


@app.post("/_fail/{switch}")
async def fail(switch: str):
    state["fail"] = switch == "on"
    return state


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000, log_level="warning")
