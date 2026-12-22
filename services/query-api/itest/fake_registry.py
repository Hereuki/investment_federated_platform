"""A fake registry-api (api/registry-api.md, 5.2 only) for compose.test.yaml: the fixture
build b_1111... is the live standing risk build of eu-m001 on slot 03; nothing else is live.

    python -m ifp_common.serve itest.fake_registry:app      (IFP_SERVICE=registry-api)
"""

import datetime

from fastapi import Depends, Request

from ifp_common import settings as ifp_settings
from ifp_common.app import create_app
from ifp_common.assertion import Caller
from ifp_common.clock import now, ts
from ifp_common.deps import require_caller
from ifp_common.errors import IfpError
from ifp_common.settings import BaseSettings

from itest.setup_fixture import BUILD_ID


class Settings(BaseSettings):
    pass


app = create_app(ifp_settings.load(Settings))
calls: list = []


@app.post("/v1/builds/resolve")
async def resolve(request: Request, caller: Caller = Depends(require_caller("query-api", "ask-service"))):
    body = await request.json()
    calls.append(body)
    if (body.get("projection"), body.get("wall_scope"), body.get("time_pair")) != ("risk", "eu-m001", {"mode": "latest"}):
        raise IfpError(404, "no_live_build", "No live build.")
    at = ts(now() - datetime.timedelta(hours=1))
    build = {"build_id": BUILD_ID, "projection": "risk", "wall_scope": "eu-m001", "walls": ["M-EU-001"],
             "region": "EU", "kind": "standing", "time_mode": "latest", "as_of": "2026-12-18",
             "known_at": "2026-12-18T06:00:00Z", "cutoff": "2026-12-18T06:00:00Z", "status": "live",
             "slot_no": 3, "slot_identity": "ontop-slot-03", "manifest_sha256": "1f" * 32, "synthetic": True,
             "resident": True, "items_outside_view": 117, "sources_left_out": [], "request_id": None,
             "created_at": at, "published_at": at, "live_at": at, "retired_at": None, "expires_at": None,
             "failure_code": None}
    return {"build": build, "standing_restriction_notice": False, "last_restriction_change_at": None,
            "restricted_entities": [] if caller.identity == "query-api" else None}


@app.get("/_calls")
async def list_calls():
    return calls
