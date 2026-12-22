"""The status file of first-builds (volume <cell>-status, read by the welcome job).

Layout: docs/contracts/api/jobs.md, section 5.

    {
      "version": 1, "cell": "eu",
      "started_at": "2026-12-21T08:20:04Z", "finished_at": "2026-12-21T08:23:41Z",
      "complete": true, "timed_out": false,
      "builds": [
        {"agent": "research", "projection": "research", "scope": "public", "wall_scope": "eu-public",
         "state": "live", "failure_code": null},
        ...
      ],
      "summary": {"total": 8, "live": 7, "failed": 1, "pending": 0}
    }

States: "live" (request done), "failed" (request failed or refused), "pending" (queued or
building when the file was written). The file holds agent, scope, state and a code per build,
nothing else. It is written to a temporary name and renamed, so it is complete JSON at every
moment.
"""

from __future__ import annotations

import json
import os

from ifp_common import clock

BUILD_KEYS = ("agent", "projection", "scope", "wall_scope", "state", "failure_code")


def standing_builds(cell: str, policy_path: str) -> list[dict]:
    """The standing builds of the cell from the policy data: agent, projection of the agent's
    contract, scope slug, wall scope id <cell>-<slug>; every one pending."""
    with open(policy_path, encoding="utf-8") as handle:
        data = json.load(handle).get("ifp", {})
    out = []
    for entry in data.get("standing_builds", []):
        agent, slug = entry["agent"], entry["scope"]
        projection = data.get("contracts", {}).get(agent, {}).get("projection", agent)
        out.append({"agent": agent, "projection": projection, "scope": slug, "wall_scope": f"{cell}-{slug}",
                    "state": "pending", "failure_code": None})
    return out


class Status:
    def __init__(self, cell: str, builds: list[dict]):
        self.cell = cell
        self.builds = builds
        self.started_at = clock.ts(clock.now())
        self.finished_at = None
        self.complete = False
        self.timed_out = False

    def summary(self) -> dict:
        states = [b["state"] for b in self.builds]
        return {"total": len(states), "live": states.count("live"), "failed": states.count("failed"),
                "pending": states.count("pending")}

    def finish(self) -> None:
        self.finished_at = clock.ts(clock.now())
        self.complete = True

    def document(self) -> dict:
        return {
            "version": 1,
            "cell": self.cell,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "complete": self.complete,
            "timed_out": self.timed_out,
            "builds": [{key: b.get(key) for key in BUILD_KEYS} for b in self.builds],
            "summary": self.summary(),
        }


def write_status(path: str, status: dict) -> None:
    """Write to a temporary name in the same folder, then rename: always complete JSON."""
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(status, handle, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.chmod(temporary, 0o644)
    os.replace(temporary, path)
