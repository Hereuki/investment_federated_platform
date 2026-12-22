"""The end-to-end demo, driven the way a browser drives it, through the front door.

Sign in as the demo risk analyst of the EU cell on Keycloak's own page, pick the Risk agent and
the working context eu-m001, ask the demo question, follow the event stream to its end and read
the turn back. Then the refusals that guard this path: a wall scope the person does not hold,
an agent the person's role may not use, another person reading the turn.

Runs in the network view of the front door (tests/demo/compose.yaml), so http://localhost:8080
and http://localhost:8082 are the same addresses a browser on the host uses.
Standard library only. Prints one line per check; exit code 0 when every check holds.
The last line is "RESULT <json>" with the turn id and the receipt reference, for check.sh.
"""

import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

PORTAL = os.environ.get("DEMO_PORTAL", "http://localhost:8080")
SIGN_IN = os.environ.get("DEMO_SIGN_IN", "http://localhost:8082")
QUESTION = "Which factor exposures moved most this week in mandate M-EU-001?"
USER = "rob.risk"
TURN_SECONDS = int(os.environ.get("DEMO_TURN_SECONDS", "240"))
FAILED: list[str] = []


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


OPENER = urllib.request.build_opener(NoRedirect, urllib.request.ProxyHandler({}))


def check(ok, what):
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    if not ok:
        FAILED.append(what)
    return ok


class Browser:
    """Cookies per site, as a browser keeps them for localhost:8080 and localhost:8082."""

    def __init__(self):
        self.jar: dict[str, dict[str, str]] = {PORTAL: {}, SIGN_IN: {}}

    def request(self, method, url, body=None, headers=None, form=None, timeout=60):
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
            response = OPENER.open(req, timeout=timeout)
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
        return response.status, response.headers, raw.decode("utf-8", "replace")

    def json(self, method, path, body=None):
        headers = {"Accept": "application/json"}
        csrf = next((v for k, v in self.jar[PORTAL].items() if k.endswith("_csrf")), None)
        if method != "GET" and csrf:
            headers["X-CSRFToken"] = csrf
        status, _, text = self.request(method, PORTAL + path, body=body, headers=headers)
        try:
            return status, json.loads(text)
        except ValueError:
            return status, {"raw": text[:300]}

    def sign_in(self, username):
        """The authorization code flow as a browser runs it: portal, Keycloak's form, back."""
        self.json("GET", "/api/v1/me")  # the CSRF cookie, as the web page gets it first
        status, headers, _ = self.request("GET", PORTAL + "/api/v1/auth/login?next=/ask")
        location = headers.get("Location", "")
        if not check(status == 302 and location.startswith(SIGN_IN + "/realms/ifp/protocol/openid-connect/auth?"),
                     f"{username}: the portal sends the browser to the sign-in page ({status})"):
            return False
        status, _, page = self.request("GET", location)
        match = re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', page) or re.search(
            r'<form[^>]*action="([^"]+)"[^>]*id="kc-form-login"', page)
        if not check(status == 200 and match is not None, f"{username}: Keycloak's sign-in form is shown"):
            return False
        status, headers, _ = self.request("POST", html.unescape(match.group(1)), form={
            "username": username, "password": f"demo-{username}", "credentialId": ""})
        callback = headers.get("Location", "")
        if not check(status == 302 and callback.startswith(PORTAL + "/api/v1/auth/callback?"),
                     f"{username}: the password is accepted and the browser goes back to the portal"):
            return False
        status, headers, _ = self.request("GET", callback)
        return check(status == 302 and any(k.endswith("_session") for k in self.jar[PORTAL]),
                     f"{username}: signed in, session cookie set ({status} -> {headers.get('Location')})")

    def events(self, path):
        """Reads the event stream to its end; returns (status, [(kind, data)])."""
        req = urllib.request.Request(PORTAL + path, headers={
            "Accept": "text/event-stream",
            "Cookie": "; ".join(f"{k}={v}" for k, v in self.jar[PORTAL].items())})
        try:
            response = OPENER.open(req, timeout=TURN_SECONDS)
        except urllib.error.HTTPError as error:
            return error.status, []
        out, kind = [], None
        for raw in response:
            line = raw.decode().rstrip("\n")
            if line.startswith("event: "):
                kind = line[7:]
            elif line.startswith("data: "):
                out.append((kind, json.loads(line[6:])))
                if kind == "done":
                    break
        return response.status, out


def turn_body(**change):
    body = {"question": QUESTION, "context_id": "eu-m001", "conversation_id": None, "agent": "risk",
            "time": {"mode": "latest"}, "shown_model_routes": ["local"], "build_if_missing": False,
            "cross_region": None}
    body.update(change)
    return body


def first_fact(evidence):
    """The first fact of the first evidence envelope, as a flat dict of its values."""
    for item in evidence:
        envelope = item.get("envelope") or {}
        for fact in envelope.get("facts") or []:
            return fact
    return {}


def same_number(value, expected):
    try:
        return abs(float(value) - float(expected)) < 1e-9
    except (TypeError, ValueError):
        return False


def wait_ready():
    for _ in range(150):
        try:
            status, _, _ = Browser().request("GET", PORTAL + "/api/readyz", timeout=10)
            if status == 200:
                return True
        except OSError:
            pass
        time.sleep(2)
    return False


def main() -> int:
    if not check(wait_ready(), "the portal answers ready on " + PORTAL):
        return 1
    started = time.monotonic()

    rob = Browser()
    if not rob.sign_in(USER):
        print(f"{len(FAILED)} failed", flush=True)
        return 1
    status, me = rob.json("GET", "/api/v1/me")
    check(status == 200 and me.get("signed_in") and me["user"]["username"] == USER, "me: signed in as rob.risk")
    status, contexts = rob.json("GET", "/api/v1/contexts")
    items = {i["context_id"]: i for i in contexts.get("items", [])}
    agents = [a.get("agent") for a in items.get("eu-m001", {}).get("agents", [])]
    check(status == 200 and "risk" in agents, f"working contexts: eu-m001 offers the Risk agent ({sorted(items)})")

    # ---- the demo question
    status, turn = rob.json("POST", "/api/v1/turns", turn_body())
    check(status == 201 and turn.get("route", {}).get("agent") == "risk",
          f"the question is accepted and routed to the Risk agent ({status} {str(turn)[:200]})")
    turn_id = turn.get("turn_id", "trn_none")
    status, events = rob.events(turn.get("events_url") or f"/api/v1/turns/{turn_id}/events")
    kinds = [k for k, _ in events]
    check(status == 200 and kinds and kinds[-1] == "done", f"the event stream runs to done ({kinds})")
    errors = [d for k, d in events if k == "error"]
    check(not errors, f"no error event ({errors[:1]})")
    receipt = next((d for k, d in events if k == "receipt"), {})
    model = receipt.get("model") or {}
    check(model.get("engine") == "stub", f"the answer was made on the stub model route ({model})")

    status, read = rob.json("GET", f"/api/v1/turns/{turn_id}")
    filed = read.get("turn", read)
    check(status == 200 and filed.get("status") == "answered", f"the turn is read back as answered ({status} {filed.get('status')})")
    answer = (filed.get("answer") or {}).get("text") or ""
    fact = first_fact(filed.get("evidence") or [])
    values = fact.get("values") or {}
    seen = {k: values.get(k) for k in ("factor", "weekly_change", "previous_value", "exposure_value")}
    check(values.get("factor") == "FAC-MOMENTUM" and same_number(values.get("weekly_change"), "-0.12")
          and same_number(values.get("previous_value"), "-0.19") and same_number(values.get("exposure_value"), "-0.31"),
          f"the first fact is Momentum, change -0.12 from -0.19 to -0.31 ({seen})")
    check(fact.get("provenance", {}).get("data_product") == "derived.factor_exposures",
          "the first fact comes from the data product derived.factor_exposures")
    check("Momentum" in answer or "MOMENTUM" in answer, f"the answer text names Momentum ({answer[:200]!r})")
    ref = (filed.get("receipt") or {}).get("audit_ref")
    check(bool(ref) and ref == receipt.get("audit_ref"), f"the filed turn carries the receipt of the stream ({ref})")
    seconds = round(time.monotonic() - started, 1)
    print(f"INFO sign-in to filed answer: {seconds} s", flush=True)
    print(f"INFO answer: {answer}", flush=True)

    # ---- refusals
    clara = Browser()
    if clara.sign_in("clara.client"):
        status, body = clara.json("GET", f"/api/v1/turns/{turn_id}")
        check(status == 404, f"clara.client cannot read rob.risk's turn ({status})")
        status, _ = clara.events(f"/api/v1/turns/{turn_id}/events")
        check(status == 404, f"clara.client cannot read rob.risk's event stream ({status})")
        status, body = clara.json("POST", "/api/v1/turns", turn_body())
        code = (body.get("error") or {}).get("code")
        check(status == 403, f"clara.client (client manager) asking the Risk agent is refused ({status} {code})")
    gina = Browser()
    if gina.sign_in("gina.global"):
        status, body = gina.json("POST", "/api/v1/turns", turn_body(context_id="eu-m002"))
        code = (body.get("error") or {}).get("code")
        check(status == 403 and code == "not_entitled",
              f"gina.global asking in eu-m002, a wall scope she does not hold, is refused ({status} {code})")

    print(f"{len(FAILED)} failed", flush=True)
    print("RESULT " + json.dumps({"turn_id": turn_id, "receipt_ref": ref, "failed": len(FAILED)}), flush=True)
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
