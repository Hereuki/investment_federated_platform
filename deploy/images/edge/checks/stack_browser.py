"""The front-door cases of the running platform that need a signed-in browser (EDG-11, EDG-12).

Fed to Python after portal/api/checks/browser.py (one stream on stdin) by checks/stack_check.sh,
in a throw-away container in the network view of `edge`: http://localhost:8080 and :8082 are
the front door, as for a person's browser on the host.

    EDG-12  sign in on 8080: the session cookie is HttpOnly, SameSite=Lax, Path=/api, without
            Secure (the demo setting); so is the sign-in cookie; the CSRF cookie is readable
    EDG-11  the event stream of the slice question through the door: every event is read when
            it arrives; the status events arrive while the run is still going, before `done`
            (edge.md E22); the stream is not compressed
    EDG-10  a US session cookie sent to port 8080 does not sign anyone in there

One line "ok" or "FAIL" per check; exit code 0 only when every check is ok.
"""

import json
import sys

QUESTION = "Which factor exposures moved most this week in mandate M-EU-001?"
failures = 0


def check(what, holds, detail=""):
    global failures
    if not holds:
        failures += 1
    print(f"{'ok   ' if holds else 'FAIL '} {what}{(' - ' + str(detail)) if detail else ''}")
    sys.stdout.flush()


def attributes(raw):
    parts = [p.strip() for p in raw.split(";")]
    name, _, value = parts[0].partition("=")
    flags = {}
    for part in parts[1:]:
        key, _, val = part.partition("=")
        flags[key.lower()] = val
    return name, value, flags


rob = Browser()
signed = rob.sign_in("rob.risk")
check(f"EDG-12: rob.risk signs in on 8080 through the door: {' -> '.join(f'{s}:{c}' for s, c in signed['steps'])}",
      signed["landed"] == "/ask")
seen = {}
for url, raw in rob.set_cookies:
    name, value, flags = attributes(raw)
    if value.strip('"') and flags.get("max-age") != "0":  # the cookie as set, not its deletion
        seen.setdefault(name, flags)
session = seen.get("ifp_eu_session", {})
check("EDG-12: the cookie ifp_eu_session is HttpOnly", "httponly" in session, session)
check("EDG-12: ifp_eu_session is SameSite=Lax", session.get("samesite", "").lower() == "lax", session.get("samesite"))
check("EDG-12: ifp_eu_session has Path=/api (never sent to Keycloak's pages)", session.get("path") == "/api", session.get("path"))
check("EDG-12: ifp_eu_session has no Secure flag in the demo setting (plain HTTP)", "secure" not in session)
login = seen.get("ifp_eu_login", {})
check("EDG-12: the sign-in cookie ifp_eu_login is HttpOnly, Lax, without Secure",
      "httponly" in login and login.get("samesite", "").lower() == "lax" and "secure" not in login, login)
csrf = seen.get("ifp_eu_csrf", {})
check("EDG-12: the CSRF cookie ifp_eu_csrf is readable by the page (not HttpOnly), Lax, without Secure",
      csrf and "httponly" not in csrf and csrf.get("samesite", "").lower() == "lax" and "secure" not in csrf, csrf)

# ---- EDG-11: the stream of a real question, line by line, with the time each line arrived.
contexts = rob.api("GET", "/api/v1/contexts").json().get("items", [])
context = next((c for c in contexts if c["context_id"] == "eu-m001"), None)
body = {"question": QUESTION, "context_id": "eu-m001", "conversation_id": None, "agent": "automatic",
        "time": {"mode": "latest"}, "shown_model_routes": sorted(set(context["automatic_model_routes"])) if context else [],
        "build_if_missing": False, "cross_region": None}
made = rob.api("POST", "/api/v1/turns", body)
check(f"EDG-11: POST /api/v1/turns through the door answered {made.status}", made.status == 201, made.text()[:200])
if made.status == 201:
    answer, lines = rob.stream(made.json()["events_url"])
    check(f"EDG-11: the stream answers {answer.status} {answer.header('Content-Type')}, encoding "
          f"{answer.header('Content-Encoding') or 'none'}",
          answer.status == 200 and (answer.header("Content-Type") or "").startswith("text/event-stream")
          and not answer.header("Content-Encoding"))
    events = []  # (arrival, kind)
    kind = None
    for at, line in lines:
        text = line.decode("utf-8", "replace").rstrip("\n")
        if text.startswith("event: "):
            kind = text[7:]
        elif text.startswith("data: ") and kind:
            code = ""
            if kind == "status":
                try:
                    code = ":" + json.loads(text[6:]).get("code", "")
                except ValueError:
                    pass
            events.append((at, kind + code))
            kind = None
    if events:
        start = events[0][0]
        timeline = ", ".join(f"{name} +{(at - start) * 1000:.0f} ms" for at, name in events)
        print(f"      | {timeline}")
        done = next((at for at, name in events if name == "done"), None)
        statuses = [at for at, name in events if name.startswith("status:")]
        check("EDG-11: the stream ends with done", done is not None)
        check("EDG-11: the status events arrive while the run is still going, before done (not held back)",
              done is not None and statuses and min(statuses) < done and done - min(statuses) >= 0.05,
              f"first status {((done or 0) - (min(statuses) if statuses else 0)) * 1000:.0f} ms before done")
        distinct = len({round(at, 2) for at, _ in events})
        check("EDG-11: the events were read at different moments, not as one block",
              distinct >= 3, f"{distinct} moments for {len(events)} events")
    else:
        check("EDG-11: the stream carries events", False)

# ---- EDG-10: a US session sent to port 8080 is not taken there.
other = Browser()
other.sign_in("ulf.risk", cell="us")
us_cookie = other.cookie("ifp_us_session")
check("EDG-10: ulf.risk holds a US session cookie after signing in on 8081", bool(us_cookie))
plain = Browser()
plain.cookies[("ifp_us_session", "/api")] = (us_cookie or "x", {})
me = plain.api("GET", "/api/v1/me").json()
check("EDG-10: that cookie sent to port 8080 signs nobody in at the EU portal", me.get("signed_in") is False and me.get("cell") == "eu", me)
plain.cookies[("ifp_eu_session", "/api")] = (us_cookie or "x", {})
me = plain.api("GET", "/api/v1/me").json()
check("EDG-10: nor renamed as an EU cookie (the EU portal does not know the US session)", me.get("signed_in") is False, me.get("signed_in"))
rob.api("POST", "/api/v1/auth/logout")
other.api("POST", "/api/v1/auth/logout", cell="us")

print("front door, signed-in checks: all ok" if failures == 0 else f"front door, signed-in checks: {failures} FAIL")
sys.exit(0 if failures == 0 else 1)
