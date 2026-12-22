"""The status file of first-builds (volume <cell>-status, read by the welcome job).

Layout: docs/contracts/api/jobs.md, section 5. States: "live", "failed", "pending". The file
holds agent, scope, state and a code per build, nothing else.
"""

import json
import os

from ifp_common import clock

POLICY_DATA = "/app/generated/policy/data.json"


def standing_builds(cell: str, path: str = POLICY_DATA) -> list[dict]:
    """The standing builds of generated/policy/data.json, in its order."""
    with open(path, "rb") as handle:
        data = json.loads(handle.read())["ifp"]
    builds = []
    for entry in data["standing_builds"]:
        agent, scope = entry["agent"], entry["scope"]
        builds.append({"agent": agent, "projection": data["contracts"][agent]["projection"], "scope": scope,
                       "wall_scope": f"{cell}-{scope}", "state": "pending", "failure_code": None})
    return builds


def make_status(cell: str, started_at: str, builds: list[dict], complete: bool, timed_out: bool) -> dict:
    counts = {state: sum(1 for b in builds if b["state"] == state) for state in ("live", "failed", "pending")}
    return {
        "version": 1,
        "cell": cell,
        "started_at": started_at,
        "finished_at": clock.ts(clock.now()) if complete else None,
        "complete": complete,
        "timed_out": timed_out,
        "builds": [{k: b[k] for k in ("agent", "projection", "scope", "wall_scope", "state", "failure_code")}
                   for b in builds],
        "summary": {"total": len(builds), **counts},
    }


def write_status(path: str, status: dict) -> None:
    """Write to a temporary name in the same folder, then rename: always complete JSON."""
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(status, handle, indent=2)
        handle.write("\n")
    os.chmod(temporary, 0o644)
    os.replace(temporary, path)
