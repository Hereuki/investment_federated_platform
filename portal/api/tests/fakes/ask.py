"""A stand-in of ask-service for the portal's Compose test (api/ask-service.md, sections 4 and 5).

Credentials are checked as the contract says: a service assertion from `portal` only, and the
person's exchanged Keycloak token (keys fetched from session-service). Contexts and sessions are
asked from session-service (the fake beside this one). Every turn gets the same recorded answer
of the stub model: three synthetic factor-exposure facts of mandate M-EU-001. Turns live in
memory; only their owner can read them (404 for anyone else).

    python -m ifp_common.serve fakes.ask:app
"""

import asyncio
import json
import os
import re

from fastapi import Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict

from ifp_common.app import create_app
from ifp_common.assertion import Caller
from ifp_common.clock import now, ts
from ifp_common.deps import require_caller
from ifp_common.errors import IfpError
from ifp_common.http import service_client
from ifp_common.ids import new_id

from fakes.common import KeycloakKeys, bearer, check_person, settings_from_env

CELL = os.environ.get("IFP_CELL", "eu")
SESSION_URL = os.environ.get("SESSION_URL", "http://session-service-eu:8000")
STEP_SECONDS = float(os.environ.get("FAKE_STEP_SECONDS", "0.3"))
AGENTS = {
    "risk": ("Risk agent", "Holdings, factor exposures, benchmarks and macro links of a mandate."),
    "client": ("Client agent", "Mandates, clients and their reporting."),
    "research": ("Research agent", "Issuers, sectors, people, ESG and supply chains."),
    "trading": ("Trading agent", "Orders, executions and positions."),
    "ops": ("Ops agent", "Settlement and reconciliation."),
}
MODEL_ROUTE = {"route": "local", "engine": "stub", "rule": "walled-or-resident", "hosted_configured": False}
BUILT_AT = "2026-12-21T08:40:58Z"


async def _local_model() -> bool:
    return True


app = create_app(settings_from_env(), ready_checks={"local_model": _local_model}, informational=frozenset({"local_model"}))
session_service = service_client("session-service", SESSION_URL)
turns: dict[str, dict] = {}


async def _jwks() -> dict:
    response = session_service.pass_on(await session_service.request("GET", "/v1/keycloak/jwks"))
    return response.json()


keys = KeycloakKeys(_jwks)
portal_only = require_caller("portal")


async def _contexts(request: Request) -> list[dict]:
    response = await session_service.request("GET", "/v1/contexts", bearer=bearer(request))
    return session_service.pass_on(response).json()["items"]


def _context_item(item: dict) -> dict:
    walls = [{"id": w, "kind": "mandate", "label": f"Mandate {w}"} for w in item["walls"]]
    return {
        "context_id": item["context_id"],
        "label": item["label"],
        "region": item["region"],
        "barrier": "mandate" if walls else "none",
        "walls": walls,
        "agents": [
            {"agent": a, "display_name": AGENTS[a][0], "description": AGENTS[a][1], "default": i == 0,
             "view": {"state": "live", "built_at": BUILT_AT, "max_age_hours": 168}, "model_route": MODEL_ROUTE}
            for i, a in enumerate(item["agents"])
        ],
        "automatic_model_routes": ["local"],
        "cross_region": [],
    }


@app.get("/v1/contexts")
async def contexts(request: Request, caller: Caller = Depends(portal_only)):
    await check_person(request, keys, CELL)
    return {"items": [_context_item(i) for i in await _contexts(request)], "next_cursor": None}


class NewTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str
    context_id: str
    conversation_id: str | None
    agent: str
    time: dict
    shown_model_routes: list[str]
    build_if_missing: bool
    cross_region: dict | None


def _facts(envelope_id: str) -> list[dict]:
    rows = [("MOMENTUM", "Momentum", "-0.25", "-0.31", "-0.06"),
            ("VALUE", "Value", "0.39", "0.42", "0.03"),
            ("SIZE", "Size", "0.18", "0.17", "-0.01")]
    out = []
    for n, (code, name, before, after, change) in enumerate(rows, start=1):
        out.append({
            "fact_id": f"{envelope_id}:{n}",
            "statement": f"The exposure of the M-EU-001 portfolio to the {name} factor moved from {before} "
                         f"on 11 Dec 2026 to {after} on 18 Dec 2026 ({change}).",
            "subject": {"class": "ifp:FactorExposure", "id": f"FEX-PRT-EU-M001-FAC-{code}",
                        "label": f"PRT-EU-M001 / {name}"},
            "values": {"portfolio": "PRT-EU-M001", "factor": f"FAC-{code}", "exposure_before": before,
                       "exposure_after": after, "change": change},
            "provenance": {"data_product": "derived.factor_exposures", "owner": "risk-data",
                           "valid_from": "2026-12-18", "valid_to": None, "known_at": "2026-12-18T18:00:00Z",
                           "quality_score": "1.000", "freshness_ok": True, "synthetic": True},
            "live": False,
        })
    return out


def _answer(turn: dict) -> dict:
    envelope_id = new_id("env")
    op_ref = new_id("evt")
    versions = {"contract": "1.0.0", "ontology": "1.0.0", "mapping": "sha256:" + "a" * 64,
                "policy": "sha256:" + "b" * 64, "release": "sha256:" + "c" * 64}
    envelope = {
        "envelope_id": envelope_id, "kind": "rest", "cell": CELL, "region": "EU", "signer": "query-api",
        "issued_at": ts(now()), "session_id": turn["session_id"], "run_id": turn["run_id"], "audit_ref": op_ref,
        "operation": {"contract": "risk", "name": "portfolio_factor_exposure_changes",
                      "template_version": "1.0.0", "surface": "rest"},
        "build": {"build_id": "b_" + "2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e", "manifest_ref": "sha256:" + "1" * 64,
                  "projection": "risk", "wall_scope": turn["context"]["context_id"], "synthetic": True,
                  "resident": True, "built_at": BUILT_AT},
        "time_pair": {"mode": "latest", "as_of": "2026-12-18", "known_at": "2026-12-18T18:00:00Z"},
        "versions": versions, "facts": _facts(envelope_id),
        "withheld": {"items_outside_view": 117, "standing_restriction_notice": False},
        "truncated": False, "origin": None,
    }
    text = ("In the week to 18 Dec 2026 the largest move in mandate M-EU-001 was Momentum, down 0.06 to "
            "-0.31 [1]. Value rose 0.03 to 0.42 [2]. Size barely moved, down 0.01 to 0.17 [3].")
    citations = [{"marker": n, "fact_id": f"{envelope_id}:{n}", "verified": True} for n in (1, 2, 3)]
    receipt = {
        "audit_ref": new_id("evt"), "evidence_state": "verified", "dropped_items": 0,
        "model": {"route": "local", "engine": "stub", "name": "stub-model", "ran_in": "EU cell", "plan_mode": "guided"},
        "operations": [{"contract": "risk", "name": "portfolio_factor_exposure_changes", "template_version": "1.0.0",
                        "surface": "rest", "audit_ref": op_ref}],
        "builds": [{"build_id": envelope["build"]["build_id"], "built_at": BUILT_AT, "age_seconds": 2073,
                    "max_age_seconds": 604800}],
        "versions": versions, "cross_region": None,
    }
    withheld = {"items_outside_view": 117, "standing_restriction_notice": False, "sources_left_out": []}
    return {"envelope": envelope, "text": text, "citations": citations, "receipt": receipt, "withheld": withheld}


def _events(turn: dict) -> list[tuple[str, dict]]:
    ctx, answer = turn["context"], turn["answer"]
    steps = [
        ("status", {"code": "checking_access", "detail": None}),
        ("route", dict(turn["route"])),
        ("status", {"code": "access_confirmed", "detail": {"context_id": ctx["context_id"], "label": ctx["label"]}}),
        ("status", {"code": "reading_view", "detail": {"built_at": BUILT_AT}}),
        ("status", {"code": "calling_operation", "detail": {"operation": "portfolio_factor_exposure_changes",
                                                            "summary": "Changes of the factor exposures of one portfolio."}}),
        ("status", {"code": "writing_answer", "detail": {"route": "local"}}),
        ("status", {"code": "filing_answer", "detail": None}),
        ("evidence", {"verified": True, "envelope": answer["envelope"]}),
        ("text", {"text": answer["text"]}),
        *[("citation", c) for c in answer["citations"]],
        ("withheld", answer["withheld"]),
        ("receipt", answer["receipt"]),
        ("done", {"status": "answered", "receipt_ref": answer["receipt"]["audit_ref"], "evidence_state": "verified"}),
    ]
    return [(kind, {"turn_id": turn["turn_id"], "seq": n, "at": ts(now()), **data})
            for n, (kind, data) in enumerate(steps, start=1)]


@app.post("/v1/turns", status_code=201)
async def create_turn(body: NewTurn, request: Request, caller: Caller = Depends(portal_only)):
    claims = await check_person(request, keys, CELL)
    if body.conversation_id is not None or body.cross_region is not None or body.time.get("mode") != "latest":
        raise IfpError(501, "not_implemented", "Follow-ups, fixed time pairs and cross-region totals are not in the fake.")
    item = next((i for i in await _contexts(request) if i["context_id"] == body.context_id), None)
    if item is None:
        raise IfpError(403, "not_entitled", "You do not hold this working context.")
    if body.agent != "automatic" and body.agent not in item["agents"]:
        raise IfpError(403, "policy_denied", "Your role may not use this agent here.")
    agent = item["agents"][0] if body.agent == "automatic" else body.agent
    if "local" not in body.shown_model_routes:
        raise IfpError(409, "model_route_not_shown", "The model route was not shown before sending.")
    turn_id, conversation_id, run_id = new_id("trn"), new_id("cnv"), new_id("run")
    opened = session_service.pass_on(await session_service.request(
        "POST", "/v1/sessions", bearer=bearer(request),
        json={"context_id": body.context_id, "agent": agent, "time_pair": body.time,
              "conversation_id": conversation_id, "turn_id": turn_id, "run_id": run_id,
              "question_hash": "q" * 43}))
    route = {"agent": agent, "display_name": AGENTS[agent][0],
             "routed": "automatic" if body.agent == "automatic" else "chosen",
             "reason_code": "rule" if body.agent == "automatic" else "chosen",
             "alternatives": [{"agent": a, "display_name": AGENTS[a][0]} for a in item["agents"] if a != agent],
             "model_route": MODEL_ROUTE}
    context = {"context_id": item["context_id"], "label": item["label"], "region": item["region"]}
    turn = {"turn_id": turn_id, "conversation_id": conversation_id, "seq": 1, "status": "running",
            "context": context, "route": route, "time": body.time, "owner": claims["sub"],
            "question": body.question.strip(), "session_id": opened.json()["session"]["sid"], "run_id": run_id,
            "created_at": ts(now())}
    turn["answer"] = _answer(turn)
    turn["events"] = _events(turn)
    turns[turn_id] = turn
    return {k: turn[k] for k in ("turn_id", "conversation_id", "seq", "status", "context", "route", "time")}


def _owned(turn_id: str, claims: dict) -> dict:
    turn = turns.get(turn_id)
    if turn is None or turn["owner"] != claims["sub"]:
        raise IfpError(404, "not_found", "There is no such turn.")
    return turn


def _after(request: Request) -> int:
    for value in (request.headers.get("Last-Event-ID"), request.query_params.get("after")):
        if value and re.fullmatch(r"\d{1,9}", value):
            return int(value)
    return 0


@app.get("/v1/turns/{turn_id}/events")
async def turn_events(turn_id: str, request: Request, caller: Caller = Depends(portal_only)):
    turn = _owned(turn_id, await check_person(request, keys, CELL))
    after = _after(request)

    async def stream():
        yield b"retry: 2000\n\n"
        for kind, data in turn["events"]:
            if data["seq"] <= after:
                continue
            if kind in ("status", "route"):
                await asyncio.sleep(STEP_SECONDS)
            line = json.dumps(data, separators=(",", ":"))
            yield f"id: {data['seq']}\nevent: {kind}\ndata: {line}\n\n".encode()
        turn["status"], turn["finished_at"] = "answered", turn.get("finished_at") or ts(now())

    return StreamingResponse(stream(), media_type="text/event-stream; charset=utf-8",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@app.get("/v1/turns/{turn_id}")
async def read_turn(turn_id: str, request: Request, caller: Caller = Depends(portal_only)):
    turn = _owned(turn_id, await check_person(request, keys, CELL))
    answered = turn["status"] == "answered"
    answer = turn["answer"]
    return {
        **{k: turn[k] for k in ("turn_id", "conversation_id", "seq", "status", "context", "time")},
        "route": {**turn["route"], "alternatives": []} if answered else turn["route"],
        "content_state": "shown" if answered else "pending",
        "question": turn["question"] if answered else None,
        "answer": {"text": answer["text"], "citations": answer["citations"]} if answered else None,
        "evidence": [{"verified": True, "envelope": answer["envelope"]}] if answered else [],
        "withheld": answer["withheld"] if answered else None,
        "receipt": answer["receipt"] if answered else None,
        "refusal": None,
        "created_at": turn["created_at"],
        "finished_at": turn.get("finished_at"),
    }
