"""The HTTP listener of the supervisor (skeleton).

Health paths as in docs/contracts/api/ontop-supervisor.md, 6.3:

    GET /healthz      200  {"status": "ok", "service": ..., "cell": ...}
    GET /readyz       200  {"status": "ready", "checks": {"assignment": true, "endpoint": true}}
                      503  {"status": "not_ready", "checks": {...}}
    POST /v1/sparql   503  {"error": {"code": "slot_idle" | "slot_not_ready", ...}}
    anything else     501  {"error": {"code": "not_implemented", ...}}

The check "assignment" is false when the slot's assignment file is not valid. The check
"endpoint" is true when the slot is idle (an empty slot is healthy as soon as its supervisor
listens) or serves its build. The skeleton starts no Ontop process, so a slot that is told
to serve a build cannot do so: "endpoint" is then false.

In the two steward modes the skeleton has nothing true to report about an endpoint: no Ontop
process runs and none is expected yet. GET /readyz then answers 200 with no checks at all,
like every other stub, so that the container counts as started. The next branch starts
Ontop and reports the two checks.

The query path is refused before any credential is looked at (the contract checks the
caller first; that comes with the real supervisor). GET /v1/status and every unknown path
are not built: 501. No request body is used and nothing is forwarded.
"""

from __future__ import annotations

import http.server
import json
import re
import secrets
import socketserver

from . import assignment, log
from .settings import Settings

_REQUEST_ID = re.compile(r"^[0-9a-f]{32}$")

_MAX_DISCARD = 1024 * 1024  # bytes of an unwanted request body that are read and dropped

SLOT_IDLE_MESSAGE = "This endpoint serves no build. Nothing can be queried here."
SLOT_NOT_READY_MESSAGE = "This endpoint is not ready to answer queries."
NOT_IMPLEMENTED_MESSAGE = "This service is a skeleton stub. This path is not built yet."

QUERY_PATH = "/v1/sparql"


def readiness(settings: Settings) -> tuple[bool, dict, str]:
    """(ready, checks, the error code a query gets now). The assignment file is read at each
    call, so a file written after the start is seen."""
    if settings.mode != "slot":
        # Skeleton: no Ontop process is started in the steward modes, so no check is
        # reported. A check that says "endpoint: true" here would not be true.
        return True, {}, "slot_not_ready"
    state = assignment.read_state(settings.slot_dir, settings.slot_no)["state"]
    if state == assignment.IDLE:
        return True, {"assignment": True, "endpoint": True}, "slot_idle"
    if state == assignment.INVALID:
        return False, {"assignment": False, "endpoint": False}, "slot_not_ready"
    # A valid assignment that the skeleton cannot serve.
    return False, {"assignment": True, "endpoint": False}, "slot_not_ready"


def error_body(code: str, message: str) -> dict:
    return {"error": {"code": code, "message": message, "audit_ref": None}}


class _Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 64


def make_handler(settings: Settings):
    class Handler(http.server.BaseHTTPRequestHandler):
        server_version = "ifp-ontop-supervisor"
        sys_version = ""
        protocol_version = "HTTP/1.1"
        timeout = 10  # seconds a silent connection may stay open

        # -- every method goes through one place
        def _handle(self) -> None:
            path = self.path.split("?", 1)[0]
            request_id = self.headers.get("X-IFP-Request-Id", "")
            if not _REQUEST_ID.match(request_id):
                request_id = secrets.token_hex(16)

            if self.command in ("GET", "HEAD") and path == "/healthz":
                self._send(200, {"status": "ok", "service": settings.service, "cell": settings.cell}, request_id)
                return
            ready, checks, refusal = readiness(settings)
            if self.command in ("GET", "HEAD") and path == "/readyz":
                document = {"status": "ready" if ready else "not_ready", "checks": checks}
                self._send(200 if ready else 503, document, request_id)
                return

            # A small body is read and thrown away, so that the caller receives the answer;
            # a large one is not read at all.
            self._discard_body()
            if self.command == "POST" and path == QUERY_PATH:
                message = SLOT_IDLE_MESSAGE if refusal == "slot_idle" else SLOT_NOT_READY_MESSAGE
                self._send(503, error_body(refusal, message), request_id)
                log.log_event("query.refused", "info", ids={"request_id": request_id}, status=503, code=refusal)
                return
            # GET /v1/status and every path the contract does not have: not built yet.
            self._send(501, error_body("not_implemented", NOT_IMPLEMENTED_MESSAGE), request_id)

        def _discard_body(self) -> None:
            length = self.headers.get("Content-Length", "")
            if self.headers.get("Transfer-Encoding") or (length and not length.isdigit()):
                self.close_connection = True
                return
            remaining = int(length or 0)
            if remaining > _MAX_DISCARD:
                self.close_connection = True
                return
            while remaining > 0:
                chunk = self.rfile.read(min(remaining, 65536))
                if not chunk:
                    self.close_connection = True
                    return
                remaining -= len(chunk)

        def _send(self, status: int, document: dict, request_id: str) -> None:
            body = json.dumps(document, separators=(",", ":")).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-IFP-Request-Id", request_id)
            self.send_header("Cache-Control", "no-store")
            if self.close_connection:
                self.send_header("Connection", "close")
            self.end_headers()
            if getattr(self, "command", None) != "HEAD":
                self.wfile.write(body)

        do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = _handle

        def send_error(self, code, message=None, explain=None):
            # Called by the standard library for a request it cannot parse (400, 414, 431)
            # or a method this listener does not know (501).
            self.close_connection = True
            try:
                if code == 501:
                    self._send(405, error_body("method_not_allowed", "This method is not supported."), secrets.token_hex(16))
                else:
                    status = code if 400 <= code < 500 else 400
                    self._send(status, error_body("validation_failed", "The request is not valid HTTP."), secrets.token_hex(16))
            except OSError:
                pass

        def log_message(self, format, *args):  # the default access log is switched off
            return

    return Handler


def make_server(settings: Settings, host: str = "0.0.0.0") -> _Server:
    return _Server((host, settings.port), make_handler(settings))
