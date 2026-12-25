"""Which instance of the copy is the standby (drawing 07: "loads the standby instance").

Each instance writes its state to status.json in its own folder of this loader's volume
(a/status.json, b/status.json; services/neo4j-supervisor/steward/instance.py). The standby is:

    - none, if either instance is loading, or holds a complete copy it has not taken yet: the
      load waits (a second load beside a running one could leave no instance ready);
    - else the instance that serves no copy (empty, failed, no status file yet);
    - else, both ready, the one whose copy is older (the other is the active one: steward-query
      sends new queries to the newer stamp). It drains before it reloads.

Never the only ready instance while the other is not ready: that one is the standby.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import time

INSTANCES = ("a", "b")
LOAD_ID = re.compile(r"^ld_\d{8}T\d{6}Z_[0-9a-f]{8}$")


def read_status(root: str, instance: str) -> dict | None:
    try:
        with open(os.path.join(root, instance, "status.json"), "rb") as handle:
            status = json.loads(handle.read(1 << 16))
    except (OSError, ValueError):
        return None
    return status if isinstance(status, dict) else None


def pending_copy(root: str, instance: str, served: str, stale_seconds: float = 600) -> str | None:
    """A complete copy in the instance's folder newer than the one it serves (not taken yet).
    A copy left there longer than `stale_seconds` (the instance is down) is deleted instead."""
    folder = os.path.join(root, instance, "loads")
    try:
        names = sorted(n for n in os.listdir(folder) if LOAD_ID.fullmatch(n))
    except OSError:
        return None
    for name in reversed(names):
        path = os.path.join(folder, name)
        stamp = os.path.join(path, "stamp.json")
        if name > served and os.path.isfile(stamp):
            if time.time() - os.path.getmtime(stamp) > stale_seconds:
                shutil.rmtree(path, ignore_errors=True)
                continue
            return name
    return None


def _stale(status: dict, stale_seconds: float) -> bool:
    import datetime

    try:
        updated = datetime.datetime.fromisoformat(str(status.get("updated_at")).replace("Z", "+00:00"))
    except ValueError:
        return True
    return (datetime.datetime.now(datetime.timezone.utc) - updated).total_seconds() > stale_seconds


def served_id(status: dict | None) -> str:
    load = (status or {}).get("load")
    return load.get("load_id", "") if isinstance(load, dict) and isinstance(load.get("load_id"), str) else ""


def choose(root: str, stale_seconds: float = 600) -> tuple[str | None, str]:
    """(the standby, why) or (None, why the load waits)."""
    states = {i: read_status(root, i) for i in INSTANCES}
    for instance in INSTANCES:
        status = states[instance]
        if status is not None and status.get("state") == "loading":
            if not _stale(status, stale_seconds):
                return None, f"{instance}_loading"
            status["state"] = "failed"          # a load that never ended: the instance died
        if pending_copy(root, instance, served_id(status), stale_seconds) is not None:
            return None, f"{instance}_copy_pending"
    ready = {i for i in INSTANCES if (states[i] or {}).get("state") == "ready" and served_id(states[i])}
    if len(ready) < 2:
        for instance in INSTANCES:
            if instance not in ready:
                return instance, "serves_no_copy"
    older = min(INSTANCES, key=lambda i: (served_id(states[i]), i))
    return older, "older_copy"
