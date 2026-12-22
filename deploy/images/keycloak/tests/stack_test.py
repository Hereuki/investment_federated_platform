"""KCK cases against the running platform (levels L3 and L4), run by tests/stack.sh.

This runs in the signin-test image, in the network view of the platform's front door
(docker run --network container:<edge>), so it reaches the two portals and the sign-in pages
the way a browser does: http://localhost:8080, :8081, :8082. The client secrets are the
platform's (the demo defaults of docs/contracts/tokens.md, section 7, unless changed).

    --printed-logins   KCK-17: the banner of the running welcome job comes on stdin; every
                       login it prints signs in, with exactly that person's groups.
    --portal           KCK-16 and KCK-11 through the EU portal. They need the real portal
                       (branch 22) and session service (branch 17): expected to fail until then.

The cases that look at networks and ports (KCK-12 to KCK-15) need Docker and are in stack.sh.
"""

from __future__ import annotations

import html
import json
import re
import sys
import urllib.parse

import signin_test as kc
from signin_test import check, finish, request, xfail

PORTAL = {"eu": ("localhost", 8080), "us": ("localhost", 8081)}
UNTIL_PORTAL = "22 feat/portal-django-bff (with 17 feat/access-session-service)"


def printed_logins() -> int:
    print("== KCK-17: every login the running welcome job printed signs in")
    text = sys.stdin.read()
    rows = kc.printed_logins(text)
    data = kc.render_realm.load_demo_users()
    check("KCK-17", "the banner lists every demo user, in order",
          [row["username"] for row in rows] == [user["username"] for user in data["users"]],
          str([row["username"] for row in rows]))
    kc.sign_in_printed_logins("KCK-17", rows, data)
    return finish()


# --------------------------------------------------------------------------- through the portal


def portal_sign_in(cell: str, username: str, password: str, keycloak_cookies: dict) -> dict:
    """The portal's own sign-in (docs/contracts/api/portal.md, section 4): the browser goes to
    /api/v1/auth/login, Keycloak, back to /api/v1/auth/callback. Returns
    {"portal_cookies", "password_asked"} or {"error"}."""
    portal_cookies: dict = {}
    status, headers, _ = request("GET", "/api/v1/auth/login?next=/", cookies=portal_cookies, to=PORTAL[cell])
    if status not in (302, 303):
        return {"error": f"portal login answered {status}"}
    status, headers, body = request("GET", kc.path_of(headers["location"]), cookies=keycloak_cookies)
    password_asked = False
    if status == 200:
        match = re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', body)
        if not match:
            return {"error": "no login form"}
        password_asked = True
        status, headers, body = request(
            "POST", kc.path_of(html.unescape(match.group(1))),
            form={"username": username, "password": password, "credentialId": ""}, cookies=keycloak_cookies,
        )
    if status not in (302, 303):
        return {"error": f"Keycloak answered {status}"}
    callback = urllib.parse.urlsplit(headers["location"])
    if (callback.hostname, callback.port) != PORTAL[cell]:
        return {"error": f"sent back to {headers['location']}"}
    status, headers, _ = request("GET", callback.path + "?" + callback.query, cookies=portal_cookies, to=PORTAL[cell])
    if status not in (302, 303):
        return {"error": f"portal callback answered {status}"}
    return {"portal_cookies": portal_cookies, "password_asked": password_asked}


def portal_contexts(cell: str, portal_cookies: dict) -> list[str]:
    status, _, body = request("GET", "/api/v1/contexts", cookies=portal_cookies, to=PORTAL[cell])
    if status != 200:
        return []
    return [context.get("id") for context in json.loads(body).get("contexts", [])]


def portal_cases() -> int:
    print("== KCK-16: one sign-in, two portals (L4)")
    keycloak_cookies: dict = {}
    first = portal_sign_in("eu", "gina.global", "demo-gina.global", keycloak_cookies)
    second = portal_sign_in("us", "gina.global", "demo-gina.global", keycloak_cookies) if "error" not in first else first
    holds = (
        "error" not in first and first["password_asked"]
        and "error" not in second and not second["password_asked"]
        and first["portal_cookies"] != second["portal_cookies"]
    )
    report("KCK-16", "gina.global signs in at the EU portal, then the US portal asks no password and has its own session",
           holds, first, second)

    print("== KCK-11: a removed mandate group is no longer offered (L3)")
    # The full case: sign in as rob.risk, see eu-m002 offered; an operator removes him from
    # /mandates/M-EU-002 (temporary administrator, contract 9.5); after at most 300 seconds
    # eu-m002 is no longer offered and a question in it is refused (not_entitled). The first
    # half is checked here; the second needs the operator step and waits 300 seconds, and is
    # written up as the operator check K15 of the contract.
    session = portal_sign_in("eu", "rob.risk", "demo-rob.risk", {})
    offered = portal_contexts("eu", session["portal_cookies"]) if "error" not in session else []
    report("KCK-11", "rob.risk is offered eu-m001 and eu-m002 before the change",
           {"eu-m001", "eu-m002"} <= set(offered), session, {"offered": offered})
    return finish()


def report(case: str, what: str, holds: bool, *details) -> None:
    """These cases are marked expected to fail until the portal exists. When one holds, it is
    printed as XPASS: then the mark is to be removed and it becomes a plain check."""
    if holds:
        print(f"  XPASS {case}: {what} (remove the expected-to-fail mark)")
        kc.passed += 1
    else:
        xfail(case, f"{what} {str(details)[:200]}", UNTIL_PORTAL)


if __name__ == "__main__":
    option = sys.argv[1] if len(sys.argv) > 1 else ""
    phases = {"--printed-logins": printed_logins, "--portal": portal_cases}
    if option not in phases:
        raise SystemExit(f"unknown option {option!r}; one of {', '.join(phases)}")
    sys.exit(phases[option]())
