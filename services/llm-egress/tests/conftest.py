"""Shared fixtures of the llm-egress tests (level L1: the loopback only).

- `env`: exactly the environment of docs/contracts/topology.yaml (llm-egress-<cell>, cell eu).
- `upstream`: a small HTTP server on 127.0.0.1 that stands for the allowed destination. It
  records every request it gets (request line, headers, body) and answers by path:
      POST /v1/messages   200, a JSON body with Content-Length
      GET  /chunked       200, a chunked body in three chunks
      GET  /drop          200, chunked, one chunk, then the connection is dropped
      GET  /close         200, no length, "Connection: close", the body until close
- `proxy(allow=..., **settings)`: the proxy of app.proxy served on a free loopback port, in an
  event loop of its own thread. `allow` defaults to the upstream's address.
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import sys
import threading

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

ENV = {
    "IFP_CELL": "eu",
    "IFP_REGION": "EU",
    "IFP_SERVICE": "llm-egress",
    "EGRESS_ALLOW": "api.anthropic.com:443",
}

# Variables Python and pytest need themselves; everything else is removed before a test.
_KEEP = ("PATH", "HOME", "LANG", "LC_ALL", "PYTHON", "PIP_", "GPG_KEY", "PYTEST_")


@pytest.fixture
def env(monkeypatch):
    """Exactly the environment above, and nothing else of ours."""
    for name in list(os.environ):
        if not name.startswith(_KEEP):
            monkeypatch.delenv(name)
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    return dict(ENV)


class Loop:
    """An asyncio event loop in a thread of its own."""

    def __init__(self):
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()

    def run(self, coroutine, timeout: float = 10):
        return asyncio.run_coroutine_threadsafe(coroutine, self.loop).result(timeout)

    def close(self):
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(5)


class Upstream:
    def __init__(self, loop: Loop):
        self.loop = loop
        self.requests: list[dict] = []
        self.connections = 0
        self.server = loop.run(asyncio.start_server(self.handle, "127.0.0.1", 0))
        self.port = self.server.sockets[0].getsockname()[1]

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.connections += 1
        try:
            while True:
                try:
                    head = await reader.readuntil(b"\r\n\r\n")
                except asyncio.IncompleteReadError:
                    return
                lines = head.decode("latin-1").split("\r\n")
                headers = {}
                for line in lines[1:]:
                    if ":" in line:
                        name, _, value = line.partition(":")
                        headers[name.strip().lower()] = value.strip()
                body = await reader.readexactly(int(headers.get("content-length", "0")))
                self.requests.append({"line": lines[0], "headers": headers, "body": body,
                                      "raw_headers": [line for line in lines[1:] if line]})
                path = lines[0].split(" ")[1]
                if path == "/chunked":
                    writer.write(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nContent-Type: text/plain\r\n\r\n"
                                 b"5\r\nhello\r\n1\r\n \r\n5\r\nworld\r\n0\r\n\r\n")
                elif path == "/drop":
                    writer.write(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n5\r\nhello\r\n")
                    await writer.drain()
                    await asyncio.sleep(0.1)
                    writer.transport.abort()
                    return
                elif path == "/close":
                    writer.write(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\nuntil-close")
                    await writer.drain()
                    writer.close()
                    return
                else:
                    data = json.dumps({"got": len(body)}).encode()
                    writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: "
                                 + str(len(data)).encode() + b"\r\n\r\n" + data)
                await writer.drain()
        except ConnectionError:
            return
        finally:
            writer.close()


class Running:
    def __init__(self, loop: Loop, proxy):
        self.loop = loop
        self.proxy = proxy
        from app.proxy import MAX_HEAD_BYTES

        self.server = loop.run(asyncio.start_server(proxy.handle, "127.0.0.1", 0, limit=MAX_HEAD_BYTES))
        self.port = self.server.sockets[0].getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}"

    def connect(self) -> socket.socket:
        return socket.create_connection(("127.0.0.1", self.port), timeout=10)

    def exchange(self, data: bytes, *, read_all: bool = True) -> bytes:
        """Send raw bytes, read until the proxy closes the connection."""
        with self.connect() as conn:
            conn.sendall(data)
            return read_until_closed(conn) if read_all else conn.recv(65536)

    def stop(self):
        self.loop.loop.call_soon_threadsafe(self.server.close)  # a server is closed in its own loop


def read_until_closed(conn: socket.socket) -> bytes:
    out = b""
    while True:
        try:
            data = conn.recv(65536)
        except (ConnectionResetError, socket.timeout):
            return out
        if not data:
            return out
        out += data


def status_of(response: bytes) -> int:
    return int(response.split(b" ", 2)[1])


def body_of(response: bytes) -> dict:
    return json.loads(response.split(b"\r\n\r\n", 1)[1])


@pytest.fixture
def loop():
    running = Loop()
    yield running
    running.close()


@pytest.fixture
def upstream(loop) -> Upstream:
    return Upstream(loop)


@pytest.fixture
def proxy(loop, upstream, env):
    """proxy(allow=None, connect_timeout=2, idle_timeout=5, max_connections=32) -> Running."""
    from app.proxy import Proxy

    made = []

    def make(allow: str | None = None, *, connect_timeout: float = 2, idle_timeout: float = 5,
             max_connections: int = 32) -> Running:
        from app.config import parse_allow

        host, port = parse_allow(allow or f"127.0.0.1:{upstream.port}")
        running = Running(loop, Proxy(allow_host=host, allow_port=port, connect_timeout=connect_timeout,
                                      idle_timeout=idle_timeout, max_connections=max_connections, cell="eu"))
        made.append(running)
        return running

    yield make
    for running in made:
        running.stop()
