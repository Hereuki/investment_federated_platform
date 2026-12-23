"""The events of the run stream (api/agent-runtime.md, section 6).

Four events, built only from fixed words, names from the contract, ids and counts. There is
no free-text field. check() is applied to every event before it leaves the container, so
nothing a run process writes can reach `ask-service` unless it has exactly this shape.
"""

from __future__ import annotations

import json
import re

from ifp_common import ids

STAGES = ("started", "planning", "calling_model", "calling_operation", "handing_back", "writing_answer")
OUTCOMES = ("final", "refused", "failed", "cancelled")
SURFACES = ("rest", "mcp")
FIELDS = {
    "status": ("run_id", "stage"),
    "tool": ("run_id", "operation", "surface", "outcome", "error_code", "fact_count", "envelope_id"),
    "error": ("run_id", "code"),
    "done": ("run_id", "outcome", "steps", "operations"),
}
CODE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
KEEP_ALIVE = ": keep-alive\n\n"


def _count(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value < 1_000_000


def check(name: str, data: object, run_id: str, operations: frozenset[str] | set[str]) -> bool:
    """True if (name, data) is one of the four events, exactly, for this run."""
    if name not in FIELDS or not isinstance(data, dict) or tuple(sorted(data)) != tuple(sorted(FIELDS[name])):
        return False
    if data["run_id"] != run_id:
        return False
    if name == "status":
        return data["stage"] in STAGES
    if name == "error":
        return isinstance(data["code"], str) and CODE.fullmatch(data["code"]) is not None
    if name == "done":
        return data["outcome"] in OUTCOMES and _count(data["steps"]) and _count(data["operations"])
    # tool
    if data["operation"] not in operations or data["surface"] not in SURFACES:
        return False
    if data["outcome"] == "ok":
        return (data["error_code"] is None and _count(data["fact_count"])
                and isinstance(data["envelope_id"], str) and ids.is_id(data["envelope_id"], "env"))
    if data["outcome"] == "refused":
        return (isinstance(data["error_code"], str) and CODE.fullmatch(data["error_code"]) is not None
                and data["fact_count"] is None and data["envelope_id"] is None)
    return False


def sse(event_id: int, name: str, data: dict) -> str:
    """One Server-Sent Event: an id line, the event name, one line of JSON."""
    return f"id: {event_id}\nevent: {name}\ndata: {json.dumps(data, separators=(',', ':'), sort_keys=False)}\n\n"


def status(run_id: str, stage: str) -> dict:
    return {"run_id": run_id, "stage": stage}


def error(run_id: str, code: str) -> dict:
    return {"run_id": run_id, "code": code}


def done(run_id: str, outcome: str, steps: int, operations: int) -> dict:
    return {"run_id": run_id, "outcome": outcome, "steps": steps, "operations": operations}
