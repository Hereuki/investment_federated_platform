"""The status file of first-builds (volume <cell>-status, read by the welcome job).

Layout: docs/contracts/api/jobs.md, section 5.

    {
      "version": 1,
      "cell": "eu",
      "started_at": "2026-12-21T08:20:04Z",
      "finished_at": "2026-12-21T08:20:04Z",
      "complete": true,
      "timed_out": false,
      "builds": [
        {"agent": "research", "projection": "research", "scope": "public",
         "wall_scope": "eu-public", "state": "failed", "failure_code": "not_implemented"},
        ...
      ],
      "summary": {"total": 8, "live": 0, "failed": 8, "pending": 0}
    }

States: "live", "failed", "pending". The file holds agent, scope, state and a code per build,
nothing else.

In the skeleton nothing is built: the registry is a stub that answers every request with the
error code "not_implemented". This stub job does not call it. It writes what the real job
would write after such an answer: every standing build "failed" with the failure code
"not_implemented". The welcome banner then reads "0 of 8 live (failed: ...)".
"""

import json
import os

from ifp_common import clock

# The eight standing builds of a cell (docs/contracts/demo-world.md, section 3).
# The eight standing builds of a cell: agent and scope slug (docs/contracts/demo-world.md).
# The real job reads them from generated/policy/data.json; that file is a placeholder in the
# skeleton. The projection of each demo agent has the agent's name.
STANDING_BUILDS = (
    ("research", "public"),
    ("research", "rl01"),
    ("risk", "m001"),
    ("risk", "m002"),
    ("client", "m001"),
    ("client", "m002"),
    ("trading", "m001"),
    ("ops", "public"),
)
SKELETON_FAILURE_CODE = "not_implemented"


def skeleton_status(cell: str) -> dict:
    """The status the stub writes: every standing build "failed", code "not_implemented"."""
    now = clock.ts(clock.now())
    builds = [
        {
            "agent": agent,
            "projection": agent,
            "scope": scope,
            "wall_scope": f"{cell}-{scope}",
            "state": "failed",
            "failure_code": SKELETON_FAILURE_CODE,
        }
        for agent, scope in STANDING_BUILDS
    ]
    return {
        "version": 1,
        "cell": cell,
        "started_at": now,
        "finished_at": now,
        "complete": True,
        "timed_out": False,
        "builds": builds,
        "summary": {"total": len(builds), "live": 0, "failed": len(builds), "pending": 0},
    }


def write_status(path: str, status: dict) -> None:
    """Write to a temporary name in the same folder, then rename: always complete JSON."""
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(status, handle, indent=2)
        handle.write("\n")
    os.chmod(temporary, 0o644)
    os.replace(temporary, path)
