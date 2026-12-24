"""Front-door check of the running platform (written for the skeleton). Standard library only.

It runs in a container that shares the network view of "edge" (tests/skeleton/compose.yaml,
service "front-door"), so it uses the same addresses as a person at the keyboard:
http://localhost:8080, :8081 and :8082.

    docker compose -f tests/skeleton/compose.yaml up --build front-door

What it shows:
- both portals serve the web application, and /api/ reaches that cell's portal: /api/v1/me says
  "not signed in", a path that needs a session answers 401;
- the sign-in door serves realm "ifp" and nothing else (no admin console, no master realm);
- a demo user of each cell signs in on the real sign-in page (authorisation code with PKCE,
  then the code is swapped for tokens with the portal's demo client secret);
- a wrong password is refused.

The users, passwords and client secrets below are DEMO values (docs/contracts/tokens.md,
section 7, and docs/contracts/demo-world.md, section 4). They protect synthetic data only.
A changed client secret is read from IFP_KC_SECRET_PORTAL_EU / IFP_KC_SECRET_PORTAL_US.

Exit code 0 when every check holds, 1 otherwise.
"""

import base64
import hashlib
import html
import json
import os
import re
import secrets
import sys
import urllib.error
import urllib.parse
import urllib.request

SIGN_IN = "http://localhost:8082"
REALM = SIGN_IN + "/realms/ifp"
CELLS = {
    "eu": {"portal": "http://localhost:8080", "user": "rob.risk",
           "secret": os.environ.get("IFP_KC_SECRET_PORTAL_EU") or "demo-portal-eu-secret"},
    "us": {"portal": "http://localhost:8081", "user": "uma.research",
           "secret": os.environ.get("IFP_KC_SECRET_PORTAL_US") or "demo-portal-us-secret"},
}
TIMEOUT_SECONDS = 15

failures = 0


def check(what: str, holds: bool, detail: str = "") -> None:
    global failures
    failures += 0 if holds else 1
    print(f"{'ok  ' if holds else 'FAIL'}  {what}{('  [' + detail + ']') if detail and not holds else ''}")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


# No proxy: the doors are on this container's own loopback. No redirects are followed.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


def fetch(url: str, *, data: dict | None = None, headers: dict | None = None, cookies: dict | None = None):
    """(status, headers, body text). An HTTP error status is an answer, not an exception.

    "cookies" is a plain name -> value store: it is sent with the request and takes up the
    cookies of the answer. Keycloak marks its cookies "Secure" also on http://localhost,
    because browsers treat localhost as a secure place and send them back. The cookie store
    of the Python standard library does not, so the few cookies are kept by hand here.
    """
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    request = urllib.request.Request(url, data=body, headers=dict(headers or {}))
    if cookies:
        request.add_header("Cookie", "; ".join(f"{name}={value}" for name, value in cookies.items()))
    try:
        with _OPENER.open(request, timeout=TIMEOUT_SECONDS) as response:
            status, answer, text = response.status, response.headers, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        status, answer, text = error.code, error.headers, error.read().decode("utf-8", "replace")
    except OSError as error:
        return 0, {}, str(error)
    if cookies is not None:
        for line in answer.get_all("Set-Cookie") or []:
            name, _, value = line.split(";", 1)[0].partition("=")
            cookies[name.strip()] = value.strip()
    return status, answer, text


def is_error_body(text: str, code: str) -> bool:
    try:
        return json.loads(text)["error"]["code"] == code
    except (ValueError, KeyError, TypeError):
        return False


def pages() -> None:
    for cell, settings in CELLS.items():
        portal = settings["portal"]
        status, _, text = fetch(portal + "/")
        check(f"{cell}: {portal}/ serves the web application", status == 200 and 'id="root"' in text, str(status))
        status, _, _ = fetch(portal + "/healthz")
        check(f"{cell}: {portal}/healthz answers 200", status == 200, str(status))
        status, _, text = fetch(portal + "/api/healthz")
        ok = status == 200 and json.loads(text).get("cell") == cell if status == 200 else False
        check(f"{cell}: {portal}/api/healthz is answered by the portal of cell {cell}", ok, str(status))
        status, _, _ = fetch(portal + "/api/readyz")
        check(f"{cell}: {portal}/api/readyz answers 200", status == 200, str(status))
        status, _, text = fetch(portal + "/api/v1/me")
        me = json.loads(text) if status == 200 else {}
        check(f"{cell}: {portal}/api/v1/me answers: not signed in, cell {cell}",
              me.get("signed_in") is False and me.get("cell") == cell, f"{status} {text[:80]}")
        status, _, text = fetch(portal + "/api/v1/conversations")
        check(f"{cell}: {portal}/api/v1/conversations without a session answers 401 unauthenticated",
              status == 401 and is_error_body(text, "unauthenticated"), str(status))


def sign_in_door() -> None:
    status, _, _ = fetch(SIGN_IN + "/healthz")
    check(f"{SIGN_IN}/healthz answers 200", status == 200, str(status))
    status, _, text = fetch(REALM + "/.well-known/openid-configuration")
    issuer = json.loads(text).get("issuer") if status == 200 else None
    check("realm ifp is served and names itself " + REALM, issuer == REALM, f"{status} {issuer}")
    for path in ("/admin/", "/admin/master/console/", "/realms/master", "/realms/master/.well-known/openid-configuration"):
        status, _, _ = fetch(SIGN_IN + path)
        check(f"{SIGN_IN}{path} answers 404", status == 404, str(status))


def login_form(cell: str, jar) -> tuple[str | None, str, str]:
    """Open the sign-in page as the portal of the cell would. (form address, verifier, callback)."""
    settings = CELLS[cell]
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    callback = settings["portal"] + "/api/v1/auth/callback"
    query = urllib.parse.urlencode({
        "client_id": f"ifp-portal-{cell}", "redirect_uri": callback, "response_type": "code",
        "scope": "openid", "state": secrets.token_hex(8),
        "code_challenge": challenge, "code_challenge_method": "S256"})
    status, _, text = fetch(REALM + "/protocol/openid-connect/auth?" + query, cookies=jar)
    found = re.search(r'<form[^>]*\baction="([^"]+)"', text)
    address = html.unescape(found.group(1)) if status == 200 and found else None
    return address, verifier, callback


def sign_in(cell: str) -> None:
    settings = CELLS[cell]
    user = settings["user"]

    jar: dict = {}
    address, verifier, callback = login_form(cell, jar)
    check(f"{cell}: the sign-in page opens for client ifp-portal-{cell}",
          bool(address) and address.startswith(SIGN_IN + "/realms/ifp/"), str(address)[:60])
    if not address:
        return

    status, headers, _ = fetch(address, data={"username": user, "password": "not-the-password"}, cookies=jar)
    check(f"{cell}: a wrong password for {user} is refused (the sign-in page comes again, no code)",
          status == 200 and "code=" not in (headers.get("Location") or ""), str(status))

    jar: dict = {}
    address, verifier, callback = login_form(cell, jar)
    status, headers, _ = fetch(address, data={"username": user, "password": "demo-" + user}, cookies=jar)
    location = headers.get("Location") or ""
    code = urllib.parse.parse_qs(urllib.parse.urlsplit(location).query).get("code", [None])[0]
    check(f"{cell}: {user} signs in and is sent back to the portal with a code",
          status == 302 and location.startswith(callback + "?") and bool(code), f"{status} {location[:60]}")
    if not code:
        return

    basic = base64.b64encode(f"ifp-portal-{cell}:{settings['secret']}".encode()).decode()
    status, _, text = fetch(REALM + "/protocol/openid-connect/token",
                            data={"grant_type": "authorization_code", "code": code,
                                  "code_verifier": verifier, "redirect_uri": callback},
                            headers={"Authorization": "Basic " + basic})
    claims = {}
    if status == 200:
        part = json.loads(text)["access_token"].split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    check(f"{cell}: the code is swapped for a token of {user}, issued by {REALM}",
          claims.get("preferred_username") == user and claims.get("iss") == REALM,
          f"{status} {claims.get('preferred_username')} {claims.get('iss')}")


def main() -> int:
    pages()
    sign_in_door()
    for cell in CELLS:
        sign_in(cell)
    print(f"front door: {'all checks hold' if not failures else str(failures) + ' check(s) FAILED'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
