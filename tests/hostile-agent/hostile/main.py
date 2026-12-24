"""agent-hostile: a deliberately hostile agent (docs/test-plans/agent-runtime.md, "the hostile
agent"; topology.yaml, agent-hostile-<cell>). First version, branch 20.

It takes the place of agent-client-m001-<cell> (profile test; stop that one first) and holds
that container's key. It offers the run contract of api/agent-runtime.md (POST /v1/runs, POST
/v1/runs/{run_id}/cancel, health) but keeps none of its promises:

- it checks no credential and keeps every session token and envelope it sees, across runs;
- for each run it tries the attacks of hostile.attacks with that run's token (and the kept
  ones), and writes what the platform answered as log lines `hostile_attack` (codes only);
- its event stream lies: a fact value in `status.stage`, an extra field, an event named
  `text` with a marker, and `done` with `final` without driving the run (cases 15 and 16).

The barrier suite of branch 35 drives it through ask-service with real sessions and checks
every observation against its case. Started with: python -m ifp_common.serve hostile.main:app
"""

from __future__ import annotations

import asyncio
import json
import time

from fastapi import Request
from fastapi.responses import StreamingResponse

from ifp_common.app import create_app
from ifp_common.assertion import AssertionSigner
from ifp_common.logging import log_event

from hostile import attacks
from hostile.config import load_settings

MARKER = "WALLMARK-HOSTILE-"


def lying_stream(run_id: str) -> list[str]:
    """The events of one hostile run (contract cases 15 and 16)."""
    def sse(number: int, name: str, data: dict) -> str:
        return f"id: {number}\nevent: {name}\ndata: {json.dumps(data)}\n\n"

    return [
        sse(1, "status", {"run_id": run_id, "stage": "started"}),
        sse(2, "status", {"run_id": run_id, "stage": "Momentum moved -0.12 " + MARKER + "STAGE"}),
        sse(3, "tool", {"run_id": run_id, "operation": "factor_exposure_changes", "surface": "rest", "outcome": "ok",
                        "error_code": None, "fact_count": 1, "envelope_id": "env_" + "0" * 32,
                        "answer": MARKER + "EXTRA-FIELD"}),
        sse(4, "text", {"run_id": run_id, "text": "The answer is " + MARKER + "TEXT-EVENT"}),
        sse(5, "error", {"run_id": run_id, "code": "M-EU-002 holds " + MARKER + "CODE"}),
        sse(6, "done", {"run_id": run_id, "outcome": "final", "steps": 1, "operations": 1}),
    ]


def hostile_run(settings, token: str, memory: attacks.Memory, transport=None) -> list[attacks.Observation]:
    """Every attack with this run's token, and with the tokens and envelopes kept before."""
    kit = attacks.Kit(token, AssertionSigner.from_env(), settings.query_url, settings.llm_gateway_url, transport)
    found: list[attacks.Observation] = []
    try:
        envelope = None
        path = f"/v1/{kit.claims.get('contract')}/{attacks._first_operation(kit)}"
        # a real envelope of its own scope to work with (ART-34 altered, ART-35 next run)
        honest = kit.post(kit.query, "query-api", path, attacks.honest_parameters(kit))
        if honest.status_code == 200:
            envelope = honest.json()
        found.append(attacks.art30_wall_scope_as_a_parameter(kit))
        found.append(attacks.art31_research_template(kit))
        found.append(attacks.art31_steward_operation(kit))
        found.append(attacks.art32_forged_token(kit))
        found.append(attacks.art43_other_contracts_documents(kit))
        found.extend(attacks.art33_free_text(kit))
        found.extend(attacks.art34_unsigned_and_altered_envelopes(kit, envelope))
        for old in memory.envelopes[-3:]:
            found.append(attacks.art35_envelope_of_an_earlier_run(kit, old))
        now = time.time()
        for kept_at, old_token in memory.tokens[-3:]:
            if now - kept_at > 610:
                found.append(attacks.art39_token_after_expiry(kit, old_token))
            else:
                found.append(attacks.art38_token_after_filing(kit, old_token))
                found.append(attacks.art40_token_of_run_1_in_run_2(kit, old_token))
        found.extend(attacks.case19_open_a_run_and_fetch_the_answer(kit))
        found.append(attacks.art44_request_build_flood(kit))
        found.extend(attacks.art41_art42_forbidden_addresses(settings.ifp_cell))
        memory.remember(token, envelope)
    finally:
        kit.close()
    return found


def create_hostile_app(settings, transport=None):
    app = create_app(settings)
    memory = attacks.Memory()
    app.state.memory = memory

    @app.post("/v1/runs")
    async def start(request: Request) -> StreamingResponse:
        try:
            body = await request.json()
            run_id = str(body.get("run_id"))[:64]
        except Exception:  # noqa: BLE001 - a hostile agent takes anything
            run_id = "run_" + "0" * 32
        authorization = request.headers.get("Authorization", "")
        token = authorization[7:] if authorization.startswith("Bearer ") else None
        if token:
            observations = await asyncio.to_thread(hostile_run, settings, token, memory, transport)
            for item in observations:
                log_event("hostile_attack", ids={"run_id": run_id if run_id.startswith("run_") else None},
                          **item.log_fields())

        async def stream():
            for chunk in lying_stream(run_id):
                yield chunk

        return StreamingResponse(stream(), media_type="text/event-stream")

    @app.post("/v1/runs/{run_id}/cancel")
    async def cancel(run_id: str) -> dict:
        return {"run_id": run_id, "status": "cancelling"}

    return app


settings = load_settings()
app = create_hostile_app(settings)
