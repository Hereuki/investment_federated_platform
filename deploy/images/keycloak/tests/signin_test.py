"""Sign-in test of ifp/keycloak against a running Keycloak (compose.test.yaml), level L2.

The test container shares the network of the front door, so it uses the same addresses as a
person's browser: http://localhost:8082 for sign-in. Some phases also call Keycloak directly
on its own network (http://keycloak:8080 and the management port 9000), as the platform's
portal and session service do.

Standard library only (plus PyYAML, read through render_realm and welcome's users module).
Each check names its case of docs/test-plans/keycloak-realm.md (KCK-..) and of
deploy/images/keycloak/TESTPLAN.md (B..).

Phases (deploy/images/keycloak/tests/l2.sh runs them in this order):

    --watch-start   KCK-03: started together with Keycloak on an empty database; the health
                    probe must not turn healthy before the realm answers.
    (no option)     KCK-05 to KCK-09, KCK-18 and the cases B1 to B17.
    --after-restart KCK-04: after a restart on the same database: no new import, the same
                    client secrets and keys still work.
    --many-groups   KCK-10: a user in 200 groups, added through a temporary administrator
                    (TMP_ADMIN_USER, TMP_ADMIN_PASSWORD) that l2.sh makes as the contract's
                    operator procedure (docs/contracts/api/keycloak-realm.md, 9.5).
    --session-tokens  the slice check of branch 17: rob.risk and gina.global sign in through
                    the EU portal client; their tokens are exchanged for the EU platform.

With KCK_HANDOFF=1, --many-groups and --session-tokens also print each token l2.sh hands to
the session service on one line "handoff <name> <token>" (TEST tokens of the throw-away
realm, alive 300 seconds). l2.sh takes these lines out of what it prints, and step 6 sends
the tokens to a real session-service (services/session-service/l2/tests/kc_probe.py).

A check that needs a later branch is printed as "xfail" with the branch, and does not fail
the run. Scope of this branch: the EU cell. US-only behaviour that already had a check (B5,
B8a) keeps it; no new US-only check is added.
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
sys.path.insert(0, "/opt/ifp/welcome")
import render_realm  # noqa: E402

SIGNIN = ("localhost", 8082)
KEYCLOAK = ("keycloak", 8080)
MANAGEMENT = ("keycloak", 9000)
REALM_PATH = "/realms/ifp"
ISSUER = "http://localhost:8082/realms/ifp"
TOKEN_LIFE = 300
SECRETS = {
    "ifp-portal-eu": os.environ.get("IFP_KC_SECRET_PORTAL_EU", ""),
    "ifp-portal-us": os.environ.get("IFP_KC_SECRET_PORTAL_US", ""),
    "sys-sample-dashboard": os.environ.get("IFP_KC_SECRET_SYS_SAMPLE_DASHBOARD", ""),
}
REDIRECT = {
    "ifp-portal-eu": "http://localhost:8080/api/v1/auth/callback",
    "ifp-portal-us": "http://localhost:8081/api/v1/auth/callback",
}
EXCHANGE = "urn:ietf:params:oauth:grant-type:token-exchange"
ACCESS_TOKEN_TYPE = "urn:ietf:params:oauth:token-type:access_token"

passed = 0
failed = 0
expected_failures = 0


def check(case: str, what: str, condition: bool, detail: str = "") -> bool:
    global passed, failed
    if condition:
        passed += 1
        print(f"  ok    {case}: {what}")
    else:
        failed += 1
        print(f"  FAIL  {case}: {what} {detail}")
    return bool(condition)


def xfail(case: str, what: str, until: str) -> None:
    """A check that needs a later branch: printed, not counted as a failure."""
    global expected_failures
    expected_failures += 1
    print(f"  xfail {case}: {what} (expected to fail until {until})")


def info(text: str) -> None:
    print(f"  info  {text}")


# --------------------------------------------------------------------------- small HTTP client


def request(method: str, path: str, *, form: dict | None = None, cookies: dict | None = None,
            headers: dict | None = None, to: tuple = SIGNIN, body: str | None = None):
    """One request. Returns (status, headers, body text). Follows nothing."""
    connection = http.client.HTTPConnection(*to, timeout=20)
    send_headers = dict(headers or {})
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


def audiences(claims: dict) -> list[str]:
    aud = claims.get("aud")
    return [aud] if isinstance(aud, str) else list(aud or [])


def verify_rs256(token: str, jwks: dict) -> bool:
    """Check an RS256 signature with plain integer arithmetic (PKCS#1 v1.5, SHA-256)."""
    try:
        header_b64, payload_b64, signature_b64 = token.split(".")
        header = json.loads(b64url_decode(header_b64))
    except ValueError:
        return False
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


def platform_check(token: str, jwks: dict, cell: str) -> str:
    """The checks of docs/contracts/tokens.md, 2.5, as the platform of one cell makes them.

    Returns "accepted" or the error code. The real verifier is ifp_common.keycloak
    (KeycloakVerifier, tokens.md 8.7), which comes with branch 17; this one follows the same
    table so that KCK-07 can be shown now.
    """
    if not verify_rs256(token, jwks):
        return "keycloak_token_invalid"
    claims = claims_of(token)
    if claims.get("iss") != ISSUER or claims.get("exp", 0) <= time.time():
        return "keycloak_token_invalid"
    if f"ifp-platform-{cell}" not in audiences(claims):
        return "keycloak_wrong_audience"
    azp = claims.get("azp", "")
    if azp != f"ifp-portal-{cell}" and not azp.startswith("sys-"):
        return "keycloak_client_not_allowed"
    return "accepted"


# --------------------------------------------------------------------------- the flows


def sign_in(client_id: str, username: str, password: str, *, pkce: bool = True, redirect_uri: str | None = None,
            cookies: dict | None = None):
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
    cookies = {} if cookies is None else cookies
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


def token_request(form: dict, to: tuple = SIGNIN):
    status, _, body = request("POST", f"{REALM_PATH}/protocol/openid-connect/token", form=form, to=to)
    try:
        return status, json.loads(body)
    except json.JSONDecodeError:
        return status, {"raw": body[:300]}


def exchange_form(client_id: str, subject_token: str, cell: str) -> dict:
    """The token exchange of docs/contracts/api/keycloak-realm.md, 7.4."""
    return {
        "grant_type": EXCHANGE,
        "client_id": client_id,
        "client_secret": SECRETS[client_id],
        "subject_token": subject_token,
        "subject_token_type": ACCESS_TOKEN_TYPE,
        "requested_token_type": ACCESS_TOKEN_TYPE,
        "audience": f"ifp-platform-{cell}",
        "scope": f"ifp-aud-platform-{cell}",
    }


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


def fetch_jwks(to: tuple = SIGNIN) -> dict:
    _, _, body = request("GET", f"{REALM_PATH}/protocol/openid-connect/certs", to=to)
    return json.loads(body)


# --------------------------------------------------------------------------- the printed logins


def printed_logins(banner_text: str) -> list[dict]:
    """The rows of the user table of a welcome banner: user, password, role, cells.

    The table starts after the header line " USER  PASSWORD  ROLE  CELLS  WORKING CONTEXTS"
    and ends at the first empty line. A continuation line (more working contexts) starts
    with spaces only and is skipped.
    """
    rows = []
    in_table = False
    for line in banner_text.splitlines():
        if line.startswith(" USER ") and "PASSWORD" in line:
            in_table = True
            continue
        if not in_table:
            continue
        if not line.strip():
            break
        if line.startswith("  "):
            continue
        parts = line.split()
        if len(parts) < 4:
            continue
        rows.append({
            "username": parts[0],
            "password": parts[1],
            "role": None if parts[2] == "none" else parts[2],
            "cells": [] if parts[3] == "-" else [cell.strip(",") for cell in parts[3:5] if cell.strip(",") in ("EU", "US")],
            "line": line.rstrip(),
        })
    return rows


def render_banner() -> str:
    """The banner welcome prints, rendered with welcome's own code and files."""
    from app import banner, status, users  # welcome's package, copied into this image

    people = users.load_users(
        "/opt/ifp/deploy/keycloak/demo-users.yaml",
        "/opt/ifp/generated/policy/data.json",
        "/opt/ifp/deploy/keycloak/realm-ifp.json",
    )
    return banner.render(
        people,
        [status.CellBuilds("eu", False), status.CellBuilds("us", False)],
        hosted_route=False,
        not_ready=[],
        waited_seconds=1200,
        local_model_not_ready=[],
    )


def expected_groups(username: str, data: dict) -> list[str]:
    user = next(u for u in data["users"] if u["username"] == username)
    return render_realm.group_paths(user)


def sign_in_printed_logins(case: str, rows: list[dict], data: dict, cells: tuple = ("EU", "US")) -> dict:
    """Sign in with each printed login; the token must carry exactly that person's groups.

    A person is signed in at the portal of their first cell; a person with no cell at the EU
    portal. Returns {username: access-token claims} of those that signed in.
    """
    got: dict = {}
    for row in rows:
        cell = (row["cells"] or ["EU"])[0]
        if cell not in cells:
            continue
        client_id = f"ifp-portal-{cell.lower()}"
        outcome = sign_in(client_id, row["username"], row["password"])
        if not check(case, f"{row['username']} signs in with the printed password", "tokens" in outcome, str(outcome)[:200]):
            continue
        claims = claims_of(outcome["tokens"]["access_token"])
        groups = sorted(claims.get("ifp_groups", []))
        want = sorted(expected_groups(row["username"], data))
        roles = sorted(g[len("/roles/"):] for g in groups if g.startswith("/roles/"))
        regions = sorted(g[len("/regions/"):] for g in groups if g.startswith("/regions/"))
        check(
            case,
            f"{row['username']}: the token lists exactly the job role, mandates, restricted lists and regions",
            groups == want
            and claims.get("preferred_username") == row["username"]
            and roles == ([row["role"]] if row["role"] else [])
            and regions == sorted(row["cells"]),
            f"token {groups} printed {row['role']} {row['cells']} source {want}",
        )
        got[row["username"]] = claims
    return got


# --------------------------------------------------------------------------- phase: main


def main_phase() -> int:
    data = render_realm.load_demo_users()

    print("== the realm answers through the front door (B1)")
    config = wait_until_ready()
    check("B1", "the issuer is the browser address", config["issuer"] == ISSUER, config["issuer"])
    check(
        "B1",
        "the sign-in page address is on port 8082",
        config["authorization_endpoint"] == f"{ISSUER}/protocol/openid-connect/auth",
        config["authorization_endpoint"],
    )
    jwks = fetch_jwks()
    check("B1", "the public keys can be fetched", any(k.get("alg") == "RS256" for k in jwks["keys"]))
    check("B1", "the public keys are the same on the container address", fetch_jwks(KEYCLOAK) == jwks)
    for key in jwks["keys"]:
        if key.get("use") == "sig" and key.get("alg") == "RS256":
            info(f"realm key id: {key['kid']}")

    print("== a demo user signs in through the standard login page (B2, B3, B4, KCK-06)")
    result = sign_in("ifp-portal-eu", "rob.risk", "demo-rob.risk")
    if not check("B2", "rob.risk obtains tokens (authorization code with PKCE)", "tokens" in result, str(result)[:400]):
        return finish()
    tokens = result["tokens"]
    access = claims_of(tokens["access_token"])
    check("B3", "the access token is signed RS256 by the realm's key", verify_rs256(tokens["access_token"], jwks))
    check("B3", "iss is the browser address", access.get("iss") == ISSUER, str(access.get("iss")))
    check("B3", "azp is the portal client", access.get("azp") == "ifp-portal-eu", str(access.get("azp")))
    check("B3", "aud is the portal client, not the platform", audiences(access) == ["ifp-portal-eu"], str(audiences(access)))
    check("KCK-06", "the access token lives 5 minutes (exp - iat = 300)", access.get("exp", 0) - access.get("iat", 0) == TOKEN_LIFE)
    check("KCK-06", "the token answer says expires_in = 300", tokens.get("expires_in") == TOKEN_LIFE, str(tokens.get("expires_in")))
    expected_sub = str(uuid.uuid5(uuid.NAMESPACE_URL, "https://ifp.example/users/rob.risk"))
    check("B3", "sub is the person's fixed id", access.get("sub") == expected_sub, str(access.get("sub")))
    check("B3", "preferred_username and name are there", (access.get("preferred_username"), access.get("name")) == ("rob.risk", "Rob Risk"))
    check("B3", "auth_time is there and recent", abs(time.time() - access.get("auth_time", 0)) < 120)
    check(
        "B4",
        "ifp_groups carries role, region and walls as group paths",
        sorted(access.get("ifp_groups", [])) == sorted(["/roles/risk-analyst", "/regions/EU", "/mandates/M-EU-001", "/mandates/M-EU-002"]),
        str(access.get("ifp_groups")),
    )
    check("B4", "the ID token does not carry ifp_groups", "ifp_groups" not in claims_of(tokens["id_token"]))
    status, refreshed = token_request({
        "grant_type": "refresh_token", "refresh_token": tokens.get("refresh_token", ""),
        "client_id": "ifp-portal-eu", "client_secret": SECRETS["ifp-portal-eu"],
    })
    check("B2", "the sign-in token can be refreshed", status == 200 and "access_token" in refreshed, str(refreshed)[:200])
    if status == 200:
        renewed = claims_of(refreshed["access_token"])
        check("KCK-06", "a refreshed access token lives 5 minutes too", renewed.get("exp", 0) - renewed.get("iat", 0) == TOKEN_LIFE)

    print("== every login the welcome banner prints signs in, with exactly that person's claims (KCK-05, B5)")
    rows = printed_logins(render_banner())
    check("KCK-05", "the banner prints every user of the realm file, in order",
          [row["username"] for row in rows] == [u["username"] for u in data["users"]], str([r["username"] for r in rows]))
    check("KCK-05", "every printed password is demo-<user name>",
          all(row["password"] == "demo-" + row["username"] for row in rows))
    claims_by_user = sign_in_printed_logins("KCK-05", rows, data)
    nina = claims_by_user.get("nina.none", {})
    check("B5", "nina.none signs in and has no group at all", "nina.none" in claims_by_user and not nina.get("ifp_groups"))
    us = sign_in("ifp-portal-us", "uma.research", "demo-uma.research")
    check("B5", "the US portal client works with its own secret and address",
          "tokens" in us and claims_of(us["tokens"]["access_token"]).get("azp") == "ifp-portal-us", str(us)[:200])

    print("== two compliance officers and one steward in the EU cell (KCK-18)")
    def in_eu(role: str) -> list[str]:
        return [name for name, claims in claims_by_user.items()
                if f"/roles/{role}" in claims.get("ifp_groups", []) and "/regions/EU" in claims.get("ifp_groups", [])]
    officers, stewards = in_eu("compliance-officer"), in_eu("data-steward")
    check("KCK-18", f"two compliance officers sign in to the EU cell: {', '.join(officers)}", len(set(officers)) >= 2)
    check("KCK-18", f"one data steward signs in to the EU cell: {', '.join(stewards)}", len(stewards) >= 1)
    check("KCK-18", "they are different people (sub differs), so a two-person approval can be shown",
          len({claims_by_user[name]["sub"] for name in officers + stewards}) == len(officers + stewards))

    print("== the registered system signs in with its client secret (KCK-08, B6)")
    status, system = token_request(
        {"grant_type": "client_credentials", "client_id": "sys-sample-dashboard", "client_secret": SECRETS["sys-sample-dashboard"]}
    )
    if check("KCK-08", "client credentials of the sample system give a token", status == 200, str(system)[:300]):
        claims = claims_of(system["access_token"])
        check("B6", "aud names both platform audiences", sorted(audiences(claims)) == ["ifp-platform-eu", "ifp-platform-us"], str(audiences(claims)))
        check("B6", "ifp_system is sample-dashboard", claims.get("ifp_system") == "sample-dashboard", str(claims.get("ifp_system")))
        check("B6", "azp is the system's client", claims.get("azp") == "sys-sample-dashboard")
        check("B6", "a system token carries no ifp_groups", "ifp_groups" not in claims)
        check("KCK-06", "a system token lives 5 minutes", claims.get("exp", 0) - claims.get("iat", 0) == TOKEN_LIFE)
        check("KCK-08", "the EU platform accepts the system's token", platform_check(system["access_token"], jwks, "eu") == "accepted")
    status, system_internal = token_request(
        {"grant_type": "client_credentials", "client_id": "sys-sample-dashboard", "client_secret": SECRETS["sys-sample-dashboard"]},
        to=KEYCLOAK,
    )
    check("KCK-08", "the same on Keycloak's container address, with the public issuer",
          status == 200 and claims_of(system_internal["access_token"]).get("iss") == ISSUER, str(system_internal)[:200])
    for client_id, secret in (("sys-unknown", "anything"), ("sys-sample-dashboard-2", SECRETS["sys-sample-dashboard"]), ("", "")):
        status, unknown = token_request({"grant_type": "client_credentials", "client_id": client_id, "client_secret": secret})
        check("KCK-08", f"an unknown client ('{client_id}') gets no token", status in (400, 401) and "access_token" not in unknown,
              f"{status} {str(unknown)[:200]}")

    print("== the token exchange for the cell's platform (KCK-07, B7, B8)")
    # The portal asks for the audience AND for the optional scope that carries it.
    # Without the scope Keycloak answers "Requested audience not available": the
    # sign-in token itself must not carry the platform audience.
    exchange = exchange_form("ifp-portal-eu", tokens["access_token"], "eu")
    status, swapped = token_request(exchange)
    if check("KCK-07", "the EU portal swaps the sign-in token for the EU platform audience", status == 200, str(swapped)[:300]):
        claims = claims_of(swapped["access_token"])
        check("B7", "the exchanged token's aud is ifp-platform-eu only", audiences(claims) == ["ifp-platform-eu"], str(audiences(claims)))
        check("B7", "it is signed by the realm's key", verify_rs256(swapped["access_token"], jwks))
        check(
            "B7",
            "it keeps iss, azp, sub, the names and ifp_groups",
            claims.get("iss") == ISSUER
            and claims.get("azp") == "ifp-portal-eu"
            and claims.get("sub") == expected_sub
            and claims.get("preferred_username") == "rob.risk"
            and sorted(claims.get("ifp_groups", [])) == sorted(access["ifp_groups"]),
            str(claims)[:400],
        )
        check("B7", "it keeps auth_time", claims.get("auth_time") == access.get("auth_time"), str(sorted(claims)))
        check("KCK-06", "the exchanged token lives at most 5 minutes", 0 < claims.get("exp", 0) - claims.get("iat", 0) <= TOKEN_LIFE)
        check("B7", "the answer says so: expires_in is at most 300", 0 < swapped.get("expires_in", 0) <= TOKEN_LIFE, str(swapped.get("expires_in")))
        check("B7", "the answer is an access token and carries no refresh token",
              swapped.get("issued_token_type") == ACCESS_TOKEN_TYPE and "refresh_token" not in swapped, str(sorted(swapped)))
        check("B7", "no account audience and no realm_access claim", "realm_access" not in claims and "resource_access" not in claims, str(sorted(claims)))
        check("KCK-07", "the EU platform's check accepts the exchanged token", platform_check(swapped["access_token"], jwks, "eu") == "accepted")
        verdict = platform_check(swapped["access_token"], jwks, "us")
        check("KCK-07", "a US-audience check refuses it (keycloak_wrong_audience)", verdict == "keycloak_wrong_audience", verdict)
    verdict = platform_check(tokens["access_token"], jwks, "eu")
    check("KCK-07", "the sign-in token itself is refused by the EU platform (keycloak_wrong_audience)", verdict == "keycloak_wrong_audience", verdict)
    status, internal = token_request(exchange, to=KEYCLOAK)
    check("KCK-07", "the exchange works on Keycloak's container address, as the portal makes it",
          status == 200 and audiences(claims_of(internal["access_token"])) == ["ifp-platform-eu"]
          and claims_of(internal["access_token"]).get("iss") == ISSUER, str(internal)[:200])
    without_scope = {key: value for key, value in exchange.items() if key != "scope"}
    status, other = token_request(without_scope)
    check("B8", "without the scope the platform audience is not available", status == 400, str(other)[:200])
    status, other = token_request({**exchange, "audience": "ifp-platform-us"})
    check("KCK-07", "the US audience is not available with the EU scope", status >= 400, str(other)[:200])
    status, other = token_request({**without_scope, "audience": "ifp-platform-us"})
    check("KCK-07", "nor without a scope (K6)", status >= 400, str(other)[:200])
    # The other cell's audience scope exists for cross-region questions only; the portal
    # asks for it only then (docs/contracts/api/keycloak-realm.md, 7.1).
    status, other = token_request({**exchange, "audience": "ifp-platform-us", "scope": "ifp-aud-platform-us"})
    if check("B8a", "with the US audience scope the EU portal gets a token for the US platform (cross-region)", status == 200, str(other)[:200]):
        check("B8a", "that token's aud is ifp-platform-us only", audiences(claims_of(other["access_token"])) == ["ifp-platform-us"])
        verdict = platform_check(other["access_token"], jwks, "eu")
        check("KCK-07", "the EU platform refuses the cross-region token (keycloak_wrong_audience)", verdict == "keycloak_wrong_audience", verdict)
    status, other = token_request({**exchange, "client_id": "sys-sample-dashboard", "client_secret": SECRETS["sys-sample-dashboard"]})
    check("B8", "another client cannot exchange a person's token", status >= 400, str(other)[:200])
    status, other = token_request({**exchange, "client_secret": "wrong"})
    check("B8", "an exchange with a wrong portal secret is refused", status == 401, str(other)[:200])
    status, other = token_request({**exchange, "subject_token": tokens["access_token"][:-6] + "AAAAAA"})
    check("B8", "a token with a broken signature cannot be exchanged", status >= 400, str(other)[:200])

    print("== what Keycloak must refuse (KCK-09, B9 to B15)")
    wrong = sign_in("ifp-portal-eu", "rob.risk", "demo-rob.riskX")
    check("B9", "a wrong password gives no code", wrong.get("error") == "login_refused" and "Invalid username or password" in wrong.get("body", ""), str(wrong)[:200])
    unknown = sign_in("ifp-portal-eu", "no.body", "demo-no.body")
    check("B9", "an unknown user gives no code", unknown.get("error") == "login_refused", str(unknown)[:200])
    no_pkce = sign_in("ifp-portal-eu", "rob.risk", "demo-rob.risk", pkce=False)
    check("B10", "sign-in without PKCE is refused", "tokens" not in no_pkce, str(no_pkce)[:200])
    for address in ("http://localhost:9999/steal", "http://localhost:8081/api/v1/auth/callback",
                    "http://localhost:8080/api/v1/auth/callback/../../evil", "http://localhost:8080/"):
        foreign = sign_in("ifp-portal-eu", "rob.risk", "demo-rob.risk", redirect_uri=address)
        check("KCK-09", f"the EU portal client refuses the redirect address {address}",
              "tokens" not in foreign and foreign.get("status") == 400, str(foreign)[:200])
    status, direct = token_request(
        {"grant_type": "password", "client_id": "ifp-portal-eu", "client_secret": SECRETS["ifp-portal-eu"], "username": "rob.risk", "password": "demo-rob.risk"}
    )
    check("B12", "the password grant is off for the portal client", status >= 400, str(direct)[:200])
    status, bad_secret = token_request({"grant_type": "client_credentials", "client_id": "sys-sample-dashboard", "client_secret": "wrong"})
    check("B13", "a wrong client secret is refused", status == 401, str(bad_secret)[:200])
    status, literal = token_request({"grant_type": "client_credentials", "client_id": "sys-sample-dashboard", "client_secret": "${IFP_KC_SECRET_SYS_SAMPLE_DASHBOARD}"})
    check("B13", "the placeholder text is not the secret", status == 401, str(literal)[:200])
    status, bearer_only = token_request({"grant_type": "client_credentials", "client_id": "ifp-platform-eu", "client_secret": "x"})
    check("B14", "the bearer-only platform client cannot obtain a token", status >= 400, str(bearer_only)[:200])
    for client_id in ("admin-cli", "account", "account-console", "security-admin-console"):
        status, off = token_request({"grant_type": "password", "client_id": client_id, "username": "rob.risk", "password": "demo-rob.risk"})
        check("B17", f"the built-in client {client_id} is switched off", status >= 400, str(off)[:200])
    replay = sign_in("ifp-portal-eu", "rita.research", "demo-rita.research")
    if "tokens" in replay:
        status, again = token_request(replay["code_form"])
        check("B15", "an authorization code cannot be used twice", status >= 400, str(again)[:200])

    print("== what the front door must not pass on to Keycloak (KCK-12 at the door, B16)")
    for path in (
        "/admin/",
        "/admin/master/console/",
        "/admin/realms/ifp/users",
        "/realms/master/.well-known/openid-configuration",
        "/realms/master/protocol/openid-connect/token",
        "/realms/ifp/../master/.well-known/openid-configuration",
        "/realms/ifp/%2e%2e/master/.well-known/openid-configuration",
        "/health/ready",
        "/health",
        "/metrics",
    ):
        status, _, body = request("GET", path)
        check("B16", f"GET {path} -> 404 at the door", status == 404 and '"code":"not_found"' in body, f"{status} {body[:120]}")
    status, _, body = request("GET", "/realms/ifp/..;/master/.well-known/openid-configuration")
    check("B16", "a matrix-parameter path does not reach the master realm", "realms/master" not in body, f"{status} {body[:160]}")
    status, _, body = request("POST", "/realms/master/protocol/openid-connect/token", form={"grant_type": "password", "client_id": "admin-cli", "username": "admin", "password": "admin"})
    check("B16", "the master realm cannot be reached from the host side (and no administrator exists)", status == 404, f"{status} {body[:120]}")
    # Behind the door, on Keycloak's own network: there is no administrator to sign in as.
    for password in ("admin", "demo-kc-admin"):
        status, denied = token_request({"grant_type": "password", "client_id": "admin-cli", "username": "admin", "password": password}, to=KEYCLOAK)
        check("B16", f"no administrator token on Keycloak's network (admin/{password})", status == 401 and "access_token" not in denied, f"{status}")
    status, _, _ = request("GET", "/admin/realms", to=KEYCLOAK)
    check("B16", "the administration API without a token is refused on Keycloak's network", status == 401, str(status))

    return finish()


# --------------------------------------------------------------------------- phase: KCK-03


def watch_start(seconds: int = 300) -> int:
    """Started together with Keycloak on an empty identity-db. Polls the management port and
    the realm on Keycloak's own network twice a second. Must hold: whenever the health probe
    says ready, the realm already answers; and the probe was not ready from the start."""
    print("== KCK-03: the health probe turns healthy only after the realm is imported")
    deadline = time.time() + seconds
    samples = []
    first_ready = None
    while time.time() < deadline:
        health = realm = None
        try:
            health = request("GET", "/health/ready", to=MANAGEMENT)[0]
        except OSError:
            health = None
        try:
            realm = request("GET", f"{REALM_PATH}/.well-known/openid-configuration", to=KEYCLOAK)[0]
        except OSError:
            realm = None
        samples.append((time.time(), health, realm))
        if health == 200:
            first_ready = samples[-1]
            break
        time.sleep(0.5)
    not_ready_before = [s for s in samples if s[1] != 200]
    check("KCK-03", "the probe was not ready when Keycloak started", len(not_ready_before) >= 1, f"{len(samples)} samples")
    if not check("KCK-03", "the probe turned ready", first_ready is not None, f"after {seconds} s"):
        return finish()
    info(f"ready after {first_ready[0] - samples[0][0]:.1f} s of watching ({len(samples)} samples)")
    check("KCK-03", "when the probe first said ready, realm ifp answered", first_ready[2] == 200, str(first_ready))
    check("KCK-03", "the probe never said ready while the realm did not answer",
          all(realm == 200 for _, health, realm in samples if health == 200))
    # One sign-in right after "healthy": the users of the realm are there.
    result = sign_in("ifp-portal-eu", "rob.risk", "demo-rob.risk") if _door_up() else None
    if result is not None:
        check("KCK-03", "a demo user signs in right after the probe turned ready", "tokens" in result, str(result)[:200])
    status, system = token_request(
        {"grant_type": "client_credentials", "client_id": "sys-sample-dashboard", "client_secret": SECRETS["sys-sample-dashboard"]},
        to=KEYCLOAK,
    )
    check("KCK-03", "the imported client secrets work right after the probe turned ready", status == 200, str(system)[:200])
    return finish()


def _door_up() -> bool:
    try:
        return request("GET", "/healthz")[0] == 200
    except OSError:
        return False


# --------------------------------------------------------------------------- phase: KCK-04


def after_restart() -> int:
    print("== KCK-04: after a restart on the same database")
    wait_until_ready()
    jwks = fetch_jwks()
    before = os.environ.get("KCK_KID_BEFORE", "")
    kids = {key.get("kid") for key in jwks["keys"]}
    if before:
        check("KCK-04", "the realm keeps its signing key (same key id)", before in kids, f"{before} not in {kids}")
    result = sign_in("ifp-portal-eu", "rob.risk", "demo-rob.risk")
    if check("KCK-04", "the EU portal client secret still works (sign-in)", "tokens" in result, str(result)[:200]):
        claims = claims_of(result["tokens"]["access_token"])
        check("KCK-04", "the person keeps the same sub",
              claims.get("sub") == str(uuid.uuid5(uuid.NAMESPACE_URL, "https://ifp.example/users/rob.risk")))
        status, swapped = token_request(exchange_form("ifp-portal-eu", result["tokens"]["access_token"], "eu"))
        check("KCK-04", "the token exchange still works", status == 200, str(swapped)[:200])
    status, system = token_request(
        {"grant_type": "client_credentials", "client_id": "sys-sample-dashboard", "client_secret": SECRETS["sys-sample-dashboard"]}
    )
    check("KCK-04", "the sample system's client secret still works", status == 200, str(system)[:200])
    status, wrong = token_request({"grant_type": "client_credentials", "client_id": "sys-sample-dashboard", "client_secret": "wrong"})
    check("KCK-04", "a wrong secret is still refused", status == 401, str(wrong)[:200])
    return finish()


# --------------------------------------------------------------------------- phase: KCK-10


def admin_call(method: str, path: str, token: str, payload=None):
    body = json.dumps(payload) if payload is not None else None
    headers = {"Authorization": f"Bearer {token}"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    return request(method, path, headers=headers, to=KEYCLOAK, body=body)


def many_groups(count: int = 200) -> int:
    print(f"== KCK-10: a user in {count} groups")
    wait_until_ready()
    # The temporary administrator lives in realm master; its token comes from master's token
    # endpoint on Keycloak's own network (the door does not forward master).
    status, _, body = request("POST", "/realms/master/protocol/openid-connect/token", to=KEYCLOAK, form={
        "grant_type": "password", "client_id": "admin-cli",
        "username": os.environ["TMP_ADMIN_USER"], "password": os.environ["TMP_ADMIN_PASSWORD"],
    })
    if not check("KCK-10", "the temporary administrator (contract 9.5) gets a token", status == 200, body[:200]):
        return finish()
    admin = json.loads(body)["access_token"]

    status, _, body = admin_call("GET", "/admin/realms/ifp/groups?search=mandates&exact=true", admin)
    parent = next((g for g in json.loads(body) if g["name"] == "mandates"), None) if status == 200 else None
    if not check("KCK-10", "the group /mandates is found", parent is not None, f"{status} {body[:200]}"):
        return finish()
    names = [f"KCK10-{number:03d}" for number in range(1, count + 1)]
    created = 0
    for name in names:
        status, _, _ = admin_call("POST", f"/admin/realms/ifp/groups/{parent['id']}/children", admin, {"name": name})
        created += status in (201, 409)
    check("KCK-10", f"{count} test groups exist under /mandates", created == count, str(created))
    user = {
        "username": "kck10.many",
        "firstName": "Kck",
        "lastName": "Many",
        "enabled": True,
        "emailVerified": True,
        "requiredActions": [],
        "credentials": [{"type": "password", "value": "demo-kck10.many", "temporary": False}],
        "groups": ["/roles/risk-analyst", "/regions/EU"] + [f"/mandates/{name}" for name in names],
    }
    status, _, body = admin_call("POST", "/admin/realms/ifp/users", admin, user)
    check("KCK-10", "the test user is added in all the groups", status in (201, 409), f"{status} {body[:200]}")

    result = sign_in("ifp-portal-eu", "kck10.many", "demo-kck10.many")
    if not check("KCK-10", "the user in 202 groups signs in", "tokens" in result, str(result)[:300]):
        return finish()
    tokens = result["tokens"]
    claims = claims_of(tokens["access_token"])
    check("KCK-10", "the token lists all 202 groups", len(claims.get("ifp_groups", [])) == count + 2, str(len(claims.get("ifp_groups", []))))
    status, swapped = token_request(exchange_form("ifp-portal-eu", tokens["access_token"], "eu"))
    check("KCK-10", "the token exchange works for this user", status == 200, str(swapped)[:200])
    sizes = {
        "sign-in access token": len(tokens["access_token"]),
        "refresh token": len(tokens.get("refresh_token", "")),
        "ID token": len(tokens.get("id_token", "")),
        "exchanged token": len(swapped.get("access_token", "")) if status == 200 else 0,
        "token answer (JSON body)": len(json.dumps(tokens)),
    }
    for what, size in sizes.items():
        info(f"KCK-10 size of the {what}: {size} bytes")
    check("KCK-10", "an Authorization header with the exchanged token stays under 16 KiB",
          0 < sizes["exchanged token"] + len("Authorization: Bearer ") < 16 * 1024, str(sizes["exchanged token"]))
    jwks = fetch_jwks()
    if status == 200:
        check("KCK-10", "the EU platform's check accepts the exchanged token", platform_check(swapped["access_token"], jwks, "eu") == "accepted")
    if status == 200:
        handoff("kck10", swapped["access_token"])
    info("KCK-10 the session service's acceptance of this token is checked by l2.sh, step 6")
    return finish()


def handoff(name: str, token: str) -> None:
    """A token for the session service, for l2.sh step 6 (only with KCK_HANDOFF=1)."""
    if os.environ.get("KCK_HANDOFF") == "1":
        print(f"handoff {name} {token}")


def session_tokens() -> int:
    """The slice check of branch 17: the tokens the session service is asked with."""
    print("== branch 17: tokens for the session service")
    wait_until_ready()
    for username, name in (("rob.risk", "rob"), ("gina.global", "gina")):
        result = sign_in("ifp-portal-eu", username, "demo-" + username)
        if not check("SES", f"{username} signs in through ifp-portal-eu", "tokens" in result, str(result)[:200]):
            continue
        signed_in = result["tokens"]["access_token"]
        status, swapped = token_request(exchange_form("ifp-portal-eu", signed_in, "eu"))
        if check("SES", f"{username}'s token is exchanged for ifp-platform-eu", status == 200, str(swapped)[:200]):
            handoff(name, swapped["access_token"])
        if name == "rob":
            handoff("rob-signin", signed_in)  # not exchanged: the session service refuses it
    return finish()


def finish() -> int:
    print()
    print(f"ifp/keycloak sign-in tests: {passed} passed, {failed} failed, {expected_failures} expected to fail")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    option = sys.argv[1] if len(sys.argv) > 1 else ""
    phases = {"": main_phase, "--watch-start": watch_start, "--after-restart": after_restart, "--many-groups": many_groups,
              "--session-tokens": session_tokens}
    if option not in phases:
        raise SystemExit(f"unknown option {option}; one of {', '.join(p for p in phases if p)}")
    sys.exit(phases[option]())
