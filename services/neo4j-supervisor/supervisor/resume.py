"""The resume marker of a slot (api/neo4j-supervisor.md, section 5, "A restart of the container").

After load step 7 passes, the supervisor writes `resume.json` at the top of its own data volume
(SLOT_DATA_DIR, never SLOT_DIR, which the builder writes): the six values that name what the loaded
database holds. The builder deletes export/ after step 7, so when the container is restarted (docker
restart, a host reboot, compose down then up: CPS-27) the assignment alone cannot be validated any
more. A marker equal to the assignment lets the first generation seen after a start be resumed from
the data volume (steps 5 and 6, no import); anything else stays assignment_invalid.

    {"version": 1, "generation": 5, "build_id": "b_<32 hex>", "projection": "risk",
     "wall_scope": "eu-m001", "region": "EU", "manifest_sha256": "<64 hex>"}

Written atomically (resume.json.tmp, renamed). Removed before the data volume is emptied (a new
generation, an idle or invalid assignment, a failed load) and when the :Build check fails. No
password, no data.
"""

from __future__ import annotations

import json
import os

FILE_NAME = "resume.json"
FIELDS = ("generation", "build_id", "projection", "wall_scope", "region", "manifest_sha256")
MAX_BYTES = 4096


def path(data_dir: str) -> str:
    return os.path.join(data_dir, FILE_NAME)


def record(a) -> dict:
    return {"version": 1, **{name: getattr(a, name) for name in FIELDS}}


def write(data_dir: str, a) -> None:
    temporary = path(data_dir) + ".tmp"
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(record(a), handle, sort_keys=True)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path(data_dir))


def remove(data_dir: str) -> None:
    for name in (path(data_dir), path(data_dir) + ".tmp"):
        try:
            os.remove(name)
        except FileNotFoundError:
            pass


def matches(data_dir: str, a) -> bool:
    """The marker exists and names exactly the assignment's generation, build, projection, wall
    scope, region and manifest."""
    try:
        with open(path(data_dir), "rb") as handle:
            raw = handle.read(MAX_BYTES + 1)
    except OSError:
        return False
    if len(raw) > MAX_BYTES:
        return False
    try:
        document = json.loads(raw)
    except ValueError:
        return False
    return isinstance(document, dict) and document == record(a)
