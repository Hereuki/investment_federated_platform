"""Logs: one JSON object per line on stdout (README.md, section 4.5; tokens.md, section 8.11).

    {"time": "...Z", "service": "...", "cell": "...", "level": "...", "event": "...",
     "ids": {...}, "detail": {...}}

NEVER business content. "ids" holds identifiers only. "detail" holds counts, durations, status
codes and error codes. No question, answer, fact value, prompt, person's name or token.

To make a mistake harder, log_event() accepts only flat values in "detail" (text, numbers,
true/false, nothing, or a list of those) and cuts long text. A field named like content
(question, answer, prompt, facts, token, ...) is dropped, and a warning event
"log_field_dropped" names it, so content cannot slip in by habit. That is a safety net, not
a licence: the caller still decides what is safe to write.
"""

from __future__ import annotations

import json
import logging as _stdlib_logging
import os
import sys
import threading
import traceback

from ifp_common import clock

LEVELS = {"debug": 10, "info": 20, "warning": 30, "error": 40}
MAX_TEXT = 200

# Names a log field may not have, in "ids" or in "detail" (compared in lower case).
CONTENT_FIELDS = frozenset({
    "question", "answer", "prompt", "facts", "fact", "fact_values", "statement",
    "token", "password", "secret", "authorization",
})

_write_lock = threading.Lock()
_threshold: int | None = None


def _level_from_env() -> int:
    return LEVELS.get(os.environ.get("IFP_LOG_LEVEL", "info").strip().lower(), LEVELS["info"])


def _scalar(value: object) -> object:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value if len(value) <= MAX_TEXT else value[:MAX_TEXT] + "..."
    raise TypeError(
        "log detail takes text, numbers, true/false or nothing, or a list of those; "
        f"got {type(value).__name__}"
    )


def _flat(value: object) -> object:
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_scalar(item) for item in value]
    return _scalar(value)


def log_event(event: str, level: str = "info", *, ids: dict | None = None, **detail: object) -> None:
    """Write one log line. `ids` holds identifiers only; `detail` holds counts and codes."""
    if level not in LEVELS:
        raise ValueError(f"unknown log level {level!r}; use debug, info, warning or error")
    dropped = sorted(
        {str(key) for key in detail if str(key).lower() in CONTENT_FIELDS}
        | {str(key) for key in (ids or {}) if str(key).lower() in CONTENT_FIELDS}
    )
    if dropped:
        detail = {key: value for key, value in detail.items() if str(key) not in dropped}
        ids = {key: value for key, value in (ids or {}).items() if str(key) not in dropped}
        # Names only, never the values. Written even when the line itself is below the level.
        log_event("log_field_dropped", "warning", fields=dropped, in_event=str(event)[:MAX_TEXT])
    threshold = _threshold if _threshold is not None else _level_from_env()
    if LEVELS[level] < threshold:
        return

    ids_out: dict[str, str] = {}
    from ifp_common import request_id  # local import: request_id imports this module

    current = request_id.current_request_id()
    if current is not None:
        ids_out["request_id"] = current
    for key, value in (ids or {}).items():
        if value is None:
            continue
        if not isinstance(value, str):
            raise TypeError("log ids are text identifiers")
        ids_out[str(key)] = value

    line = json.dumps(
        {
            "time": clock.ts(clock.now()),
            "service": os.environ.get("IFP_SERVICE") or "unknown",
            "cell": os.environ.get("IFP_CELL") or "unknown",
            "level": level,
            "event": event,
            "ids": ids_out,
            "detail": {str(key): _flat(value) for key, value in detail.items()},
        },
        ensure_ascii=True,
    )
    with _write_lock:
        sys.stdout.write(line + "\n")
        sys.stdout.flush()


def where(exc: BaseException) -> str:
    """Where an exception was raised, as "file.py:123 in function". Never its message."""
    frames = traceback.extract_tb(exc.__traceback__)
    if not frames:
        return "unknown"
    last = frames[-1]
    return f"{os.path.basename(last.filename)}:{last.lineno} in {last.name}"


class _JsonLogHandler(_stdlib_logging.Handler):
    """Turns records of the standard logging module (Uvicorn, libraries) into our JSON lines.

    An exception is logged as its type and place only. Its message and the traceback text are
    left out, because they can carry request content.
    """

    def emit(self, record: _stdlib_logging.LogRecord) -> None:
        try:
            if record.levelno >= _stdlib_logging.ERROR:
                level = "error"
            elif record.levelno >= _stdlib_logging.WARNING:
                level = "warning"
            elif record.levelno >= _stdlib_logging.INFO:
                level = "info"
            else:
                level = "debug"
            detail: dict[str, object] = {"logger": record.name}
            if record.exc_info and record.exc_info[1] is not None:
                detail["exception"] = type(record.exc_info[1]).__name__
                detail["at"] = where(record.exc_info[1])
                detail["message"] = str(record.msg).strip()
            else:
                detail["message"] = record.getMessage().strip()
            log_event("log", level, **detail)
        except Exception:  # a log line must never break the service
            self.handleError(record)


def setup_logging() -> None:
    """Call once at start. Sets the level from IFP_LOG_LEVEL and takes over standard logging.

    Libraries log at warning and above. Uvicorn's own start and stop lines are kept. Uvicorn's
    access log is switched off: it would write request paths and query strings.
    """
    global _threshold
    _threshold = _level_from_env()

    handler = _JsonLogHandler()
    root = _stdlib_logging.getLogger()
    for old in list(root.handlers):
        root.removeHandler(old)
    root.addHandler(handler)
    root.setLevel(_stdlib_logging.WARNING)

    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = _stdlib_logging.getLogger(name)
        for old in list(logger.handlers):
            logger.removeHandler(old)
        logger.propagate = True
    _stdlib_logging.getLogger("uvicorn").setLevel(_stdlib_logging.INFO)
    _stdlib_logging.getLogger("uvicorn.error").setLevel(_stdlib_logging.INFO)
    access = _stdlib_logging.getLogger("uvicorn.access")
    access.disabled = True
    access.propagate = False
