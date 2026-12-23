"""A scripted browser for the portal's checks (L2, L3 and the slice check of the running platform).

Standard library only, so it runs in any Python container of the platform. It does what a browser
does and nothing more: it follows no redirect by itself (the checks look at every step), keeps
cookies per host name the way browsers do for `localhost` (every port shares them; Path is
honoured; a cookie with Max-Age=0 is deleted), sends the CSRF header on changing requests, and
reads an event stream line by line as it arrives.

Addresses: the browser always speaks of http://localhost:8080 (EU portal), :8081 (US portal) and
:8082 (sign-in), as a person's browser does. BROWSER_MAP says where those really are:

    BROWSER_MAP="localhost:8080=portal-eu:8000,localhost:8082=keycloak:8080"     (L2, L3)
    BROWSER_MAP=""   (the running platform, run with --network container:<edge>: localhost IS edge)

The Host header always names the address the browser thinks it talks to.

Every answer is kept in `history` (url, status, headers, body), for the search of PRT-03.
"""

from __future__ import annotations

import html
import http.client
import json
import os
import re
import time
import urllib.parse

PORTALS = {"eu": "http://localhost:8080", "us": "http://localhost:8081"}
SIGN_IN = "http://localhost:8082"
JWT_SHAPE = re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*")
LOGIN_FORM = re.compile(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"|<form[^>]*action="([^"]+)"[^>]*id="kc-form-login"')


def address_map(text: str | None = None) -> dict[tuple[str, int], tuple[str, int]]:
    text = os.environ.get("BROWSER_MAP", "") if text is None else text
    out = {}
    for part in text.split(","):
        if "=" not in part:
            continue
        seen, real = part.strip().split("=", 1)
        host, port = seen.rsplit(":", 1)
        real_host, real_port = real.rsplit(":", 1)
        out[(host, int(port))] = (real_host, int(real_port))
    return out


class Answer:
    def __init__(self, url: str, status: int, headers: list[tuple[str, str]], body: bytes):
        self.url, self.status, self.headers, self.body = url, status, headers, body

    def header(self, name: str) -> str | None:
        for key, value in self.headers:
            if key.lower() == name.lower():
                return value
        return None

    def all(self, name: str) -> list[str]:
        return [value for key, value in self.headers if key.lower() == name.lower()]

    def json(self):
        return json.loads(self.body.decode("utf-8"))

    def text(self) -> str:
        return self.body.decode("utf-8", "replace")


class Browser:
    def __init__(self, mapping: dict | None = None):
        self.map = address_map() if mapping is None else mapping
        self.cookies: dict[tuple[str, str], tuple[str, dict]] = {}  # (name, path) -> (value, attributes)
        self.history: list[Answer] = []
        self.set_cookies: list[tuple[str, str]] = []  # (url, raw Set-Cookie)

    # ---- cookies (one jar for "localhost", as browsers keep it for every port)
    def _store(self, url: str, raw: str) -> None:
        self.set_cookies.append((url, raw))
        parts = [p.strip() for p in raw.split(";")]
        name, _, value = parts[0].partition("=")
        attributes = {}
        for part in parts[1:]:
            key, _, val = part.partition("=")
            attributes[key.lower()] = val
        path = attributes.get("path") or "/"
        if attributes.get("max-age") == "0" or (value == "" and "expires" in attributes):
            self.cookies.pop((name, path), None)
            return
        self.cookies[(name, path)] = (value, attributes)

    def cookie(self, name: str) -> str | None:
        for (key, _), (value, _) in self.cookies.items():
            if key == name:
                return value
        return None

    def cookie_attributes(self, name: str) -> dict | None:
        for (key, _), (_, attributes) in self.cookies.items():
            if key == name:
                return attributes
        return None

    def _cookie_header(self, path: str) -> str | None:
        sent = [(len(p), n, v) for (n, p), (v, _) in self.cookies.items()
                if path == p or path.startswith(p.rstrip("/") + "/") or p == "/"]
        sent.sort(reverse=True)
        return "; ".join(f"{n}={v}" for _, n, v in sent) or None

    def keycloak_tab(self) -> "Browser":
        """Another browser window: the same Keycloak cookies, none of the portal's."""
        other = Browser(self.map)
        other.cookies = {key: value for key, value in self.cookies.items() if key[1].startswith("/realms")}
        return other

    # ---- requests
    def _connect(self, host: str, port: int, timeout: float) -> http.client.HTTPConnection:
        real_host, real_port = self.map.get((host, port), (host, port))
        return http.client.HTTPConnection(real_host, real_port, timeout=timeout)

    def open(self, method: str, url: str, *, body: bytes | None = None, headers: dict | None = None,
             timeout: float = 60.0) -> tuple[http.client.HTTPConnection, http.client.HTTPResponse]:
        parts = urllib.parse.urlsplit(url)
        port = parts.port or 80
        path = parts.path + ("?" + parts.query if parts.query else "")
        sent = {"Host": f"{parts.hostname}:{port}", "User-Agent": "ifp-portal-check", "Accept": "*/*"}
        cookie = self._cookie_header(parts.path or "/")
        if cookie:
            sent["Cookie"] = cookie
        sent.update(headers or {})
        connection = self._connect(parts.hostname, port, timeout)
        connection.request(method, path, body=body, headers=sent)
        response = connection.getresponse()
        for name, value in response.getheaders():
            if name.lower() == "set-cookie":
                self._store(url, value)
        return connection, response

    def request(self, method: str, url: str, *, body: bytes | None = None, headers: dict | None = None,
                timeout: float = 60.0) -> Answer:
        connection, response = self.open(method, url, body=body, headers=headers, timeout=timeout)
        try:
            data = response.read()
        finally:
            connection.close()
        answer = Answer(url, response.status, response.getheaders(), data)
        self.history.append(answer)
        return answer

    def get(self, url: str, **headers) -> Answer:
        return self.request("GET", url, headers=headers)

    # ---- the portal's API
    def csrf(self, cell: str = "eu") -> str | None:
        return self.cookie(f"ifp_{cell}_csrf")

    def api(self, method: str, path: str, body=None, *, cell: str = "eu", csrf: bool = True,
            headers: dict | None = None, timeout: float = 60.0) -> Answer:
        sent = dict(headers or {})
        data = None
        if body is not None:
            data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
            sent["Content-Type"] = "application/json"
        if method in ("POST", "PUT", "PATCH", "DELETE") and csrf and self.csrf(cell):
            sent.setdefault("X-CSRFToken", self.csrf(cell))
        return self.request(method, PORTALS[cell] + path, body=data, headers=sent, timeout=timeout)

    def stream(self, path: str, *, cell: str = "eu", last_event_id: str | None = None, stop=None,
               timeout: float = 720.0) -> tuple[Answer, list[tuple[float, bytes]]]:
        """GET an event stream; returns the answer (body = all bytes) and the lines with the
        time each arrived. `stop(lines)` ends the reading early (the browser goes away)."""
        headers = {"Accept": "text/event-stream"}
        if last_event_id is not None:
            headers["Last-Event-ID"] = last_event_id
        connection, response = self.open("GET", PORTALS[cell] + path, headers=headers, timeout=timeout)
        lines: list[tuple[float, bytes]] = []
        try:
            if response.status != 200:
                data = response.read()
            else:
                while True:
                    line = response.readline()
                    if not line:
                        break
                    lines.append((time.monotonic(), line))
                    if stop is not None and stop(lines):
                        break
                data = b"".join(line for _, line in lines)
        finally:
            connection.close()
        answer = Answer(PORTALS[cell] + path, response.status, response.getheaders(), data)
        self.history.append(answer)
        return answer, lines

    # ---- signing in, the way a browser does
    def sign_in(self, username: str, password: str | None = None, *, cell: str = "eu", next_path: str = "/ask",
                fresh: bool = False) -> dict:
        """The portal's sign-in: /api/v1/me (CSRF cookie), /api/v1/auth/login, Keycloak's sign-in
        page (the form is filled in only if Keycloak shows it), the callback, back to next.
        Returns {"password_asked", "steps"} or raises AssertionError with what went wrong."""
        portal = PORTALS[cell]
        password = password if password is not None else "demo-" + username
        steps = []
        me = self.get(portal + "/api/v1/me")
        assert me.status == 200, f"/api/v1/me answered {me.status}"
        query = "next=" + urllib.parse.quote(next_path, safe="/") + ("&fresh=1" if fresh else "")
        login = self.get(portal + "/api/v1/auth/login?" + query)
        steps.append(("login", login.status))
        assert login.status == 302, f"/api/v1/auth/login answered {login.status}"
        target = login.header("Location")
        assert target.startswith(SIGN_IN + "/realms/ifp/protocol/openid-connect/auth?"), target
        page = self.get(target)
        steps.append(("keycloak", page.status))
        asked = False
        if page.status == 200:
            found = LOGIN_FORM.search(page.text())
            assert found, "Keycloak's page has no sign-in form"
            action = html.unescape(found.group(1) or found.group(2))
            asked = True
            form = urllib.parse.urlencode({"username": username, "password": password, "credentialId": ""}).encode()
            page = self.request("POST", action, body=form,
                                headers={"Content-Type": "application/x-www-form-urlencoded"})
            steps.append(("password", page.status))
        assert page.status in (302, 303), f"Keycloak answered {page.status}: {page.text()[:200]}"
        back = page.header("Location")
        assert back.startswith(portal + "/api/v1/auth/callback?"), back
        done = self.get(back)
        steps.append(("callback", done.status))
        assert done.status == 302, f"the callback answered {done.status}"
        return {"password_asked": asked, "steps": steps, "landed": done.header("Location")}

    # ---- the search of PRT-03
    def token_search(self, portal_prefixes=tuple(PORTALS.values())) -> list[str]:
        """Every answer of a portal and every redirect address: JWT-shaped strings, token fields."""
        found = []
        for answer in self.history:
            from_portal = answer.url.startswith(portal_prefixes)
            location = answer.header("Location") or ""
            texts = [location]
            if from_portal:
                texts += [f"{k}: {v}" for k, v in answer.headers] + [answer.text()]
            for text in texts:
                if JWT_SHAPE.search(text):
                    found.append(f"{answer.url}: a JWT-shaped string")
                for field in ("access_token", "refresh_token", "id_token"):
                    if field in text:
                        found.append(f"{answer.url}: {field}")
        for url, raw in self.set_cookies:
            if url.startswith(portal_prefixes) and JWT_SHAPE.search(raw):
                found.append(f"{url}: a JWT-shaped cookie")
        return found


def parse_events(data: bytes) -> list[tuple[int | None, str, dict]]:
    out = []
    for block in data.decode("utf-8").replace("\r\n", "\n").split("\n\n"):
        fields = {}
        for line in block.split("\n"):
            if line and not line.startswith(":") and ": " in line:
                key, value = line.split(": ", 1)
                fields[key] = value
        if "event" in fields:
            out.append((int(fields["id"]) if "id" in fields else None, fields["event"], json.loads(fields["data"])))
    return out
