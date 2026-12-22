"""audit-anchor: skeleton stub.

It reads its settings, answers GET /healthz and GET /readyz with 200, and answers every
other path with 501 not_implemented and the standard error body, like every stub.

Unlike the other stubs it uses no web framework and not even http.server. Its memory limit
is 32 MiB (docs/contracts/topology.yaml), and the health check of the contract starts a
second Python inside that same limit every ten seconds. Measured: the framework stub needs
about 33 MiB, a server on http.server 20 MiB, this one about 10 MiB. So it speaks the little
HTTP it needs over a plain socket: one request per connection, one connection at a time.

The real service is one small append-only API (docs/contracts/api/audit-service.md,
section 9). It has to stay this small, or the limit in the topology has to change.
"""

from __future__ import annotations

import json
import signal
import socket

from ifp_common import ids
from ifp_common.logging import log_event, setup_logging

from app.config import Settings, load_settings

PORT = 8000  # every in-house HTTP listener uses 8000 inside its container
NOT_IMPLEMENTED_MESSAGE = "This service is a skeleton stub. This path is not built yet."
REQUEST_ID_HEADER = "x-ifp-request-id"
MAX_HEAD_BYTES = 16 * 1024
MAX_BODY_BYTES = 1024 * 1024
CLIENT_TIMEOUT_SECONDS = 5  # a client that sends nothing is dropped
METHODS = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS")
REASONS = {200: "OK", 400: "Bad Request", 405: "Method Not Allowed", 501: "Not Implemented"}


def error_body(code: str, message: str) -> dict:
    return {"error": {"code": code, "message": message, "audit_ref": None}}


class Stub:
    """The answers of the stub. No socket in here, so the tests can ask it directly."""

    def __init__(self, settings: Settings):
        self.health = {"status": "ok", "service": settings.ifp_service, "cell": settings.ifp_cell}

    def answer(self, method: str, path: str) -> tuple[int, dict]:
        path = path.split("?", 1)[0]
        if method == "GET" and path == "/healthz":
            return 200, self.health
        if method == "GET" and path == "/readyz":
            return 200, {"status": "ready", "checks": {}}
        return 501, error_body("not_implemented", NOT_IMPLEMENTED_MESSAGE)


def read_head(connection: socket.socket) -> tuple[bytes, bytes] | None:
    """The request head (up to the empty line) and what was read beyond it. None if the
    client sent no complete head."""
    data = b""
    while b"\r\n\r\n" not in data:
        if len(data) > MAX_HEAD_BYTES:
            return None
        chunk = connection.recv(4096)
        if not chunk:
            return None
        data += chunk
    head, _, rest = data.partition(b"\r\n\r\n")
    return head, rest


def parse_head(head: bytes) -> tuple[str, str, dict[str, str]] | None:
    """(method, path, headers with lower-case names), or None if this is not HTTP."""
    try:
        lines = head.decode("latin-1").split("\r\n")
        method, path, version = lines[0].split(" ")
    except ValueError:
        return None
    if not version.startswith("HTTP/1.") or not path.startswith("/"):
        return None
    headers = {}
    for line in lines[1:]:
        name, colon, value = line.partition(":")
        if not colon:
            return None
        headers[name.strip().lower()] = value.strip()
    return method, path, headers


def drop_body(connection: socket.socket, headers: dict[str, str], already: int) -> None:
    """Read and throw away the request body. It is never kept and never logged."""
    try:
        left = int(headers.get("content-length") or 0) - already
    except ValueError:
        return
    left = min(left, MAX_BODY_BYTES)
    while left > 0:
        chunk = connection.recv(min(left, 65536))
        if not chunk:
            return
        left -= len(chunk)


def send(connection: socket.socket, status: int, document: dict, request_id: str, with_body: bool = True) -> None:
    body = json.dumps(document, separators=(",", ":")).encode("utf-8")
    head = (
        f"HTTP/1.1 {status} {REASONS[status]}\r\n"
        "Content-Type: application/json\r\n"
        f"Content-Length: {len(body)}\r\n"
        f"X-IFP-Request-Id: {request_id}\r\n"
        "Connection: close\r\n\r\n"
    ).encode("ascii")
    connection.sendall(head + (body if with_body else b""))


def serve_one(connection: socket.socket, stub: Stub) -> None:
    """One request, one answer; then the connection is closed."""
    connection.settimeout(CLIENT_TIMEOUT_SECONDS)
    read = read_head(connection)
    if read is None:
        return
    parsed = parse_head(read[0])
    if parsed is None:
        send(connection, 400, error_body("validation_failed", "The request is not valid HTTP."), ids.new_request_id())
        return
    method, path, headers = parsed
    incoming = headers.get(REQUEST_ID_HEADER)
    request_id = incoming if ids.is_request_id(incoming) else ids.new_request_id()
    drop_body(connection, headers, len(read[1]))
    if method not in METHODS:
        status, document = 405, error_body("method_not_allowed", "This method is not supported.")
    else:
        status, document = stub.answer(method, path)
    send(connection, status, document, request_id, with_body=method != "HEAD")
    if status != 200:
        # Never the path or the body: method and status only.
        log_event("request", ids={"request_id": request_id}, method=method if method in METHODS else "other", status=status)


class Server:
    def __init__(self, settings: Settings, host: str = "0.0.0.0", port: int = PORT):
        self.stub = Stub(settings)
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listener.bind((host, port))
        self.listener.listen(16)
        self.listener.settimeout(0.5)  # so that a stop is seen within half a second
        self.port = self.listener.getsockname()[1]
        self.stopping = False

    def stop(self, *_: object) -> None:
        self.stopping = True

    def serve_forever(self) -> None:
        try:
            while not self.stopping:
                try:
                    connection, _ = self.listener.accept()
                except TimeoutError:
                    continue
                except OSError:
                    break
                with connection:
                    try:
                        serve_one(connection, self.stub)
                    except OSError:
                        pass  # the client went away or sent nothing in time
        finally:
            self.listener.close()


def main() -> int:
    setup_logging()
    settings = load_settings()
    server = Server(settings)
    signal.signal(signal.SIGTERM, server.stop)
    signal.signal(signal.SIGINT, server.stop)
    log_event("service.started", stub=True)
    server.serve_forever()
    log_event("service.stopped")
    return 0
