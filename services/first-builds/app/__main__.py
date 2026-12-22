"""first-builds: asks the real builder, through the real queue, for the standing builds of the cell.
Run with: python -m app. Contract: docs/contracts/api/jobs.md, section 5.

1. Read `standing_builds` of generated/policy/data.json; for each, wall scope <cell>-<scope> and
   the projection of the agent's contract.
2. POST /v1/build-requests on the registry, reason first_start, only_if_no_live_build with the
   84-hour rebuild threshold. A 503 or no answer is tried again (1 s, doubling to 10 s) inside
   the time limit.
3. Poll GET /v1/build-requests/{id} until every request is done, failed or refused, or the time
   limit has passed.
4. Write the status file after step 2 and after every change (temporary name, then rename).

It prints one plain line per build as it ends and a summary line. It always exits 0: a failed
build must not stop the start. Only wrong settings stop it with another code.
"""

from __future__ import annotations

import asyncio
import sys
import time

from ifp_common import clock
from ifp_common.errors import IfpError
from ifp_common.http import ServiceClient
from ifp_common.logging import log_event, setup_logging, where
from ifp_common.release import load_release

from app.config import load_settings
from app.status import Status, standing_builds, write_status

REBUILD_IF_OLDER_THAN_SECONDS = 302400  # 84 hours: half of the contracts' max_build_age_hours
POLICY_DATA = "/app/generated/policy/data.json"
WAIT_START, WAIT_MAX = 1.0, 10.0


class Gone(Exception):
    """The registry cannot be reached, or answered 503."""


class Job:
    def __init__(self, settings, registry, *, sleep=asyncio.sleep, monotonic=time.monotonic, out=print,
                 policy_path: str = POLICY_DATA):
        self.settings = settings
        self.registry = registry
        self.sleep = sleep
        self.monotonic = monotonic
        self.out = out
        self.status = Status(settings.ifp_cell, standing_builds(settings.ifp_cell, policy_path))
        self.deadline = monotonic() + settings.first_builds_timeout_seconds

    def left(self) -> float:
        return self.deadline - self.monotonic()

    def save(self) -> None:
        try:
            write_status(self.settings.first_builds_status_file, self.status.document())
        except OSError as exc:
            log_event("status_not_written", "error", exception=type(exc).__name__)

    async def call(self, method: str, path: str, body=None):
        """One registry call; Gone when it cannot be reached or answers 503."""
        try:
            response = await self.registry.request(method, path, json=body)
        except IfpError:
            raise Gone() from None
        if response.status_code == 503 or response.status_code >= 500:
            raise Gone()
        return response

    async def patiently(self, method: str, path: str, body=None):
        """A call tried again while the registry is away, inside the time limit. None: never answered."""
        delay = WAIT_START
        while True:
            try:
                return await self.call(method, path, body)
            except Gone:
                if self.left() <= 0:
                    return None
                log_event("registry_waiting", "warning", path=path.split("/")[2] if path.count("/") > 1 else path)
                await self.sleep(min(delay, max(self.left(), 0)))
                delay = min(delay * 2, WAIT_MAX)

    def ended(self, build: dict, state: str, code: str | None, line: str) -> None:
        build["state"], build["failure_code"] = state, code
        self.out(f"{build['agent']} {build['scope']} ({build['wall_scope']}): {line}", flush=True)
        log_event("build_ended", ids={"wall_scope": build["wall_scope"]}, projection=build["projection"],
                  state=state, failure_code=code)
        self.save()

    def follow(self, build: dict, answer: dict, *, first: bool = False) -> bool:
        """Take the state of a request answer. True: the build has ended."""
        status = answer.get("status")
        if status == "done":
            self.ended(build, "live", None, "already live" if first and answer.get("existing") else "live")
            return True
        if status in ("failed", "refused"):
            code = answer.get("failure_code") or answer.get("refusal_code") or status
            self.ended(build, "failed", code, f"failed: {code}")
            return True
        return False

    async def run(self) -> None:
        self.save()
        open_requests = {}
        for build in self.status.builds:
            body = {"projection": build["projection"], "wall_scope": build["wall_scope"], "kind": "standing",
                    "time_mode": "latest", "as_of": None, "known_at": None, "requested_by": "service:first-builds",
                    "reason": "first_start", "only_if_no_live_build": True,
                    "rebuild_if_older_than_seconds": REBUILD_IF_OLDER_THAN_SECONDS}
            response = await self.patiently("POST", "/v1/build-requests", body)
            if response is None:
                continue  # the registry never answered: pending, timed out
            if response.status_code not in (200, 201):
                code = _code(response) or f"http_{response.status_code}"
                self.ended(build, "failed", code, f"failed: {code}")
                continue
            answer = response.json()
            if not self.follow(build, answer, first=True):
                open_requests[answer["request_id"]] = build
        self.save()
        while open_requests and self.left() > 0:
            await self.sleep(min(self.settings.first_builds_poll_seconds, max(self.left(), 0)))
            for request_id, build in list(open_requests.items()):
                response = await self.patiently("GET", f"/v1/build-requests/{request_id}")
                if response is None or response.status_code != 200:
                    continue
                if self.follow(build, response.json()):
                    del open_requests[request_id]
        for build in self.status.builds:
            if build["state"] == "pending":
                self.status.timed_out = True
                self.out(f"{build['agent']} {build['scope']} ({build['wall_scope']}): timed out "
                         f"(still building; it goes live later without any action)", flush=True)
        self.status.finish()
        self.save()
        summary = self.status.summary()
        failed = [f"{b['agent']} {b['scope']} ({b['failure_code']})" for b in self.status.builds if b["state"] == "failed"]
        line = f"first builds: {summary['live']} of {summary['total']} live"
        if failed:
            line += "; failed: " + ", ".join(failed)
        if summary["pending"]:
            line += f"; still building: {summary['pending']}"
        self.out(line, flush=True)
        log_event("first_builds_done", **summary, timed_out=self.status.timed_out)


def _code(response) -> str | None:
    try:
        return response.json()["error"]["code"]
    except Exception:
        return None


async def _main(settings) -> None:
    registry = ServiceClient("registry-api", settings.registry_url)
    try:
        await Job(settings, registry).run()
    finally:
        await registry.aclose()


def main() -> int:
    settings = load_settings()
    setup_logging()
    try:
        release = load_release()
        # No route to audit-service: the release is logged here instead (generated-layout.md, 7.1).
        log_event("release_loaded", release=release["release"])
    except (OSError, ValueError):
        log_event("release_unreadable", "error")
    try:
        asyncio.run(_main(settings))
    except Exception as exc:  # always exit 0: welcome reports what is missing
        log_event("first_builds_error", "error", exception=type(exc).__name__, at=where(exc))
    return 0


if __name__ == "__main__":
    sys.exit(main())
