"""Sign-in test of ifp/keycloak against a running Keycloak (compose.test.yaml).

The test container shares the network of the front door, so it uses the same
addresses as a person's browser: http://localhost:8082 for sign-in.

Standard library only (plus the demo users file read through render_realm).
The case numbers are those of TESTPLAN.md.
"""

from __future__ import annotations

import base64
import hashlib
import html
import http.client
import json
import os
import re
import secrets
import sys
import time
import urllib.parse
import uuid

sys.path.insert(0, "/opt/ifp/tools")
import render_realm  # noqa: E402

SIGNIN = ("localhost", 8082)
REALM_PATH = "/realms/ifp"
ISSUER = "http://localhost:8082/realms/ifp"
SECRETS = {
    "ifp-portal-eu": os.environ["IFP_KC_SECRET_PORTAL_EU"],
    "ifp-portal-us": os.environ["IFP_KC_SECRET_PORTAL_US"],
    "sys-sample-dashboard": os.environ["IFP_KC_SECRET_SYS_SAMPLE_DASHBOARD"],
}
REDIRECT = {
    "ifp-portal-eu": "http://localhost:8080/api/v1/auth/callback",
    "ifp-portal-us": "http://localhost:8081/api/v1/auth/callback",
}

passed = 0
failed = 0


def check(case: str, what: str, condition: bool, detail: str = "") -> bool:
    global passed, failed
    if condition:
        passed += 1
        print(f"  ok    {case}: {what}")
    else:
        failed += 1
        print(f"  FAIL  {case}: {what} {detail}")
    return bool(condition)


# --------------------------------------------------------------------------- small HTTP client


def request(method: str, path: str, *, form: dict | None = None, cookies: dict | None = None, headers: dict | None = None):
    """One request to the sign-in address. Returns (status, headers, body text). Follows nothing."""
    connection = http.client.HTTPConnection(*SIGNIN, timeout=20)
    send_headers = dict(headers or {})
    body = None
    if form is not None:
        body = urllib.parse.urlencode(form)
        send_headers["Content-Type"] = "application/x-www-form-urlencoded"
    if cookies:
        send_headers["Cookie"] = "; ".join(f"{name}={value}" for name, value in cookies.items())
    connection.request(method, path, body=body, headers=send_headers)
    response = connection.getresponse()
    text = response.read().decode("utf-8", "replace")
    if cookies is not None:
        for header, value in response.getheaders():
            if header.lower() == "set-cookie":
                name, _, rest = value.partition("=")
                cookie_value = rest.split(";", 1)[0]
                if cookie_value:
                    cookies[name.strip()] = cookie_value
                else:
                    cookies.pop(name.strip(), None)
    result = (response.status, {k.lower(): v for k, v in response.getheaders()}, text)
    connection.close()
    return result


def path_of(url: str) -> str:
    """The path and query of a browser address on the sign-in port."""
    parts = urllib.parse.urlsplit(url)
    assert (parts.hostname, parts.port) == SIGNIN, f"not a sign-in address: {url}"
    return parts.path + ("?" + parts.query if parts.query else "")


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def b64url_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def claims_of(token: str) -> dict:
    return json.loads(b64url_decode(token.split(".")[1]))


def verify_rs256(token: str, jwks: dict) -> bool:
    """Check an RS256 signature with plain integer arithmetic (PKCS#1 v1.5, SHA-256)."""
    header_b64, payload_b64, signature_b64 = token.split(".")
    header = json.loads(b64url_decode(header_b64))
    if header.get("alg") != "RS256":
        return False
    key = next((k for k in jwks["keys"] if k.get("kid") == header.get("kid")), None)
    if key is None:
        return False
    n = int.from_bytes(b64url_decode(key["n"]), "big")
    e = int.from_bytes(b64url_decode(key["e"]), "big")
    size = (n.bit_length() + 7) // 8
    signature = int.from_bytes(b64url_decode(signature_b64), "big")
    encoded = pow(signature, e, n).to_bytes(size, "big")
    digest = hashlib.sha256(f"{header_b64}.{payload_b64}".encode()).digest()
    digest_info = bytes.fromhex("3031300d060960864801650304020105000420") + digest
    expected = b"\x00\x01" + b"\xff" * (size - len(digest_info) - 3) + b"\x00" + digest_info
    return encoded == expected


# --------------------------------------------------------------------------- the flows


def sign_in(client_id: str, username: str, password: str, *, pkce: bool = True, redirect_uri: str | None = None):
    """Authorization code flow through the standard login page.

    Returns a dict: {"tokens": ...} on success, otherwise {"error": ..., "status": ...}.
    """
    redirect_uri = redirect_uri or REDIRECT[client_id]
    verifier = b64url(secrets.token_bytes(48))
    state = secrets.token_hex(8)
    query = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid",
        "state": state,
    }
    if pkce:
        query["code_challenge"] = b64url(hashlib.sha256(verifier.encode()).digest())
        query["code_challenge_method"] = "S256"
    cookies: dict = {}
    status, headers, body = request(
        "GET", f"{REALM_PATH}/protocol/openid-connect/auth?" + urllib.parse.urlencode(query), cookies=cookies
    )
    if status in (302, 303):
        location = headers.get("location", "")
        params = urllib.parse.parse_qs(urllib.parse.urlsplit(location).query)
        return {"error": params.get("error", ["redirect"])[0], "status": status, "location": location}
    if status != 200:
        return {"error": "auth_page", "status": status, "body": body[:300]}
    match = re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', body) or re.search(
        r'<form[^>]*action="([^"]+)"[^>]*id="kc-form-login"', body
    )
    if not match:
        return {"error": "no_login_form", "status": status, "body": body[:300]}
    action = html.unescape(match.group(1))

    status, headers, body = request(
        "POST", path_of(action), form={"username": username, "password": password, "credentialId": ""}, cookies=cookies
    )
    if status != 302:
        return {"error": "login_refused", "status": status, "body": body}
    location = headers["location"]
    if not location.startswith(redirect_uri):
        return {"error": "unexpected_redirect", "status": status, "location": location}
    params = urllib.parse.parse_qs(urllib.parse.urlsplit(location).query)
    if params.get("state", [""])[0] != state or "code" not in params:
        return {"error": params.get("error", ["no_code"])[0], "status": status, "location": location}

    form = {
        "grant_type": "authorization_code",
        "code": params["code"][0],
        "redirect_uri": redirect_uri,
        "client_id": client_id,
        "client_secret": SECRETS[client_id],
    }
    if pkce:
        form["code_verifier"] = verifier
    status, _, body = request("POST", f"{REALM_PATH}/protocol/openid-connect/token", form=form)
    if status != 200:
        return {"error": "token_refused", "status": status, "body": body[:300]}
    return {"tokens": json.loads(body), "code_form": form}


def token_request(form: dict):
    status, _, body = request("POST", f"{REALM_PATH}/protocol/openid-connect/token", form=form)
    try:
        return status, json.loads(body)
    except json.JSONDecodeError:
        return status, {"raw": body[:300]}


def wait_until_ready(seconds: int = 300) -> dict:
    deadline = time.time() + seconds
    last = ""
    while time.time() < deadline:
        try:
            status, _, body = request("GET", f"{REALM_PATH}/.well-known/openid-configuration")
            if status == 200:
                return json.loads(body)
            last = f"status {status}"
        except OSError as error:
            last = str(error)
        time.sleep(2)
    raise SystemExit(f"Keycloak did not answer through the front door within {seconds} s: {last}")


def main() -> int:
    data = render_realm.load_demo_users()

    print("== the realm answers through the front door")
    config = wait_until_ready()
    check("1", "the issuer is the browser address", config["issuer"] == ISSUER, config["issuer"])
    check(
        "1",
        "the sign-in page address is on port 8082",
        config["authorization_endpoint"] == f"{ISSUER}/protocol/openid-connect/auth",
        config["authorization_endpoint"],
    )
    _, _, body = request("GET", f"{REALM_PATH}/protocol/openid-connect/certs")
    jwks = json.loads(body)
    check("1", "the public keys can be fetched", any(k.get("alg") == "RS256" for k in jwks["keys"]))

    print("== a demo user signs in through the standard login page")
    result = sign_in("ifp-portal-eu", "rob.risk", "demo-rob.risk")
    if not check("2", "rob.risk obtains tokens (authorization code with PKCE)", "tokens" in result, str(result)[:400]):
        return finish()
    tokens = result["tokens"]
    access = claims_of(tokens["access_token"])
    check("3", "the access token is signed RS256 by the realm's key", verify_rs256(tokens["access_token"], jwks))
    check("3", "iss is the browser address", access.get("iss") == ISSUER, str(access.get("iss")))
    check("3", "azp is the portal client", access.get("azp") == "ifp-portal-eu", str(access.get("azp")))
    audience = access.get("aud")
    audience = [audience] if isinstance(audience, str) else (audience or [])
    check("3", "aud is the portal client, not the platform", audience == ["ifp-portal-eu"], str(audience))
    check("3", "the token lives 300 seconds", access.get("exp", 0) - access.get("iat", 0) == 300)
    expected_sub = str(uuid.uuid5(uuid.NAMESPACE_URL, "https://ifp.example/users/rob.risk"))
    check("3", "sub is the person's fixed id", access.get("sub") == expected_sub, str(access.get("sub")))
    check("3", "preferred_username and name are there", (access.get("preferred_username"), access.get("name")) == ("rob.risk", "Rob Risk"))
    check("3", "auth_time is there and recent", abs(time.time() - access.get("auth_time", 0)) < 120)
    check(
        "4",
        "ifp_groups carries role, region and walls as group paths",
        sorted(access.get("ifp_groups", [])) == sorted(["/roles/risk-analyst", "/regions/EU", "/mandates/M-EU-001", "/mandates/M-EU-002"]),
        str(access.get("ifp_groups")),
    )
    check("4", "the ID token does not carry ifp_groups", "ifp_groups" not in claims_of(tokens["id_token"]))

    print("== every demo user can sign in, each with exactly their groups")
    all_ok = True
    for user in data["users"]:
        cell = "eu" if "EU" in user["regions"] or not user["regions"] else "us"
        outcome = sign_in(f"ifp-portal-{cell}", user["username"], render_realm.password_of(user))
        if "tokens" not in outcome:
            all_ok = False
            print(f"        {user['username']}: {str(outcome)[:200]}")
            continue
        got = claims_of(outcome["tokens"]["access_token"])
        if sorted(got.get("ifp_groups", [])) != sorted(render_realm.group_paths(user)) or got.get("preferred_username") != user["username"]:
            all_ok = False
            print(f"        {user['username']}: groups {got.get('ifp_groups')}")
    check("5", f"all {len(data['users'])} demo users sign in with the groups of demo-users.yaml", all_ok)
    nina = sign_in("ifp-portal-eu", "nina.none", "demo-nina.none")
    check("5", "nina.none signs in and has no group at all", "tokens" in nina and not claims_of(nina["tokens"]["access_token"]).get("ifp_groups"))
    us = sign_in("ifp-portal-us", "uma.research", "demo-uma.research")
    check("5", "the US portal client works with its own secret and address", "tokens" in us and claims_of(us["tokens"]["access_token"]).get("azp") == "ifp-portal-us", str(us)[:200])

    print("== the registered system signs in with its client secret")
    status, system = token_request(
        {"grant_type": "client_credentials", "client_id": "sys-sample-dashboard", "client_secret": SECRETS["sys-sample-dashboard"]}
    )
    if check("6", "client credentials give a token", status == 200, str(system)[:300]):
        claims = claims_of(system["access_token"])
        aud = claims.get("aud")
        aud = [aud] if isinstance(aud, str) else (aud or [])
        check("6", "aud names both platform audiences", sorted(aud) == ["ifp-platform-eu", "ifp-platform-us"], str(aud))
        check("6", "ifp_system is sample-dashboard", claims.get("ifp_system") == "sample-dashboard", str(claims.get("ifp_system")))
        check("6", "azp is the system's client", claims.get("azp") == "sys-sample-dashboard")
        check("6", "a system token carries no ifp_groups", "ifp_groups" not in claims)

    print("== the token exchange for the cell's platform")
    # The portal asks for the audience AND for the optional scope that carries it.
    # Without the scope Keycloak answers "Requested audience not available": the
    # sign-in token itself must not carry the platform audience.
    exchange = {
        "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
        "client_id": "ifp-portal-eu",
        "client_secret": SECRETS["ifp-portal-eu"],
        "subject_token": tokens["access_token"],
        "subject_token_type": "urn:ietf:params:oauth:token-type:access_token",
        "requested_token_type": "urn:ietf:params:oauth:token-type:access_token",
        "audience": "ifp-platform-eu",
        "scope": "ifp-aud-platform-eu",
    }
    status, swapped = token_request(exchange)
    if check("7", "the portal swaps the sign-in token for the platform audience", status == 200, str(swapped)[:300]):
        claims = claims_of(swapped["access_token"])
        aud = claims.get("aud")
        aud = [aud] if isinstance(aud, str) else (aud or [])
        check("7", "the exchanged token's aud is ifp-platform-eu only", aud == ["ifp-platform-eu"], str(aud))
        check("7", "it is signed by the realm's key", verify_rs256(swapped["access_token"], jwks))
        check(
            "7",
            "it keeps iss, azp, sub, the names and ifp_groups",
            claims.get("iss") == ISSUER
            and claims.get("azp") == "ifp-portal-eu"
            and claims.get("sub") == expected_sub
            and claims.get("preferred_username") == "rob.risk"
            and sorted(claims.get("ifp_groups", [])) == sorted(access["ifp_groups"]),
            str(claims)[:400],
        )
        check("7", "it keeps auth_time", claims.get("auth_time") == access.get("auth_time"), str(sorted(claims)))
        check("7", "it lives at most 300 seconds", 0 < claims.get("exp", 0) - claims.get("iat", 0) <= 300)
        check("7", "the answer says so: expires_in is at most 300", 0 < swapped.get("expires_in", 0) <= 300, str(swapped.get("expires_in")))
        check("7", "the answer is an access token and carries no refresh token",
              swapped.get("issued_token_type") == "urn:ietf:params:oauth:token-type:access_token" and "refresh_token" not in swapped,
              str(sorted(swapped)))
        check("7", "no account audience and no realm_access claim", "realm_access" not in claims and "resource_access" not in claims, str(sorted(claims)))
    without_scope = {key: value for key, value in exchange.items() if key != "scope"}
    status, other = token_request(without_scope)
    check("8", "without the scope the platform audience is not available", status == 400, str(other)[:200])
    status, other = token_request({**exchange, "audience": "ifp-platform-us"})
    check("8", "the US audience is not available with the EU scope", status >= 400, str(other)[:200])
    without_any = {key: value for key, value in exchange.items() if key != "scope"}
    status, other = token_request({**without_any, "audience": "ifp-platform-us"})
    check("8", "nor without a scope (K6)", status >= 400, str(other)[:200])
    # The other cell's audience scope exists for cross-region questions only; the portal
    # asks for it only then (docs/contracts/api/keycloak-realm.md, 7.1).
    status, other = token_request({**exchange, "audience": "ifp-platform-us", "scope": "ifp-aud-platform-us"})
    if check("8", "with the US audience scope the EU portal gets a token for the US platform (cross-region)", status == 200, str(other)[:200]):
        aud = claims_of(other["access_token"]).get("aud")
        aud = [aud] if isinstance(aud, str) else (aud or [])
        check("8", "that token's aud is ifp-platform-us only", aud == ["ifp-platform-us"], str(aud))
    status, other = token_request({**exchange, "client_id": "sys-sample-dashboard", "client_secret": SECRETS["sys-sample-dashboard"]})
    check("8", "another client cannot exchange a person's token", status >= 400, str(other)[:200])
    status, other = token_request({**exchange, "subject_token": tokens["access_token"][:-6] + "AAAAAA"})
    check("8", "a token with a broken signature cannot be exchanged", status >= 400, str(other)[:200])

    print("== what Keycloak must refuse")
    wrong = sign_in("ifp-portal-eu", "rob.risk", "demo-rob.riskX")
    check("9", "a wrong password gives no code", wrong.get("error") == "login_refused" and "Invalid username or password" in wrong.get("body", ""), str(wrong)[:200])
    unknown = sign_in("ifp-portal-eu", "no.body", "demo-no.body")
    check("9", "an unknown user gives no code", unknown.get("error") == "login_refused", str(unknown)[:200])
    no_pkce = sign_in("ifp-portal-eu", "rob.risk", "demo-rob.risk", pkce=False)
    check("10", "sign-in without PKCE is refused", "tokens" not in no_pkce, str(no_pkce)[:200])
    foreign = sign_in("ifp-portal-eu", "rob.risk", "demo-rob.risk", redirect_uri="http://localhost:9999/steal")
    check("11", "a redirect address that is not registered is refused", "tokens" not in foreign and foreign.get("status") == 400, str(foreign)[:200])
    status, direct = token_request(
        {"grant_type": "password", "client_id": "ifp-portal-eu", "client_secret": SECRETS["ifp-portal-eu"], "username": "rob.risk", "password": "demo-rob.risk"}
    )
    check("12", "the password grant is off for the portal client", status >= 400, str(direct)[:200])
    status, bad_secret = token_request({"grant_type": "client_credentials", "client_id": "sys-sample-dashboard", "client_secret": "wrong"})
    check("13", "a wrong client secret is refused", status == 401, str(bad_secret)[:200])
    status, literal = token_request({"grant_type": "client_credentials", "client_id": "sys-sample-dashboard", "client_secret": "${IFP_KC_SECRET_SYS_SAMPLE_DASHBOARD}"})
    check("13", "the placeholder text is not the secret", status == 401, str(literal)[:200])
    status, bearer_only = token_request({"grant_type": "client_credentials", "client_id": "ifp-platform-eu", "client_secret": "x"})
    check("14", "the bearer-only platform client cannot obtain a token", status >= 400, str(bearer_only)[:200])
    for client_id in ("admin-cli", "account", "account-console", "security-admin-console"):
        status, off = token_request({"grant_type": "password", "client_id": client_id, "username": "rob.risk", "password": "demo-rob.risk"})
        check("14", f"the built-in client {client_id} is switched off", status >= 400, str(off)[:200])
    replay = sign_in("ifp-portal-eu", "rita.research", "demo-rita.research")
    if "tokens" in replay:
        status, again = token_request(replay["code_form"])
        check("15", "an authorization code cannot be used twice", status >= 400, str(again)[:200])

    print("== what the front door must not pass on to Keycloak")
    for path in (
        "/admin/",
        "/admin/master/console/",
        "/admin/realms/ifp/users",
        "/realms/master/.well-known/openid-configuration",
        "/realms/master/protocol/openid-connect/token",
        "/realms/ifp/../master/.well-known/openid-configuration",
        "/realms/ifp/%2e%2e/master/.well-known/openid-configuration",
        "/health/ready",
        "/metrics",
    ):
        status, _, body = request("GET", path)
        check("16", f"GET {path} -> 404 at the door", status == 404 and '"code":"not_found"' in body, f"{status} {body[:120]}")
    status, _, body = request("GET", "/realms/ifp/..;/master/.well-known/openid-configuration")
    check("16", "a matrix-parameter path does not reach the master realm", "realms/master" not in body, f"{status} {body[:160]}")
    status, _, body = request("POST", "/realms/master/protocol/openid-connect/token", form={"grant_type": "password", "client_id": "admin-cli", "username": "admin", "password": "admin"})
    check("16", "the master realm cannot be reached from the host side (and no administrator exists)", status == 404, f"{status} {body[:120]}")

    return finish()


def finish() -> int:
    print()
    print(f"ifp/keycloak sign-in tests: {passed} passed, {failed} failed")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
