"""Sign-in, sign-out and the person (docs/contracts/api/portal.md, 5.2, 5.5, 7.2).

    GET  /api/v1/auth/login      no session needed. 302 to Keycloak's sign-in page (code + PKCE)
    GET  /api/v1/auth/callback   no session needed. 302 to `next`, or to /signin?error=<code>
    POST /api/v1/auth/logout     CSRF. 200 {"signed_out": true, "redirect_to": "/signin"}
    GET  /api/v1/me              no session needed. Always sets the CSRF cookie
"""

from __future__ import annotations

import datetime
import re
import time

from django.conf import settings
from django.http import HttpRequest, HttpResponseRedirect, JsonResponse
from django.middleware.csrf import get_token, rotate_token
from ninja import Router

from ifp_common import clock
from ifp_common.logging import log_event

from accounts import crypto, sessions
from core.schemas import ErrorBody, Me, SignedOut
from platform_client import keycloak

router = Router(tags=["sign-in"])

LOGIN_MAX_AGE = 600
SAFE_NEXT = re.compile(r"^/(?![/\\])[^\s\\]{0,1000}$")
SIGNIN_ERROR = "/signin?error="


def safe_next(value) -> str:
    """`next` must be a path of this site: one leading "/", not "//" or "/\\", no scheme."""
    if not isinstance(value, str) or not SAFE_NEXT.fullmatch(value):
        return "/"
    return value


def _set_login_cookie(response, value: str) -> None:
    ifp = settings.IFP
    response.set_cookie(ifp.login_cookie_name, value, max_age=LOGIN_MAX_AGE, path="/api/v1/auth", httponly=True,
                        samesite="Lax", secure=ifp.cookie_secure)


def _clear_login_cookie(response) -> None:
    ifp = settings.IFP
    response.delete_cookie(ifp.login_cookie_name, path="/api/v1/auth", samesite="Lax")
    response.cookies[ifp.login_cookie_name]["httponly"] = True
    if ifp.cookie_secure:
        response.cookies[ifp.login_cookie_name]["secure"] = True


@router.get("/v1/auth/login", response={302: None}, summary="Start a sign-in",
            description="Answers 302 to Keycloak's sign-in page (authorization code with PKCE S256). With a valid web "
                        "session and no `fresh`, answers 302 to `next` at once. `fresh=1` makes Keycloak ask for the "
                        "password again. `lang` (`en` or `fr`) is passed to Keycloak as `ui_locales`; any other value is "
                        "ignored.")
def login(request: HttpRequest, next: str = "/", fresh: str | None = None, lang: str | None = None):
    target = safe_next(next)
    again = fresh == "1"
    if request.web_session is not None and not again:
        return HttpResponseRedirect(target)
    state, nonce = keycloak.new_random(), keycloak.new_random()
    verifier, challenge = keycloak.new_pkce()
    cookie = crypto.seal_cookie({"state": state, "nonce": nonce, "verifier": verifier, "next": target,
                                 "iat": int(time.time())}, settings.IFP.login_cookie_name)
    response = HttpResponseRedirect(keycloak.authorize_url(state, nonce, challenge, again, lang))
    _set_login_cookie(response, cookie)
    return response


def _fail(code: str):
    response = HttpResponseRedirect(SIGNIN_ERROR + code)
    _clear_login_cookie(response)
    log_event("sign_in_failed", "warning", code=code)
    return response


@router.get("/v1/auth/callback", response={302: None}, summary="Keycloak sends the browser back here",
            description="Answers 302 to `next` with the session cookie and a new CSRF cookie, or 302 to "
                        "/signin?error=<code> with code sign_in_expired, sign_in_failed, sign_in_not_configured or "
                        "identity_unavailable.")
def callback(request: HttpRequest, code: str | None = None, state: str | None = None, error: str | None = None):
    ifp = settings.IFP
    started = crypto.open_cookie(request.COOKIES.get(ifp.login_cookie_name, ""), ifp.login_cookie_name)
    if (started is None or not isinstance(started.get("iat"), int)
            or not 0 <= time.time() - started["iat"] <= LOGIN_MAX_AGE
            or not isinstance(state, str) or started.get("state") != state):
        return _fail("sign_in_expired")
    if error is not None or not code:
        return _fail("sign_in_failed")
    try:
        tokens = keycloak.code_swap(code, started["verifier"])
    except keycloak.KeycloakError as exc:
        if exc.kind == "client_refused":
            log_event("oidc_client_refused", "error", step="code_swap", error=exc.error)
            return _fail("sign_in_not_configured")
        return _fail("identity_unavailable" if exc.kind == "unavailable" else "sign_in_failed")
    try:
        id_claims = keycloak.verify_id_token(tokens.id_token, started["nonce"])
        claims = keycloak.access_token_claims(tokens.access_token)
    except keycloak.KeycloakError as exc:
        return _fail("identity_unavailable" if exc.kind == "unavailable" else "sign_in_failed")
    if id_claims.get("sub") != claims.get("sub") or not isinstance(claims.get("sub"), str):
        return _fail("sign_in_failed")
    sessions.purge_expired()
    sessions.delete_of_request(request)  # every sign-in makes a new session key
    value, row = sessions.create(tokens.access_token, tokens.refresh_token, claims)
    response = HttpResponseRedirect(safe_next(started.get("next")))
    sessions.set_cookie(response, value)
    _clear_login_cookie(response)
    rotate_token(request)  # a new CSRF token; Django's middleware sets the cookie
    log_event("sign_in", ids={"user_sub": row.user_sub})
    return response


@router.post("/v1/auth/logout", response={200: SignedOut, 403: ErrorBody}, summary="Sign out",
             description="Deletes the web session, then ends the Keycloak sign-in session from the server with the "
                         "refresh token. Answers 200 also when no session existed. Needs the CSRF header.")
def logout(request: HttpRequest):
    row = sessions.delete_of_request(request)
    if row is not None:
        _, refresh_token = sessions.stored_tokens(row)
        if refresh_token:
            keycloak.logout(refresh_token)
        log_event("sign_out", ids={"user_sub": row.user_sub})
    request.web_session = None
    response = JsonResponse({"signed_out": True, "redirect_to": "/signin"})
    sessions.clear_cookie(response)
    return response


def _region(cell: str) -> str:
    return cell.upper()


@router.get("/v1/me", response={200: Me}, summary="Who is signed in",
            description="Answers 200 also when nobody is signed in (signed_in false). Always sets the CSRF cookie.")
def me(request: HttpRequest):
    get_token(request)  # sets the CSRF cookie, signed in or not
    ifp = settings.IFP
    from portal.config import cell_links

    row = request.web_session
    cells = [{"cell": cell, "region": _region(cell), "url": url, "current": cell == ifp.ifp_cell}
             for cell, url in cell_links(ifp.portal_cell_links)]
    body = {
        "signed_in": row is not None,
        "user": None,
        "cell": ifp.ifp_cell,
        "region": ifp.ifp_region,
        "cells": cells,
        "areas": {"steward": False, "oversight": False},
        "session": None,
        "csrf": {"cookie": settings.CSRF_COOKIE_NAME, "header": "X-CSRFToken"},
        "sign_in_url": "/api/v1/auth/login",
    }
    if row is not None:
        roles = list(row.job_roles or [])
        idle_ends = min(row.last_seen_at + datetime.timedelta(seconds=ifp.session_idle_seconds), row.expires_at)
        body["user"] = {"sub": row.user_sub, "username": row.username, "display_name": row.display_name,
                        "job_roles": roles}
        body["areas"] = {"steward": bool({"data-steward", "compliance-officer"} & set(roles)),
                         "oversight": "compliance-officer" in roles}
        body["session"] = {"auth_time": clock.ts(row.auth_time), "idle_expires_at": clock.ts(idle_ends),
                           "expires_at": clock.ts(row.expires_at)}
    return body
