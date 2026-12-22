"""One JSON object per line on stdout (docs/contracts/README.md, section 4.5).

Never business content: no query text, no token, no fact.
"""

from __future__ import annotations

import datetime
import json
import sys
import threading

_LEVELS = {"debug": 10, "info": 20, "warning": 30, "error": 40}
_lock = threading.Lock()
_state = {"service": "ontop", "cell": "", "threshold": 20, "stream": None}


def setup(service: str, cell: str, level: str = "info", stream=None) -> None:
    _state.update(service=service, cell=cell, threshold=_LEVELS.get(level, 20), stream=stream)


def log_event(event: str, level: str = "info", *, ids: dict | None = None, **detail) -> None:
    if _LEVELS.get(level, 20) < _state["threshold"]:
        return
    line = json.dumps(
        {
            "time": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "service": _state["service"],
            "cell": _state["cell"],
            "level": level,
            "event": event,
            "ids": ids or {},
            "detail": detail,
        },
        separators=(", ", ": "),
    )
    stream = _state["stream"] or sys.stdout
    with _lock:
        stream.write(line + "\n")
        stream.flush()
