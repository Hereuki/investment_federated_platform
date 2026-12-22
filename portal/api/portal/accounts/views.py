"""Sign-in, sign-out and "who am I" (docs/contracts/api/portal.md, 5.2, 5.5, 7.2)."""

import hashlib
import secrets

import jwt
from django.conf import settings
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect, JsonResponse
from ninja import Router

from ifp_common.logging import log_event

from portal import platform_client
from portal.accounts import websession as ws

router = Router()

clear_session_cookie = ws.clear_session_cookie


def _ifp():
    return settings.IFP


def _redirect_uri() -> str:
    return _ifp().portal_public_url.rstrip("/") + "/api/v1/auth/callback"


def _no_store(response: HttpResponse) -> HttpResponse:
    response["Cache-Control"] = "no-store"
    return response


def _to_signin(code: str) -> HttpResponse:
    response = _no_store(HttpResponseRedirect(f"/signin?error={code}"))
    ws.clear_login_cookie(response)
    return response


@router.get("/auth/login", include_in_schema=False)
def login(request: HttpRequest, next: str = "/", fresh: str | None = None):
    target = ws.safe_next(next)
    if fresh != "1" and ws.find_session(request) is not None:
        return _no_store(HttpResponseRedirect(target))
    state, nonce, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    params = {
        "response_type": "code",
        "client_id": _ifp().oidc_client_id,
        "redirect_uri": _redirect_uri(),
        "scope": "openid",
        "state": state,
        "nonce": nonce,
        "code_challenge": ws.b64url(hashlib.sha256(verifier.encode()).digest()),
        "code_challenge_method": "S256",
    }
    if fresh == "1":
        params["prompt"] = "login"
    response = _no_store(HttpResponseRedirect(platform_client.browser_auth_url(params)))
    ws.set_login_cookie(response, {"state": state, "nonce": nonce, "verifier": verifier, "next": target})
    return response


@router.get("/auth/callback", include_in_schema=False)
def callback(request: HttpRequest, code: str | None = None, state: str | None = None, error: str | None = None):
    pending = ws.read_login_cookie(request)
    if pending is None or not state or not secrets.compare_digest(str(pending.get("state", "")), state):
        return _to_signin("sign_in_expired")
    if error or not code:
        return _to_signin("sign_in_failed")
    try:
        status, body = platform_client.token_request(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": _redirect_uri(),
                "code_verifier": pending["verifier"],
            }
        )
        if status != 200:
            if body.get("error") in ("unauthorized_client", "invalid_client"):
                log_event("oidc_client_refused", "error")
                return _to_signin("sign_in_not_configured")
            return _to_signin("sign_in_failed")
        platform_client.verify_id_token(str(body.get("id_token", "")), pending["nonce"])
        if not body.get("access_token"):
            return _to_signin("sign_in_failed")
    except platform_client.KeycloakUnreachable:
        return _to_signin("identity_unavailable")
    except (jwt.PyJWTError, ValueError, KeyError):
        return _to_signin("sign_in_failed")
    cookie = ws.create_session(body, request.COOKIES.get(_ifp().session_cookie_name))
    response = _no_store(HttpResponseRedirect(pending.get("next") or "/"))
    ws.set_session_cookie(response, cookie)
    ws.ensure_csrf_cookie(request, response)
    ws.clear_login_cookie(response)
    return response


@router.post("/auth/logout", include_in_schema=False)
def logout(request: HttpRequest):
    ws.check_csrf(request)
    row = ws.find_session(request)
    if row is not None:
        refresh = ws.end_session(row)
        if refresh and not platform_client.logout(refresh):
            log_event("keycloak_logout_failed", "warning")
    response = _no_store(JsonResponse({"signed_out": True, "redirect_to": "/signin"}))
    ws.clear_session_cookie(response)
    return response


def _cells() -> list[dict]:
    out = []
    for pair in _ifp().portal_cell_links.split(","):
        cell, _, url = pair.strip().partition("=")
        if cell and url:
            out.append({"cell": cell, "region": cell.upper(), "url": url, "current": cell == _ifp().ifp_cell})
    return out


def _ts(value) -> str | None:
    return value.strftime("%Y-%m-%dT%H:%M:%SZ") if value else None


@router.get("/me", include_in_schema=False)
def me(request: HttpRequest):
    row = ws.find_session(request)
    roles = list(row.job_roles) if row else []
    body = {
        "signed_in": row is not None,
        "user": (
            {"sub": row.user_sub, "username": row.username, "display_name": row.display_name, "job_roles": roles}
            if row
            else None
        ),
        "cell": _ifp().ifp_cell,
        "region": _ifp().ifp_region,
        "cells": _cells(),
        "areas": {
            "steward": bool({"data-steward", "compliance-officer"} & set(roles)),
            "oversight": "compliance-officer" in roles,
        },
        "session": (
            {
                "auth_time": _ts(row.auth_time),
                "idle_expires_at": _ts(row.last_seen_at + ws.dt.timedelta(seconds=_ifp().session_idle_seconds)),
                "expires_at": _ts(row.expires_at),
            }
            if row
            else None
        ),
        "csrf": {"cookie": _ifp().csrf_cookie_name, "header": ws.CSRF_HEADER},
        "sign_in_url": "/api/v1/auth/login",
    }
    response = _no_store(JsonResponse(body))
    ws.ensure_csrf_cookie(request, response)
    return response
