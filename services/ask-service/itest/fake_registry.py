"""A fake registry-api (api/registry-api.md, 5.1 and 5.2) for the compose test.

    python -m ifp_common.serve itest.fake_registry:app
"""

from fastapi import Depends, Request

from ifp_common import settings as ifp_settings
from ifp_common.app import create_app
from ifp_common.assertion import Caller
from ifp_common.deps import require_caller
from ifp_common.errors import IfpError
from ifp_common.settings import BaseSettings

from itest import world


class Settings(BaseSettings):
    pass


app = create_app(ifp_settings.load(Settings))
CELL = app.state.settings.ifp_cell


def _build(projection: str, wall_scope: str) -> dict:
    at = world.published_at()
    return {"projection": projection, "build_id": world.BUILD_ID, "wall_scope": wall_scope, "published_at": at,
            "live_at": at, "synthetic": True, "resident": True}


@app.get("/v1/live-builds")
async def live_builds(wall_scope: str, caller: Caller = Depends(require_caller("ask-service", "oversight-service"))):
    if not wall_scope.startswith(CELL + "-"):
        raise IfpError(404, "not_found", "Unknown wall scope.")
    return {"items": [_build(p, wall_scope) for p in world.LIVE.get(wall_scope, [])], "next_cursor": None}


@app.post("/v1/builds/resolve")
async def resolve(request: Request, caller: Caller = Depends(require_caller("ask-service", "query-api"))):
    body = await request.json()
    if body.get("projection") not in world.LIVE.get(body.get("wall_scope"), []) or body["time_pair"]["mode"] != "latest":
        raise IfpError(404, "no_live_build", "No live build.")
    short = _build(body["projection"], body["wall_scope"])
    build = {**short, "walls": [], "region": CELL.upper(), "kind": "standing", "time_mode": "latest",
             "as_of": "2026-12-18", "known_at": "2026-12-18T06:00:00Z", "status": "live",
             "manifest_sha256": world.MANIFEST[7:], "items_outside_view": 117, "sources_left_out": []}
    return {"build": build, "standing_restriction_notice": False, "last_restriction_change_at": None,
            "restricted_entities": None}
