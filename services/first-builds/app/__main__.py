"""first-builds: queue the standing builds and wait for them. Run with: python -m app

docs/contracts/api/jobs.md, section 5. The job ALWAYS exits with code 0 once it has started
(a failed build must not stop the start); only wrong settings stop it with another code.
"""

import asyncio
import sys

from ifp_common import clock
from ifp_common.errors import IfpError
from ifp_common.http import service_client
from ifp_common.logging import log_event, setup_logging, where

from app.config import load_settings
from app.status import make_status, standing_builds, write_status

REBUILD_IF_OLDER_THAN_SECONDS = 302400  # 84 hours, half of max_build_age_hours


def _state_of(request: dict) -> tuple[str, str | None]:
    status = request.get("status")
    if status == "done":
        return "live", None
    if status == "failed":
        return "failed", request.get("failure_code")
    if status == "refused":
        return "failed", request.get("refusal_code")
    return "pending", None


async def run(settings) -> None:
    started_at = clock.ts(clock.now())
    loop = asyncio.get_running_loop()
    deadline = loop.time() + settings.first_builds_timeout_seconds
    builds = standing_builds(settings.ifp_cell)
    path = settings.first_builds_status_file

    def save(complete: bool = False, timed_out: bool = False) -> None:
        try:
            write_status(path, make_status(settings.ifp_cell, started_at, builds, complete, timed_out))
        except OSError as exc:
            log_event("status_not_written", "error", exception=type(exc).__name__)

    save()
    registry = service_client("registry-api", settings.registry_url)
    try:
        for build in builds:
            pause = 1
            while loop.time() < deadline:
                try:
                    response = await registry.request("POST", "/v1/build-requests", json={
                        "projection": build["projection"], "wall_scope": build["wall_scope"], "kind": "standing",
                        "time_mode": "latest", "as_of": None, "known_at": None,
                        "requested_by": "service:first-builds", "reason": "first_start",
                        "only_if_no_live_build": True,
                        "rebuild_if_older_than_seconds": REBUILD_IF_OLDER_THAN_SECONDS})
                    if response.status_code in (200, 201):
                        request = response.json()
                        build["request_id"] = request["request_id"]
                        build["state"], build["failure_code"] = _state_of(request)
                        break
                    if response.status_code < 500 or response.status_code == 501:
                        # A refusal, or a registry that does not have the route (501 of a
                        # skeleton stub): asking again would get the same answer.
                        code = "not_implemented" if response.status_code == 501 else "request_refused"
                        build["state"], build["failure_code"] = "failed", code
                        log_event("request_refused", "error", wall_scope=build["wall_scope"],
                                  status=response.status_code)
                        break
                except IfpError:
                    pass
                await asyncio.sleep(pause)
                pause = min(pause * 2, 10)
        save()
        log_event("standing_builds_queued", queued=sum(1 for b in builds if "request_id" in b))
        while loop.time() < deadline and any(b["state"] == "pending" and "request_id" in b for b in builds):
            await asyncio.sleep(settings.first_builds_poll_seconds)
            changed = False
            for build in builds:
                if build["state"] != "pending" or "request_id" not in build:
                    continue
                try:
                    response = await registry.request("GET", f"/v1/build-requests/{build['request_id']}")
                except IfpError:
                    continue
                if response.status_code == 200:
                    state = _state_of(response.json())
                    if state != (build["state"], build["failure_code"]):
                        build["state"], build["failure_code"] = state
                        changed = True
                        log_event("build_state", wall_scope=build["wall_scope"], projection=build["projection"],
                                  state=state[0], code=state[1])
            if changed:
                save()
    finally:
        await registry.aclose()
    timed_out = any(b["state"] == "pending" for b in builds)
    save(complete=True, timed_out=timed_out)
    log_event("status_written", timed_out=timed_out,
              live=sum(1 for b in builds if b["state"] == "live"),
              failed=sum(1 for b in builds if b["state"] == "failed"))


def main() -> int:
    settings = load_settings()
    setup_logging()
    try:
        asyncio.run(run(settings))
    except Exception as exc:  # always exit 0: the welcome job reports what is missing
        log_event("first_builds_error", "error", exception=type(exc).__name__, at=where(exc))
    return 0


if __name__ == "__main__":
    sys.exit(main())
