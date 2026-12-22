"""Fakes for compose.test.yaml, one process under several network names:

- registry-api: the routes of api/registry-api.md the builder and first-builds call (5.3, 5.6
  to 5.14), state in memory;
- audit-service: POST /v1/events (api/audit-service.md); GET /_events lists them;
- session-service: POST /v1/build-test-sessions and POST /v1/sessions/{sid}/close (5.6, 5.9),
  signed with the cell's session key; POST /_test/agent-session makes an agent session for the
  checker (as ask-service would get one);
- opa: POST /v1/data/ifp/build, a standing build of a known scope with a free slot is allowed;
- catalog-api: the skeleton stub of the demo branch (501 on every path);
- embedding: POST /embed, GET /health, GET /info as api/embedding.md says (stub vectors:
  384 numbers from a hash of the text, length 1).
"""

import hashlib
import json
import math
import os
import secrets
import time

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from ifp_common import clock
from ifp_common.envelope import canonical_json
from ifp_common.session import sign_session_token

app = FastAPI()
POLICY = json.load(open("/app/generated/policy/data.json", encoding="utf-8"))["ifp"]
SLOTS = {n: {"slot_no": n, "slot_identity": f"ontop-slot-{n:02d}", "state": "idle", "build_id": None,
             "generation": 0} for n in range(1, int(os.environ.get("FAKE_SLOTS", "1")) + 1)}
REQUESTS: dict = {}
BUILDS: dict = {}
EVENTS: list = []
EMBED_CALLS: list = []


def now() -> str:
    return clock.ts(clock.now())


def error(status: int, code: str):
    return JSONResponse({"error": {"code": code, "message": code, "audit_ref": None}}, status)


# ------------------------------------------------------------------------ audit

@app.post("/v1/events", status_code=201)
async def post_event(request: Request):
    body = await request.json()
    body["_assertion_present"] = bool(request.headers.get("X-IFP-Assertion"))
    EVENTS.append(body)
    return {"event_id": "evt_" + secrets.token_hex(16), "seq": len(EVENTS), "event_time": now(),
            "payload_refs": []}


@app.get("/_events")
async def list_events():
    return EVENTS


# ------------------------------------------------------------------------ registry

def _request_view(r: dict) -> dict:
    build = BUILDS.get(r.get("build_id") or "")
    return {**{k: v for k, v in r.items() if not k.startswith("_")},
            "build_status": build["status"] if build else None,
            "failure_code": build["failure_code"] if build else None}


@app.post("/v1/build-requests")
async def build_request(request: Request):
    body = await request.json()
    if body.get("only_if_no_live_build"):
        for build in BUILDS.values():
            if (build["projection"], build["wall_scope"], build["status"]) == (body["projection"], body["wall_scope"], "live"):
                return JSONResponse({**_request_view(REQUESTS[build["request_id"]]), "existing": True, "audit_ref": None})
    for r in REQUESTS.values():
        if (r["projection"], r["wall_scope"]) == (body["projection"], body["wall_scope"]) and r["status"] in ("queued", "claimed"):
            return JSONResponse({**_request_view(r), "existing": True, "audit_ref": None})
    request_id = "req_" + secrets.token_hex(16)
    REQUESTS[request_id] = {"request_id": request_id, **{k: body.get(k) for k in (
        "projection", "wall_scope", "kind", "time_mode", "as_of", "known_at", "requested_by", "reason")},
        "requested_at": now(), "status": "queued", "claimed_at": None, "finished_at": None, "build_id": None,
        "refusal_code": None, "_seq": len(REQUESTS)}
    return JSONResponse({**_request_view(REQUESTS[request_id]), "existing": False, "audit_ref": None}, 201)


@app.get("/v1/build-requests/{request_id}")
async def get_request(request_id: str):
    if request_id not in REQUESTS:
        return error(404, "not_found")
    return _request_view(REQUESTS[request_id])


@app.post("/v1/build-requests/claim")
async def claim():
    resumed = [r for r in REQUESTS.values() if r["status"] == "claimed"]
    if resumed:
        r, again = resumed[0], True
    else:
        queued = sorted((r for r in REQUESTS.values() if r["status"] == "queued"), key=lambda r: r["_seq"])
        if not queued:
            return Response(status_code=204)
        r, again = queued[0], False
        r.update(status="claimed", claimed_at=now(), build_id="b_" + secrets.token_hex(16))
        scope = POLICY["wall_scopes"][r["wall_scope"]]
        BUILDS[r["build_id"]] = {
            "build_id": r["build_id"], "projection": r["projection"], "wall_scope": r["wall_scope"],
            "walls": sorted(scope["walls"]), "region": scope["region"], "kind": r["kind"], "time_mode": r["time_mode"],
            "status": "building", "slot_no": None, "failure_code": None, "request_id": r["request_id"],
            "manifest_sha256": None, "published_at": None, "live_at": None, "retired_at": None, "created_at": now()}
    build = BUILDS[r["build_id"]]
    return {"request": {k: r[k] for k in ("request_id", "projection", "wall_scope", "kind", "time_mode", "as_of",
                                          "known_at", "requested_by", "reason", "requested_at")},
            "build_id": build["build_id"], "walls": build["walls"], "region": build["region"],
            "state": {"free_slots": sum(1 for s in SLOTS.values() if s["state"] == "idle"), "requested_today": 0},
            "resumed": again}


@app.post("/v1/build-requests/{request_id}/refuse")
async def refuse(request_id: str, request: Request):
    body = await request.json()
    r = REQUESTS[request_id]
    if r["status"] != "claimed":
        return error(409, "request_not_claimed")
    r.update(status="refused", refusal_code=body["refusal_code"], finished_at=now())
    BUILDS[r["build_id"]].update(status="failed", failure_code=body["refusal_code"], retired_at=now())
    return _request_view(r)


@app.post("/v1/builds/{build_id}/reserve-slot")
async def reserve(build_id: str):
    build = BUILDS.get(build_id)
    if build is None:
        return error(404, "not_found")
    if build["status"] != "building":
        return error(409, "build_state_conflict")
    idle = [s for s in SLOTS.values() if s["state"] == "idle"]
    if not idle:
        return error(409, "no_free_slot")
    slot = idle[0]
    slot.update(state="assigned", build_id=build_id, generation=slot["generation"] + 1, updated_at=now())
    build.update(status="testing", slot_no=slot["slot_no"])
    return {"slot_no": slot["slot_no"], "slot_identity": slot["slot_identity"], "generation": slot["generation"]}


@app.post("/v1/builds/{build_id}/publish")
async def publish(build_id: str, request: Request):
    body = await request.json()
    build = BUILDS.get(build_id)
    if build is None or build["status"] != "testing":
        return error(409, "build_state_conflict")
    manifest = body["manifest"]
    if hashlib.sha256(canonical_json(manifest)).hexdigest() != body["manifest_sha256"] or any(
            manifest[k] != build[k] for k in ("build_id", "projection", "wall_scope", "walls", "region")):
        return error(422, "manifest_mismatch")
    replaced = None
    for other in BUILDS.values():
        if (other["projection"], other["wall_scope"], other["status"]) == (build["projection"], build["wall_scope"], "live"):
            other["status"] = "previous"
            if other["slot_no"]:
                SLOTS[other["slot_no"]]["state"] = "draining"
            replaced = {"build_id": other["build_id"], "slot_no": other["slot_no"]}
    build.update(status="live", manifest_sha256=body["manifest_sha256"], published_at=manifest["built_at"],
                 live_at=now(), as_of=manifest["time_pair"]["as_of"], items_outside_view=manifest["items_outside_view"],
                 synthetic=manifest["synthetic"], resident=manifest["resident"], manifest=manifest)
    REQUESTS[build["request_id"]].update(status="done", finished_at=now())
    return {"build": {k: v for k, v in build.items() if k != "manifest"}, "replaced": replaced,
            "audit_ref": "evt_" + secrets.token_hex(16)}


@app.post("/v1/builds/{build_id}/fail")
async def fail(build_id: str, request: Request):
    body = await request.json()
    build = BUILDS.get(build_id)
    if build is None:
        return error(404, "not_found")
    if build["status"] in ("live", "previous", "retired"):
        return error(409, "build_state_conflict")
    build.update(status="failed", failure_code=body["failure_code"])
    if build["slot_no"]:
        SLOTS[build["slot_no"]]["state"] = "draining"
    REQUESTS[build["request_id"]].update(status="failed", finished_at=now())
    return {"build": build, "slot_no": build["slot_no"]}


@app.post("/v1/slots/{slot_no}/release")
async def release(slot_no: int):
    slot = SLOTS[slot_no]
    if slot["state"] != "draining":
        return error(409, "slot_state_conflict")
    for build in BUILDS.values():
        if build["slot_no"] == slot_no and build["status"] != "live":
            build["slot_no"] = None
    slot.update(state="idle", build_id=None, generation=slot["generation"] + 1)
    return {"slot_no": slot_no, "generation": slot["generation"]}


@app.post("/v1/builds/{build_id}/retire")
async def retire(build_id: str):
    build = BUILDS[build_id]
    if build["status"] == "live":
        return error(409, "build_is_live")
    if build["slot_no"]:
        return error(409, "slot_state_conflict")
    build["retired_at"] = now()
    if build["status"] != "failed":
        build["status"] = "retired"
    return build


@app.get("/v1/builds")
async def builds(request: Request):
    statuses = request.query_params.getlist("status")
    items = [{k: v for k, v in b.items() if k != "manifest"} for b in BUILDS.values()
             if not statuses or b["status"] in statuses]
    return {"items": items, "next_cursor": None}


@app.get("/v1/slots")
async def slots():
    return {"items": list(SLOTS.values()), "next_cursor": None}


# ------------------------------------------------------------------------ session

def _sign(kind: str, projection: str, wall_scope: str, **extra) -> dict:
    iat = int(time.time())
    sid = "ses_" + secrets.token_hex(16)
    claims = {"aud": ["ontop-slot"], "sid": sid, "kind": kind, "sub": "service:projection-builder",
              "sub_type": "service", "roles": [], "agent": None, "projection": projection, "contract": projection,
              "holder": None, "wall_scope": wall_scope, "region": POLICY["wall_scopes"][wall_scope]["region"],
              "purpose": "build_verification", "run": None, "cnv": None, "trn": None, "qh": None,
              "tp": {"mode": "latest"}, "pdi": "pdi-fake",
              "flags": {"steward": False, "oversight": False, "aggregate_only": False,
                        "all_walls_basis": None, "approval_id": None, "all_walls_exp": None},
              "iat": iat, "nbf": iat, "exp": iat + (900 if kind == "build_test" else 600)}
    claims.update(extra)
    return {"session_token": sign_session_token(claims), "session": {"sid": sid, "kind": kind}, "audit_ref": None}


@app.post("/v1/build-test-sessions", status_code=201)
async def build_test_session(request: Request):
    body = await request.json()
    return _sign("build_test", body["projection"], body["wall_scope"])


@app.post("/_test/agent-session", status_code=201)
async def agent_session(request: Request):
    body = await request.json()
    return _sign("agent", "risk", body["wall_scope"], aud=["query-api", "ontop-slot"], sub="person:p-itest",
                 sub_type="person", roles=["risk_analyst"], agent="risk", holder="agent-risk-m001",
                 purpose="risk_oversight")


@app.post("/v1/sessions/{sid}/close")
async def close(sid: str):
    return {"sid": sid, "state": "closed"}


# ------------------------------------------------------------------------ opa

@app.post("/v1/data/ifp/build")
async def opa_build(request: Request):
    data = (await request.json())["input"]
    deny = []
    if data["request"]["wall_scope"] not in POLICY["wall_scopes"]:
        deny.append("unknown_scope")
    if data["state"].get("free_slots", 0) < 1:
        deny.append("no_free_slot")
    return {"decision_id": "dec-" + secrets.token_hex(8), "result": {"allow": not deny, "deny": deny}}


# ------------------------------------------------------------------------ embedding

@app.post("/embed")
async def embed(request: Request):
    body = await request.json()
    inputs = body.get("inputs")
    if not isinstance(inputs, list) or not inputs or any(not isinstance(t, str) or not t for t in inputs):
        return Response("inputs cannot be empty", 400)
    if len(inputs) > 32:
        return Response("batch size too large", 422)
    EMBED_CALLS.append(len(inputs))
    out = []
    for text in inputs:
        raw = hashlib.sha256(text.encode()).digest() * 12
        vector = [(b - 127.5) for b in raw[:384]]
        norm = math.sqrt(sum(x * x for x in vector))
        out.append([x / norm for x in vector])
    return out


@app.get("/health")
async def health():
    return Response(status_code=200)


@app.get("/info")
async def info():
    return {"model_id": "/models/embedding/bge-small-en-v1.5", "max_input_length": 512, "max_client_batch_size": 32}


@app.get("/healthz")
async def healthz():
    return {"status": "ok"}


@app.get("/_embed_calls")
async def embed_calls():
    return EMBED_CALLS


# ------------------------------------------------------------------------ catalog (stub)

@app.api_route("/v1/{path:path}", methods=["GET", "PUT", "POST"])
async def catalog_stub(path: str):
    return error(501, "not_implemented")


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000, log_level="warning")
