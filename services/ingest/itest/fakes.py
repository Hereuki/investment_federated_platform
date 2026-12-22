"""Fakes for compose.test.yaml: audit-service (POST /v1/events, api/audit-service.md) and
catalog-api as the skeleton stub of the demo branch (every path 501 not_implemented).
GET /_events lists the stored audit events."""

import datetime
import secrets

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
events: list = []


@app.get("/healthz")
async def healthz():
    return {"status": "ok"}


@app.post("/v1/events", status_code=201)
async def post_event(request: Request):
    body = await request.json()
    body["_assertion_present"] = bool(request.headers.get("X-IFP-Assertion"))
    events.append(body)
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"event_id": "evt_" + secrets.token_hex(16), "seq": len(events), "event_time": now,
            "payload_refs": [None for _ in body.get("payloads", [])]}


@app.get("/_events")
async def list_events():
    return events


@app.api_route("/v1/{path:path}", methods=["GET", "PUT", "POST"])
async def catalog_stub(path: str):
    return JSONResponse({"error": {"code": "not_implemented", "message": "Not built.", "audit_ref": None}}, 501)


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000, log_level="warning")
