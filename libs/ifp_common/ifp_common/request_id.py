"""The header X-IFP-Request-Id (README.md, section 4.2).

32 lower-case hex characters. The first service to receive a request without one makes it.
Every response returns it and every log line of the request has it as ids.request_id.
It identifies a request. It authorises nothing.
"""

from __future__ import annotations

import contextvars
import time

from ifp_common import ids
from ifp_common.logging import log_event, where

HEADER = "X-IFP-Request-Id"
_HEADER_BYTES = HEADER.lower().encode("ascii")
_QUIET_PATHS = ("/healthz", "/readyz", "/api/healthz", "/api/readyz")

_current: contextvars.ContextVar[str | None] = contextvars.ContextVar("ifp_request_id", default=None)


def current_request_id() -> str | None:
    """The id of the request being handled, or None outside a request."""
    return _current.get()


def set_request_id(value: str) -> contextvars.Token:
    """Set the id by hand (jobs, tests, the portal's own middleware). Returns a reset token."""
    return _current.set(value)


def reset_request_id(token: contextvars.Token) -> None:
    _current.reset(token)


def accept_or_new(incoming: str | None) -> str:
    """The incoming id if it is well formed, otherwise a new one."""
    return incoming if ids.is_request_id(incoming) else ids.new_request_id()


class RequestIdMiddleware:
    """ASGI middleware: request id in, request id out, one log line per request.

    It is also the last safety net: an exception nobody handled becomes 500 internal_error
    with the standard error body, and is logged by type and place only.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = None
        for name, value in scope.get("headers", []):
            if name.lower() == _HEADER_BYTES:
                incoming = value.decode("latin-1")
                break
        request_id = accept_or_new(incoming)
        scope.setdefault("state", {})["request_id"] = request_id
        token = _current.set(request_id)

        started = False
        status = 500
        began = time.monotonic()

        async def send_with_id(message):
            nonlocal started, status
            if message["type"] == "http.response.start":
                started = True
                status = message["status"]
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != _HEADER_BYTES]
                headers.append((_HEADER_BYTES, request_id.encode("ascii")))
                message = {**message, "headers": headers}
            await send(message)

        try:
            try:
                await self.app(scope, receive, send_with_id)
            except Exception as exc:
                log_event("internal_error", "error", exception=type(exc).__name__, at=where(exc))
                if started:
                    raise
                from ifp_common import errors  # local import: keeps jobs free of FastAPI

                response = errors.error_response(500, "internal_error", errors.INTERNAL_ERROR_MESSAGE)
                await response(scope, receive, send_with_id)
        finally:
            quiet = scope.get("path") in _QUIET_PATHS and status < 400
            log_event(
                "http.request",
                "debug" if quiet else "info",
                method=scope.get("method", ""),
                status=status,
                ms=int((time.monotonic() - began) * 1000),
            )
            _current.reset(token)
