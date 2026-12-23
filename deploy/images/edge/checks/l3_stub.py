"""Stand-ins for the services behind the front door in the L3 project (checks/compose.l3.yaml).

One small HTTP server; STUB_ROLE names what it stands for (portal-eu, portal-us, keycloak) and
STUB_PORT where it listens (8000 for a portal, 8080 for Keycloak, as in the topology).

    GET  /api/readyz                                  200, the portal's readiness answer
    GET  /realms/ifp/.well-known/openid-configuration 200
    GET  /api/v1/ticks?n=5&gap=120                    an event stream: one event per second, n of
                                                      them, then `gap` seconds of silence, then a
                                                      last event; each event carries the time it
                                                      was sent
    anything else                                     200, JSON: what arrived (role, method, path,
                                                      host, every header)
"""

import json
import os
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROLE = os.environ["STUB_ROLE"]
PORT = int(os.environ.get("STUB_PORT", "8000"))
READY = {"status": "ready", "checks": {"portal_db": True, "keycloak": True, "ask_service": True, "local_model": True}}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _json(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _ticks(self, query):
        n = int(query.get("n", ["5"])[0])
        gap = float(query.get("gap", ["0"])[0])
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        sends = [(i, 1.0) for i in range(1, n + 1)] + ([(n + 1, gap)] if gap else [])
        for seq, pause in sends:
            if seq > 1:
                time.sleep(pause)
            self.wfile.write(f"id: {seq}\nevent: tick\ndata: {json.dumps({'seq': seq, 'sent': time.time()})}\n\n".encode())
            self.wfile.flush()
        self.close_connection = True

    def _any(self):
        parts = urllib.parse.urlsplit(self.path)
        query = urllib.parse.parse_qs(parts.query)
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            self.rfile.read(length)
        if parts.path == "/api/readyz":
            return self._json(200, READY)
        if parts.path == "/realms/ifp/.well-known/openid-configuration":
            return self._json(200, {"issuer": "http://localhost:8082/realms/ifp"})
        if parts.path == "/api/v1/ticks":
            return self._ticks(query)
        return self._json(200, {"stub": ROLE, "method": self.command, "path": self.path,
                                "headers": [[k, v] for k, v in self.headers.items()]})

    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = _any


ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
