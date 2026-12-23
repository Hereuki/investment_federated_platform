"""Read what first-builds wrote about a cell's standing builds.

The file (volume <cell>-status, written by first-builds-<cell>; docs/contracts/api/jobs.md,
section 5):

    {"version": 1, "cell": "eu", "started_at": "...", "finished_at": "...", "complete": true,
     "timed_out": false,
     "builds": [{"agent": "research", "projection": "research", "scope": "public",
                 "wall_scope": "eu-public", "state": "live", "failure_code": null}, ...],
     "summary": {"total": 8, "live": 8, "failed": 0, "pending": 0}}

States: "live", "failed", "pending". The file holds names of agents and scopes only. This
reader is strict about what it prints and tolerant otherwise: a missing or odd file gives
"unknown" for the cell, never a crash.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

MAX_FILE_BYTES = 64 * 1024
_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")  # only such names are printed
_CODE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")  # a failure code; anything else is not repeated
STATES = ("live", "failed", "pending")


@dataclass(frozen=True)
class CellBuilds:
    cell: str
    known: bool  # False: the status file is missing or not as expected
    total: int = 0
    live: int = 0
    failed: tuple[str, ...] = ()  # "agent scope"
    pending: tuple[str, ...] = ()  # "agent scope"
    failure_reasons: tuple[str, ...] = ()  # "agent scope: failure_code", for the log line


def read_builds(cell: str, path: str) -> CellBuilds:
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_FILE_BYTES + 1)
        if len(raw) > MAX_FILE_BYTES:
            return CellBuilds(cell, False)
        data = json.loads(raw.decode("utf-8"))
        builds = data["builds"]
        if not isinstance(builds, list):
            return CellBuilds(cell, False)
        live, failed, pending, reasons = 0, [], [], []
        for build in builds:
            state = build["state"]
            agent, scope = str(build["agent"]), str(build["scope"])
            if state not in STATES or not _NAME.match(agent) or not _NAME.match(scope):
                return CellBuilds(cell, False)
            if state == "live":
                live += 1
            elif state == "failed":
                failed.append(f"{agent} {scope}")
                code = build.get("failure_code")
                reasons.append(f"{agent} {scope}: " + (code if isinstance(code, str) and _CODE.match(code) else "unknown"))
            else:
                pending.append(f"{agent} {scope}")
        return CellBuilds(cell, True, len(builds), live, tuple(failed), tuple(pending), tuple(reasons))
    except Exception:
        return CellBuilds(cell, False)
