"""A fake query-api (api/query-api.md, 5.1) for the compose test: the slice operation
factor_exposure_changes of the Risk contract, answered with the planted values of
demo-world.md, 7.3, as an envelope signed with query-api's envelope key.

    python -m ifp_common.serve itest.fake_query:app      (IFP_SERVICE=query-api)
"""

import os

from fastapi import Depends, Request

from ifp_common import settings as ifp_settings
from ifp_common.app import create_app
from ifp_common.assertion import Caller
from ifp_common.clock import now, ts
from ifp_common.deps import require_caller
from ifp_common.envelope import sign_envelope
from ifp_common.errors import IfpError
from ifp_common.http import service_client
from ifp_common.ids import new_id
from ifp_common.session import SessionClaims, require_session
from ifp_common.settings import BaseSettings

from itest import world


class Settings(BaseSettings):
    pass


app = create_app(ifp_settings.load(Settings))
app.state.session_client = service_client("session-service", os.environ["SESSION_URL"])
CELL = app.state.settings.ifp_cell
calls: list = []


def _facts(envelope_id: str, portfolio: str) -> list:
    out = []
    for n, (code, before, after, change) in enumerate(world.CHANGES_M001, start=1):
        factor_name = f"Stand-in {world.FACTOR_NAMES[code]} Factor"
        out.append({
            "fact_id": f"{envelope_id}:{n}",
            "statement": f"The exposure of Portfolio {portfolio} to the factor {factor_name} changed by {change} "
                         f"over the week, from {before} to {after}.",
            "subject": {"class": "ifp:FactorExposure", "id": f"FEX-{portfolio}-FAC-{code}",
                        "label": f"Portfolio {portfolio} / {factor_name}"},
            "values": {"portfolio": portfolio, "factor": f"FAC-{code}", "factor_name": factor_name,
                       "exposure_value": after, "previous_value": before, "weekly_change": change},
            "provenance": {"data_product": "derived.factor_exposures", "owner": "risk-data",
                           "valid_from": "2026-12-18", "valid_to": None, "known_at": "2026-12-18T06:00:00Z",
                           "quality_score": "1.000", "freshness_ok": True, "synthetic": True},
            "live": False,
        })
    return out


@app.post("/v1/risk/factor_exposure_changes")
async def factor_exposure_changes(request: Request, caller: Caller = Depends(require_caller("agent-risk-*")),
                                  session: SessionClaims = Depends(require_session("query-api", check_open=True))):
    body = await request.json()
    if set(body) != {"portfolio"} or not isinstance(body["portfolio"], str):
        raise IfpError(422, "validation_failed", "A parameter is missing or unknown.")
    calls.append({"caller": caller.identity, "parameters": body, "wall_scope": session.wall_scope})
    portfolio = body["portfolio"]
    seen = portfolio == f"PRT-{CELL.upper()}-M001" and session.sees(["M-EU-001"])
    envelope_id = new_id("env")
    envelope = {
        "envelope_id": envelope_id, "kind": "graph", "cell": CELL, "region": CELL.upper(), "signer": "query-api",
        "issued_at": ts(now()), "session_id": session.sid, "run_id": session.run, "audit_ref": new_id("evt"),
        "operation": {"contract": "risk", "name": "factor_exposure_changes", "template_version": "1.0.0",
                      "surface": "rest"},
        "build": {"build_id": world.BUILD_ID, "manifest_ref": world.MANIFEST, "projection": "risk",
                  "wall_scope": session.wall_scope, "synthetic": True, "resident": True,
                  "built_at": world.published_at()},
        "time_pair": {"mode": "latest", "as_of": "2026-12-18", "known_at": "2026-12-18T06:00:00Z"},
        "versions": world.VERSIONS, "facts": _facts(envelope_id, portfolio) if seen else [],
        "withheld": {"items_outside_view": 117, "standing_restriction_notice": False},
        "truncated": False, "origin": None,
    }
    return sign_envelope(envelope)


@app.get("/_calls")
async def list_calls():
    return calls
