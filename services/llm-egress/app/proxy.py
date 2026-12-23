"""The forward proxy of llm-egress (docs/contracts/api/llm-egress.md, section 4).

One destination, written as one host:port pair (EGRESS_ALLOW). Three kinds of request line:

    CONNECT <host>:<port> HTTP/1.1                 a tunnel: bytes copied both ways, never read
    <METHOD> http://<host>[:<port>]/<path> ...      one plain-HTTP request forwarded, the answer
                                                    streamed back unchanged
    GET /healthz, GET /readyz                       the proxy's own health

The rule: a request is allowed only if its host, compared in lower case and letter by letter,
and its port equal the pair. Nothing else is looked at: not the Host header, not an address the
client names; the name is resolved here at connect time.

It reads no content. It logs one line per connection, when it ends: kind, host, port,
allowed, outcome, byte counts, duration. Never a header, a path, a query string or a body.
"""

from __future__ import annotations

import asyncio
import json
import time
import urllib.parse
from dataclasses import dataclass

from ifp_common.logging import log_event

MAX_HEAD_BYTES = 65536
MAX_BODY_BYTES = 32 * 1024 * 1024
CHUNK = 65536

# Removed from a forwarded request (section 4); every other header passes unchanged.
HOP_BY_HOP = frozenset({"proxy-authorization", "proxy-connection", "connection", "keep-alive", "te", "trailer",
                        "transfer-encoding", "upgrade"})

MESSAGES = {
    "bad_request": "The request could not be read.",
    "egress_host_not_allowed": "This destination is not on the allow-list of this cell.",
    "not_found": "Nothing was found at this address.",
    "egress_upstream_unreachable": "The allowed destination cannot be reached.",
    "egress_busy": "Too many connections are open at this time.",
    "egress_upstream_timeout": "The allowed destination did not answer in time.",
}
REASONS = {200: "OK", 400: "Bad Request", 403: "Forbidden", 404: "Not Found", 502: "Bad Gateway",
           503: "Service Unavailable", 504: "Gateway Timeout"}


class Refusal(Exception):
    """An answer of section 5: the status, the code; the connection is closed after it."""

    def __init__(self, status: int, code: str, outcome: str = "refused"):
        super().__init__(code)
        self.status = status
        self.code = code
        self.outcome = outcome


class Idle(Exception):
    """No byte in either direction for EGRESS_IDLE_TIMEOUT_SECONDS."""


class Ended(Exception):
    """The other side closed the connection in the middle of a message."""


@dataclass
class Record:
    """What the log line of one connection says."""

    kind: str | None = None
    host: str | None = None
    port: int | None = None
    allowed: bool = False
    outcome: str = "closed"
    bytes_up: int = 0
    bytes_down: int = 0


def error_response(status: int, code: str) -> bytes:
    body = json.dumps({"error": {"code": code, "message": MESSAGES[code], "audit_ref": None}},
                      separators=(",", ":")).encode("utf-8")
    head = (f"HTTP/1.1 {status} {REASONS[status]}\r\nContent-Type: application/json\r\n"
            f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n")
    return head.encode("ascii") + body


def own_response(body: dict) -> bytes:
    data = json.dumps(body, separators=(",", ":")).encode("utf-8")
    head = (f"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {len(data)}\r\n"
            "Connection: close\r\n\r\n")
    return head.encode("ascii") + data


def parse_head(head: bytes) -> tuple[str, str, str, list[tuple[str, str]]]:
    """(method, target, version, headers) of a request head, or Refusal 400."""
    try:
        text = head.decode("latin-1")
    except UnicodeDecodeError:  # pragma: no cover - latin-1 decodes every byte
        raise Refusal(400, "bad_request") from None
    lines = text.split("\r\n")
    parts = lines[0].split(" ")
    if len(parts) != 3 or not parts[0].isalpha() or not parts[0].isupper() or not parts[2].startswith("HTTP/1."):
        raise Refusal(400, "bad_request")
    headers = []
    for line in lines[1:]:
        if not line:
            continue
        name, separator, value = line.partition(":")
        if not separator or not name or name != name.strip() or " " in name:
            raise Refusal(400, "bad_request")
        headers.append((name, value.strip()))
    return parts[0], parts[1], parts[2], headers


def header(headers: list[tuple[str, str]], name: str) -> str | None:
    for key, value in headers:
        if key.lower() == name:
            return value
    return None


def split_authority(authority: str) -> tuple[str, int]:
    """host:port of a CONNECT line. A bracketed IPv6 address is not a name and is refused by
    the rule later, not here."""
    host, separator, port = authority.rpartition(":")
    if not separator or not host or not port.isascii() or not port.isdigit() or not 1 <= int(port) <= 65535:
        raise Refusal(400, "bad_request")
    return host, int(port)


class Proxy:
    def __init__(self, *, allow_host: str, allow_port: int, connect_timeout: float, idle_timeout: float,
                 max_connections: int, cell: str):
        self.allow_host = allow_host
        self.allow_port = allow_port
        self.connect_timeout = connect_timeout
        self.idle_timeout = idle_timeout
        self.max_connections = max_connections
        self.cell = cell
        self.open = 0
        self.tasks: set[asyncio.Task] = set()
        self.opener = asyncio.open_connection  # the tests put a slow one here (connect time-out)

    # ------------------------------------------------------------------ the rule

    def allowed(self, host: str, port: int) -> bool:
        return host.lower() == self.allow_host and port == self.allow_port

    # ------------------------------------------------------------------ one connection

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        if task is not None:
            self.tasks.add(task)
        started = time.monotonic()
        record = Record()
        self.open += 1
        try:
            if self.open > self.max_connections:
                raise Refusal(503, "egress_busy")
            await self._serve(reader, writer, record)
        except Refusal as refusal:
            record.outcome = refusal.outcome
            await self._send(writer, error_response(refusal.status, refusal.code))
            await self._linger(reader, writer)
        except Idle:
            record.outcome = "idle"
        except (Ended, ConnectionError, asyncio.IncompleteReadError):
            pass  # the outcome stays as set: "aborted" when the upstream dropped an answer
        except asyncio.CancelledError:
            record.outcome = "closed"
            raise
        finally:
            self.open -= 1
            writer.transport.abort() if record.outcome == "aborted" else writer.close()
            if record.kind is not None or record.outcome != "closed":
                log_event("egress.connection", "info", kind=record.kind, host=record.host, port=record.port,
                          allowed=record.allowed, outcome="closed" if record.outcome == "aborted" else record.outcome,
                          bytes_up=record.bytes_up, bytes_down=record.bytes_down,
                          duration_ms=int((time.monotonic() - started) * 1000))
            if task is not None:
                self.tasks.discard(task)

    async def _linger(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """After a refusal: end the sending side, then read and drop what the client still
        sends (a body nobody reads) for a moment. Closing with unread bytes would make the
        kernel reset the connection, and the client could lose the refusal it was sent."""
        try:
            if writer.can_write_eof():
                writer.write_eof()
            deadline = time.monotonic() + 1.0
            while time.monotonic() < deadline:
                data = await asyncio.wait_for(reader.read(CHUNK), max(0.01, deadline - time.monotonic()))
                if not data:
                    return
        except (asyncio.TimeoutError, ConnectionError, OSError):
            return

    async def _send(self, writer: asyncio.StreamWriter, data: bytes) -> None:
        try:
            writer.write(data)
            await writer.drain()
        except ConnectionError:
            pass

    async def _read_head(self, reader: asyncio.StreamReader) -> bytes | None:
        """The head of the next request (up to the empty line), or None at a clean end."""
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), self.idle_timeout)
        except asyncio.TimeoutError:
            raise Idle() from None
        except asyncio.IncompleteReadError as error:
            if not error.partial.strip():
                return None
            raise Refusal(400, "bad_request") from None
        except asyncio.LimitOverrunError:
            raise Refusal(400, "bad_request") from None
        return head[:-4]

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, record: Record) -> None:
        while True:
            head = await self._read_head(reader)
            if head is None:
                return
            method, target, version, headers = parse_head(head)
            if method == "CONNECT":
                record.kind = "connect"
                host, port = split_authority(target)
                record.host, record.port = host.lower(), port
                if not self.allowed(host, port):
                    raise Refusal(403, "egress_host_not_allowed")
                record.allowed = True
                await self._tunnel(reader, writer, host, port, record)
                return
            if target.startswith("/"):
                path = target.split("?", 1)[0]
                if method == "GET" and path == "/healthz":
                    await self._send(writer, own_response({"status": "ok", "service": "llm-egress",
                                                           "cell": self.cell}))
                elif method == "GET" and path == "/readyz":
                    await self._send(writer, own_response({"status": "ready", "checks": {"config": True}}))
                else:
                    raise Refusal(404, "not_found")
                return
            if "://" not in target:
                raise Refusal(400, "bad_request")
            scheme = target.split("://", 1)[0].lower()
            if scheme != "http":
                raise Refusal(400, "bad_request")
            try:
                parts = urllib.parse.urlsplit(target)
                host = parts.hostname or ""
                port = parts.port or 80
            except ValueError:
                raise Refusal(400, "bad_request") from None
            if not host or parts.username is not None:
                raise Refusal(400, "bad_request")
            record.kind = "forward"
            record.host, record.port = host.lower(), port
            if not self.allowed(host, port):
                record.allowed = False
                raise Refusal(403, "egress_host_not_allowed")
            record.allowed = True
            path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
            keep = await self._forward(reader, writer, method, path, version, headers, record)
            if not keep:
                return

    # ------------------------------------------------------------------ CONNECT

    async def _connect(self, host: str, port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        try:
            return await asyncio.wait_for(self.opener(host, port, limit=MAX_HEAD_BYTES),
                                          self.connect_timeout)
        except asyncio.TimeoutError:
            raise Refusal(504, "egress_upstream_timeout", "timeout") from None
        except OSError:
            raise Refusal(502, "egress_upstream_unreachable", "unreachable") from None

    async def _tunnel(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, host: str, port: int,
                      record: Record) -> None:
        up_reader, up_writer = await self._connect(host, port)
        await self._send(writer, b"HTTP/1.1 200 Connection established\r\n\r\n")
        last = [time.monotonic()]

        async def copy(source: asyncio.StreamReader, sink: asyncio.StreamWriter, up: bool) -> None:
            while True:
                try:
                    data = await asyncio.wait_for(source.read(CHUNK), self.idle_timeout)
                except asyncio.TimeoutError:
                    if time.monotonic() - last[0] >= self.idle_timeout:
                        raise Idle() from None
                    continue
                if not data:
                    return
                last[0] = time.monotonic()
                if up:
                    record.bytes_up += len(data)
                else:
                    record.bytes_down += len(data)
                sink.write(data)
                await sink.drain()

        tasks = [asyncio.create_task(copy(reader, up_writer, True)), asyncio.create_task(copy(up_reader, writer, False))]
        try:
            done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            errors = [task.exception() for task in done]  # every exception retrieved, then the first idle raised
            for error in errors:
                if isinstance(error, Idle):
                    raise error
        finally:
            up_writer.close()

    # ------------------------------------------------------------------ absolute-URI forwarding

    async def _read_exact(self, reader: asyncio.StreamReader, size: int) -> bytes:
        try:
            return await asyncio.wait_for(reader.readexactly(size), self.idle_timeout)
        except asyncio.TimeoutError:
            raise Idle() from None

    async def _read_line(self, reader: asyncio.StreamReader) -> bytes:
        try:
            return await asyncio.wait_for(reader.readuntil(b"\r\n"), self.idle_timeout)
        except asyncio.TimeoutError:
            raise Idle() from None

    async def _request_body(self, reader: asyncio.StreamReader, headers: list[tuple[str, str]]) -> bytes:
        """The whole request body: by Content-Length, or de-chunked (then sent on with a
        Content-Length, since Transfer-Encoding is a hop-by-hop header)."""
        coding = (header(headers, "transfer-encoding") or "").lower()
        if coding:
            if coding != "chunked":
                raise Refusal(400, "bad_request")
            body = b""
            while True:
                line = await self._read_line(reader)
                try:
                    size = int(line.split(b";", 1)[0].strip(), 16)
                except ValueError:
                    raise Refusal(400, "bad_request") from None
                if size == 0:
                    while (await self._read_line(reader)) != b"\r\n":
                        pass
                    return body
                body += await self._read_exact(reader, size)
                await self._read_exact(reader, 2)
                if len(body) > MAX_BODY_BYTES:
                    raise Refusal(400, "bad_request")
        length = header(headers, "content-length")
        if length is None:
            return b""
        if not length.isdigit() or int(length) > MAX_BODY_BYTES:
            raise Refusal(400, "bad_request")
        return await self._read_exact(reader, int(length)) if int(length) else b""

    async def _forward(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, method: str, path: str,
                       version: str, headers: list[tuple[str, str]], record: Record) -> bool:
        """Forward one request; True when the client connection can take the next one."""
        body = await self._request_body(reader, headers)
        named = {token.strip().lower() for token in (header(headers, "connection") or "").split(",") if token.strip()}
        client_keep = version == "HTTP/1.1" and "close" not in named
        dropped = HOP_BY_HOP | named | {"host", "content-length"}
        out = [(name, value) for name, value in headers if name.lower() not in dropped]
        authority = self.allow_host if self.allow_port == 80 else f"{self.allow_host}:{self.allow_port}"
        lines = [f"{method} {path} HTTP/1.1", f"Host: {authority}"] + [f"{name}: {value}" for name, value in out]
        if body or method in ("POST", "PUT", "PATCH"):
            lines.append(f"Content-Length: {len(body)}")
        request = ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1") + body
        up_reader, up_writer = await self._connect(self.allow_host, self.allow_port)
        try:
            up_writer.write(request)
            await up_writer.drain()
            record.bytes_up += len(request)
            return await self._relay_response(up_reader, writer, method, record) and client_keep
        finally:
            up_writer.close()

    async def _relay_response(self, up: asyncio.StreamReader, writer: asyncio.StreamWriter, method: str,
                              record: Record) -> bool:
        """Stream the answer back unchanged, following its framing. True when it ended cleanly
        and the upstream did not ask to close."""

        async def down(data: bytes) -> None:
            record.bytes_down += len(data)
            writer.write(data)
            await writer.drain()

        while True:
            try:
                head = await asyncio.wait_for(up.readuntil(b"\r\n\r\n"), self.idle_timeout)
            except asyncio.TimeoutError:
                raise Idle() from None
            except (asyncio.IncompleteReadError, asyncio.LimitOverrunError):
                raise Refusal(502, "egress_upstream_unreachable", "unreachable") from None
            status_line, _, rest = head.decode("latin-1").partition("\r\n")
            try:
                status = int(status_line.split(" ")[1])
            except (IndexError, ValueError):
                raise Refusal(502, "egress_upstream_unreachable", "unreachable") from None
            await down(head)
            if 100 <= status < 200 and status != 101:
                continue
            break
        headers = []
        for line in rest.split("\r\n"):
            name, _, value = line.partition(":")
            if name:
                headers.append((name, value.strip()))
        upstream_keep = "close" not in (header(headers, "connection") or "").lower()
        if method == "HEAD" or status in (204, 304):
            return upstream_keep
        try:
            if "chunked" in (header(headers, "transfer-encoding") or "").lower():
                while True:
                    line = await self._read_line(up)
                    await down(line)
                    try:
                        size = int(line.split(b";", 1)[0].strip(), 16)
                    except ValueError:
                        raise Ended() from None
                    if size == 0:
                        while True:
                            trailer = await self._read_line(up)
                            await down(trailer)
                            if trailer == b"\r\n":
                                return upstream_keep
                    remaining = size + 2
                    while remaining:
                        data = await self._read_some(up, min(CHUNK, remaining))
                        remaining -= len(data)
                        await down(data)
            length = header(headers, "content-length")
            if length is not None and length.isdigit():
                remaining = int(length)
                while remaining:
                    data = await self._read_some(up, min(CHUNK, remaining))
                    remaining -= len(data)
                    await down(data)
                return upstream_keep
            while True:  # no framing: until the upstream closes, then the client too
                try:
                    data = await asyncio.wait_for(up.read(CHUNK), self.idle_timeout)
                except asyncio.TimeoutError:
                    raise Idle() from None
                if not data:
                    return False
                await down(data)
        except (Ended, asyncio.IncompleteReadError):
            # The upstream dropped the connection in the middle of the answer: the client must
            # see the same, not a clean end.
            record.outcome = "aborted"
            raise Ended() from None

    async def _read_some(self, reader: asyncio.StreamReader, most: int) -> bytes:
        try:
            data = await asyncio.wait_for(reader.read(most), self.idle_timeout)
        except asyncio.TimeoutError:
            raise Idle() from None
        if not data:
            raise Ended()
        return data
