"""Reads the slot's assignment file (docs/contracts/tokens.md, section 6).

The skeleton only looks at it and reports what it sees. It never starts Java.
A later branch adds: start and stop of the Ontop child, the admission checks
and the forwarding of queries.
"""

from __future__ import annotations

import json
import os
import re

FILE_NAME = "assignment.json"
_BUILD_ID = re.compile(r"^b_[0-9a-f]{32}$")

IDLE = "idle"
ASSIGNED = "assigned"
INVALID = "assignment_invalid"


def read_state(slot_dir: str | None, slot_no: int | None) -> dict:
    """What the slot is told to serve.

    Returns {"state": "idle" | "assigned" | "assignment_invalid", "generation": int | None,
    "build_id": str | None}. Never raises: a file that cannot be read or is not
    valid counts as "assignment_invalid" and the slot stays idle. The database
    password in the file is never returned.
    """
    empty = {"state": IDLE, "generation": None, "build_id": None}
    if not slot_dir:
        return empty
    path = os.path.join(slot_dir, FILE_NAME)
    try:
        with open(path, encoding="utf-8") as handle:
            document = json.load(handle)
    except FileNotFoundError:
        return empty
    except (OSError, ValueError):
        return {"state": INVALID, "generation": None, "build_id": None}

    if not isinstance(document, dict) or document.get("version") != 1:
        return {"state": INVALID, "generation": None, "build_id": None}
    generation = document.get("generation")
    if not isinstance(generation, int) or isinstance(generation, bool) or generation < 0:
        return {"state": INVALID, "generation": None, "build_id": None}
    if slot_no is not None and document.get("slot_no") != slot_no:
        return {"state": INVALID, "generation": generation, "build_id": None}

    state = document.get("state")
    if state == IDLE:
        return {"state": IDLE, "generation": generation, "build_id": None}
    if state == ASSIGNED:
        build_id = document.get("build_id")
        if not isinstance(build_id, str) or not _BUILD_ID.match(build_id):
            return {"state": INVALID, "generation": generation, "build_id": None}
        return {"state": ASSIGNED, "generation": generation, "build_id": build_id}
    return {"state": INVALID, "generation": generation, "build_id": None}
