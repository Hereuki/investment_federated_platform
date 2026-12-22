"""Slice check of the portal (delivery plan, branch 22), run by portal/api/compose.test.yaml.

Like a browser, through the front door: sign in as the demo risk analyst on Keycloak's own page,
ask the demo question, read the progress events and the filed answer. Then the refusals that
guard this path: no cookie, a forged cookie, no CSRF header, a wall scope or an agent the
person does not hold, another person reading the turn, and the state after sign-out.
Standard library only. Exit code 0 when every check passed.
"""

import html
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

PORTAL = "http://localhost:8080"
SIGN_IN = "http://localhost:8082"
QUESTION = "Which factor exposures moved most this week in mandate M-EU-001?"
FAILED: list[str] = []
SEEN_BODIES: list[str] = []


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


OPENER = urllib.request.build_opener(NoRedirect, urllib.request.ProxyHandler({}))


class Browser:
    """Cookies per port, as a browser keeps them for localhost (names are unique per port here)."""

    def __init__(self):
        self.jar: dict[str, dict[str, str]] = {PORTAL: {}, SIGN_IN: {}}

    def request(self, method, url, body=None, headers=None, form=None):
        site = PORTAL if url.startswith(PORTAL) else SIGN_IN
        headers = dict(headers or {})
        data = None
        if form is not None:
            data = urllib.parse.urlencode(form).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        elif body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if self.jar[site]:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.jar[site].items())
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            response = OPENER.open(req, timeout=30)
        except urllib.error.HTTPError as error:
            response = error
        raw = response.read()
        for line in response.headers.get_all("Set-Cookie") or []:
            name, _, rest = line.partition("=")
            value = rest.split(";", 1)[0]
            if "max-age=0" in line.lower() or "expires=thu, 01 jan 1970" in line.lower():
                self.jar[site].pop(name.strip(), None)
            else:
                self.jar[site][name.strip()] = value
        text = raw.decode("utf-8", "replace")
        if site == PORTAL:
            SEEN_BODIES.append(text + json.dumps(dict(response.headers)))
        return response.status, response.headers, text

    def json(self, method, path, body=None, csrf=True):
        headers = {"Accept": "application/json"}
        if csrf and method != "GET" and "ifp_eu_csrf" in self.jar[PORTAL]:
            headers["X-CSRFToken"] = self.jar[PORTAL]["ifp_eu_csrf"]
        status, _, text = self.request(method, PORTAL + path, body=body, headers=headers)
        try:
            return status, json.loads(text)
        except ValueError:
            return status, {"raw": text[:200]}

    def sign_in(self, username):
        status, headers, _ = self.request("GET", PORTAL + "/api/v1/auth/login?next=/ask")
        location = headers.get("Location", "")
        check(status == 302 and location.startswith(SIGN_IN + "/realms/ifp/protocol/openid-connect/auth?"),
              f"{username}: login sends the browser to Keycloak on 8082 ({status} {location[:60]})")
        status, _, page = self.request("GET", location)
        match = re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', page) or re.search(
            r'<form[^>]*action="([^"]+)"[^>]*id="kc-form-login"', page)
        check(status == 200 and match is not None, f"{username}: Keycloak's sign-in page is shown")
        if not match:
            return
        action = html.unescape(match.group(1))
        status, headers, _ = self.request("POST", action, form={"username": username, "password": f"demo-{username}", "credentialId": ""})
        callback = headers.get("Location", "")
        check(status == 302 and callback.startswith(PORTAL + "/api/v1/auth/callback?"), f"{username}: Keycloak sends the browser back")
        status, headers, _ = self.request("GET", callback)
        check(status == 302 and headers.get("Location") == "/ask", f"{username}: callback signs in and goes to /ask ({status} {headers.get('Location')})")
        check("ifp_eu_session" in self.jar[PORTAL] and "ifp_eu_csrf" in self.jar[PORTAL], f"{username}: session and CSRF cookies are set")

    def events(self, path):
        """Reads the event stream to its end; returns [(kind, data)]."""
        req = urllib.request.Request(PORTAL + path, headers={
            "Accept": "text/event-stream", "Cookie": "; ".join(f"{k}={v}" for k, v in self.jar[PORTAL].items())})
        try:
            response = OPENER.open(req, timeout=60)
        except urllib.error.HTTPError as error:
            return error.status, []
        out, kind = [], None
        for raw in response:
            line = raw.decode().rstrip("\n")
            if line.startswith("event: "):
                kind = line[7:]
            elif line.startswith("data: "):
                out.append((kind, json.loads(line[6:])))
                SEEN_BODIES.append(line)
                if kind == "done":
                    break
        return response.status, out


def check(ok, what):
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    if not ok:
        FAILED.append(what)


def turn_body(**change):
    body = {"question": QUESTION, "context_id": "eu-m001", "conversation_id": None, "agent": "risk",
            "time": {"mode": "latest"}, "shown_model_routes": ["local"], "build_if_missing": False, "cross_region": None}
    body.update(change)
    return body


def wait_ready():
    for _ in range(90):
        try:
            status, _, text = Browser().request("GET", PORTAL + "/api/readyz")
            if status == 200:
                return
        except OSError:
            pass
        time.sleep(2)
    print("the portal did not become ready", flush=True)


def main() -> int:
    wait_ready()
    rob = Browser()

    status, me = rob.json("GET", "/api/v1/me")
    check(status == 200 and me.get("signed_in") is False and "ifp_eu_csrf" in rob.jar[PORTAL], "me without a session: not signed in, CSRF cookie set")
    status, body = rob.json("GET", "/api/v1/contexts")
    check(status == 401 and body["error"]["code"] == "unauthenticated", "contexts without a session cookie: 401")
    status, body = rob.json("POST", "/api/v1/turns", turn_body())
    check(status == 401, "a turn without a session cookie: 401")

    rob.sign_in("rob.risk")
    status, me = rob.json("GET", "/api/v1/me")
    check(status == 200 and me["signed_in"] and me["user"]["username"] == "rob.risk" and me["user"]["job_roles"] == ["risk-analyst"],
          "me: signed in as rob.risk, risk analyst")
    status, contexts = rob.json("GET", "/api/v1/contexts")
    items = {i["context_id"]: i for i in contexts.get("items", [])}
    check(status == 200 and "eu-m001" in items and [a["agent"] for a in items["eu-m001"]["agents"]] == ["risk"],
          f"contexts: eu-m001 with the Risk agent ({sorted(items)})")

    status, body = rob.json("POST", "/api/v1/turns", turn_body(), csrf=False)
    check(status == 403 and body["error"]["code"] == "csrf_failed", "a turn without the CSRF header: 403 csrf_failed")
    forged = Browser()
    forged.jar[PORTAL] = {"ifp_eu_session": "A" * 43, "ifp_eu_csrf": rob.jar[PORTAL]["ifp_eu_csrf"]}
    status, body = forged.json("POST", "/api/v1/turns", turn_body())
    check(status == 401, "a turn with a forged session cookie: 401")
    status, body = rob.json("POST", "/api/v1/turns", turn_body(context_id="eu-public"))
    check(status == 403 and body["error"]["code"] == "not_entitled", f"a wall scope rob does not hold: 403 not_entitled ({status} {body})")
    status, body = rob.json("POST", "/api/v1/turns", turn_body(agent="client"))
    check(status == 403 and body["error"]["code"] == "policy_denied", f"an agent rob may not use: 403 policy_denied ({status})")

    status, turn = rob.json("POST", "/api/v1/turns", turn_body())
    check(status == 201 and turn.get("route", {}).get("agent") == "risk" and turn.get("title", "").startswith("Risk agent - Mandate M-EU-001 (EU)"),
          f"the demo question: 201, routed to the Risk agent, titled ({status})")
    turn_id = turn.get("turn_id", "trn_x")
    status, events = rob.events(turn.get("events_url", f"/api/v1/turns/{turn_id}/events"))
    kinds = [k for k, _ in events]
    check(status == 200 and kinds[:2] == ["status", "route"] and kinds[-1] == "done", f"the event stream is relayed to done ({kinds})")
    text = next((d["text"] for k, d in events if k == "text"), "")
    receipt = next((d for k, d in events if k == "receipt"), {})
    check("Momentum" in text and receipt.get("model", {}).get("engine") == "stub", "the stream carries the stub model's answer and receipt")
    status, after = rob.events(f"/api/v1/turns/{turn_id}/events?after=10")
    check(status == 200 and after and after[0][1]["seq"] == 11, "resume with after=10 starts at event 11")

    status, read = rob.json("GET", f"/api/v1/turns/{turn_id}")
    filed = read.get("turn", {})
    check(status == 200 and filed.get("status") == "answered" and filed.get("answer", {}).get("text") == text
          and filed.get("receipt", {}).get("audit_ref") == receipt.get("audit_ref"), "the filed answer is read back with its receipt")

    clara = Browser()
    clara.sign_in("clara.client")
    status, body = clara.json("GET", f"/api/v1/turns/{turn_id}")
    check(status == 404 and body["error"]["code"] == "not_found", "another person cannot read rob's turn: 404")
    status, _ = clara.events(f"/api/v1/turns/{turn_id}/events")
    check(status == 404, "another person cannot read rob's events: 404")
    status, body = clara.json("POST", "/api/v1/turns", turn_body(context_id="eu-m002", agent="client"))
    check(status == 403 and body["error"]["code"] == "not_entitled", "clara asking in a mandate she does not hold: 403")

    session_cookie = rob.jar[PORTAL]["ifp_eu_session"]
    status, body = rob.json("POST", "/api/v1/auth/logout", csrf=False)
    check(status == 403, "sign-out without the CSRF header: 403")
    status, body = rob.json("POST", "/api/v1/auth/logout")
    check(status == 200 and body == {"signed_out": True, "redirect_to": "/signin"}, "sign-out: 200")
    stale = Browser()
    stale.jar[PORTAL] = {"ifp_eu_session": session_cookie}
    status, _ = stale.json("GET", f"/api/v1/turns/{turn_id}")
    check(status == 401, "the old session cookie after sign-out: 401")

    jwt_shape = re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.")
    leaks = [m.group(0)[:40] for b in SEEN_BODIES for m in [jwt_shape.search(b)] if m]
    check(not leaks, f"no token reached the browser (no JWT in any body or header) {leaks[:2]}")
    print(f"{len(FAILED)} failed", flush=True)
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
