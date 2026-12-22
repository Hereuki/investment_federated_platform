"""The web session, its cookies, CSRF, and the person's token for one platform call
(docs/contracts/api/portal.md, 5.1 to 5.4, 5.6)."""

import base64
import datetime as dt
import hashlib
import hmac
import json
import os
import secrets
import urllib.parse

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.conf import settings
from django.db import transaction
from django.http import HttpRequest, HttpResponse

from ifp_common.errors import IfpError
from ifp_common.keys import load_secret
from ifp_common.logging import log_event

from portal import platform_client
from portal.accounts.models import WebSession

UNAUTHENTICATED = "You are not signed in, or your session has ended. Sign in again."
CSRF_HEADER = "X-CSRFToken"
LOGIN_MAX_SECONDS = 600
REFRESH_BEFORE_SECONDS = 30


def _ifp():
    return settings.IFP


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def login_cookie_name() -> str:
    return f"ifp_{_ifp().ifp_cell}_login"


# ------------------------------------------------------------------ encryption (token-enc.key)

_key_cache: dict = {}


def _aead() -> AESGCM:
    if "key" not in _key_cache:
        _key_cache["key"] = load_secret("token-enc", _ifp().ifp_keys_dir)
    return AESGCM(_key_cache["key"])


def encrypt(plain: bytes, associated: str) -> bytes:
    nonce = os.urandom(12)
    return nonce + _aead().encrypt(nonce, plain, associated.encode())


def decrypt(blob: bytes, associated: str) -> bytes:
    blob = bytes(blob)
    return _aead().decrypt(blob[:12], blob[12:], associated.encode())


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64url(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


# ------------------------------------------------------------------ cookies


def _set(response: HttpResponse, name: str, value: str, *, path: str, max_age: int, httponly: bool) -> None:
    response.set_cookie(
        name, value, max_age=max_age, path=path, secure=_ifp().cookie_secure, httponly=httponly, samesite="Lax"
    )


def set_session_cookie(response: HttpResponse, value: str) -> None:
    _set(response, _ifp().session_cookie_name, value, path="/api", max_age=_ifp().session_max_seconds, httponly=True)


def clear_session_cookie(response: HttpResponse) -> None:
    response.delete_cookie(_ifp().session_cookie_name, path="/api", samesite="Lax")


def ensure_csrf_cookie(request: HttpRequest, response: HttpResponse) -> None:
    value = request.COOKIES.get(_ifp().csrf_cookie_name) or b64url(secrets.token_bytes(32))
    _set(response, _ifp().csrf_cookie_name, value, path="/", max_age=_ifp().session_max_seconds, httponly=False)


def set_login_cookie(response: HttpResponse, data: dict) -> None:
    data = dict(data, iat=int(now().timestamp()))
    value = b64url(encrypt(json.dumps(data).encode(), "login"))
    _set(response, login_cookie_name(), value, path="/api/v1/auth", max_age=LOGIN_MAX_SECONDS, httponly=True)


def read_login_cookie(request: HttpRequest) -> dict | None:
    raw = request.COOKIES.get(login_cookie_name())
    if not raw:
        return None
    try:
        data = json.loads(decrypt(unb64url(raw), "login"))
    except Exception:
        return None
    if not isinstance(data, dict) or now().timestamp() - data.get("iat", 0) > LOGIN_MAX_SECONDS:
        return None
    return data


def clear_login_cookie(response: HttpResponse) -> None:
    response.delete_cookie(login_cookie_name(), path="/api/v1/auth", samesite="Lax")


# ------------------------------------------------------------------ CSRF


def check_csrf(request: HttpRequest) -> None:
    """Every POST, PUT, PATCH, DELETE: header X-CSRFToken equals the CSRF cookie; an Origin
    header, when present, equals PORTAL_PUBLIC_URL. Otherwise 403 csrf_failed."""
    cookie = request.COOKIES.get(_ifp().csrf_cookie_name, "")
    header = request.headers.get(CSRF_HEADER, "")
    origin = request.headers.get("Origin")
    public = _ifp().portal_public_url.rstrip("/")
    if not cookie or not header or not hmac.compare_digest(cookie, header) or (origin is not None and origin != public):
        raise IfpError(403, "csrf_failed", "The request could not be verified. Reload the page and try again.")


# ------------------------------------------------------------------ the session


def _key_of(cookie_value: str) -> str:
    return hashlib.sha256(cookie_value.encode()).hexdigest()


def find_session(request: HttpRequest) -> WebSession | None:
    """The web session of this request, or None. An ended session is deleted."""
    value = request.COOKIES.get(_ifp().session_cookie_name)
    if not value or len(value) > 128:
        return None
    row = WebSession.objects.filter(session_key=_key_of(value)).first()
    if row is None:
        return None
    moment = now()
    if moment >= row.expires_at or moment - row.last_seen_at > dt.timedelta(seconds=_ifp().session_idle_seconds):
        row.delete()
        return None
    if moment - row.last_seen_at > dt.timedelta(seconds=60):
        WebSession.objects.filter(pk=row.pk).update(last_seen_at=moment)
        row.last_seen_at = moment
    return row


def require_session(request: HttpRequest) -> WebSession:
    row = find_session(request)
    if row is None:
        raise IfpError(401, "unauthenticated", UNAUTHENTICATED)
    return row


def _display(claims: dict) -> dict:
    groups = claims.get("ifp_groups") or []
    return {
        "user_sub": str(claims.get("sub", "")),
        "username": str(claims.get("preferred_username") or ""),
        "display_name": str(claims.get("name") or claims.get("preferred_username") or ""),
        "job_roles": [g.split("/", 2)[2] for g in groups if isinstance(g, str) and g.startswith("/roles/")],
    }


def _epoch(value) -> dt.datetime | None:
    return dt.datetime.fromtimestamp(int(value), dt.timezone.utc) if isinstance(value, (int, float)) else None


def _store_tokens(row: WebSession, access: str, refresh: str) -> None:
    claims = platform_client.unverified_claims(access)
    for name, value in _display(claims).items():
        setattr(row, name, value)
    row.access_token_enc = encrypt(access.encode(), f"{row.session_key}:access_token_enc")
    row.refresh_token_enc = encrypt(refresh.encode(), f"{row.session_key}:refresh_token_enc")
    row.access_expires_at = _epoch(claims.get("exp")) or now()
    row.auth_time = _epoch(claims.get("auth_time"))


def create_session(tokens: dict, old_cookie: str | None) -> str:
    """A new web session from the tokens of a code swap. Returns the new cookie value."""
    moment = now()
    WebSession.objects.filter(expires_at__lte=moment).delete()  # clean-up at sign-in time
    if old_cookie:
        WebSession.objects.filter(session_key=_key_of(old_cookie)).delete()
    value = b64url(secrets.token_bytes(32))
    row = WebSession(
        session_key=_key_of(value),
        created_at=moment,
        last_seen_at=moment,
        expires_at=moment + dt.timedelta(seconds=_ifp().session_max_seconds),
    )
    _store_tokens(row, tokens["access_token"], tokens.get("refresh_token", ""))
    row.save()
    log_event("sign_in", ids={"user_sub": row.user_sub})
    return value


def end_session(row: WebSession) -> str:
    """Deletes the row; returns the refresh token for Keycloak's logout."""
    try:
        refresh = decrypt(row.refresh_token_enc, f"{row.session_key}:refresh_token_enc").decode()
    except Exception:
        refresh = ""
    row.delete()
    log_event("sign_out", ids={"user_sub": row.user_sub})
    return refresh


def _keycloak_error(status: int, body: dict) -> IfpError:
    error = body.get("error", "")
    if error == "invalid_grant":
        return IfpError(401, "unauthenticated", UNAUTHENTICATED)
    if error in ("invalid_client", "unauthorized_client"):
        log_event("oidc_client_refused", "error")
    return IfpError(503, "identity_unavailable", "The sign-in service cannot be reached. Try again in a moment.")


def platform_token(row: WebSession) -> str:
    """Refresh if needed (5.4, step 1), then exchange (step 2). The exchanged token is used for
    one call and never stored."""
    try:
        with transaction.atomic():
            locked = WebSession.objects.select_for_update().get(pk=row.pk)
            access = decrypt(locked.access_token_enc, f"{locked.session_key}:access_token_enc").decode()
            if locked.access_expires_at - now() < dt.timedelta(seconds=REFRESH_BEFORE_SECONDS):
                refresh = decrypt(locked.refresh_token_enc, f"{locked.session_key}:refresh_token_enc").decode()
                status, body = platform_client.token_request(
                    {"grant_type": "refresh_token", "refresh_token": refresh}
                )
                if status != 200 or "access_token" not in body:
                    raise _keycloak_error(status, body)
                access = body["access_token"]
                _store_tokens(locked, access, body.get("refresh_token", refresh))
                locked.save()
                log_event("token_refreshed", ids={"user_sub": locked.user_sub})
        status, body = platform_client.token_request(
            {
                "grant_type": platform_client.TOKEN_EXCHANGE,
                "subject_token": access,
                "subject_token_type": platform_client.ACCESS_TOKEN_TYPE,
                "requested_token_type": platform_client.ACCESS_TOKEN_TYPE,
                "audience": _ifp().platform_audience,
                "scope": f"ifp-aud-platform-{_ifp().ifp_cell}",
            }
        )
    except platform_client.KeycloakUnreachable as exc:
        raise IfpError(503, "identity_unavailable", "The sign-in service cannot be reached. Try again in a moment.") from exc
    except WebSession.DoesNotExist as exc:
        raise IfpError(401, "unauthenticated", UNAUTHENTICATED) from exc
    except IfpError as exc:
        if exc.status == 401:
            WebSession.objects.filter(pk=row.pk).delete()  # Keycloak ended the sign-in
        raise
    if status != 200 or "access_token" not in body:
        error = _keycloak_error(status, body)
        if error.status == 401:
            WebSession.objects.filter(pk=row.pk).delete()
        raise error
    return body["access_token"]


def safe_next(value: str | None) -> str:
    """A path of this site, or "/" (5.2)."""
    if not value or not value.startswith("/") or value.startswith("//") or value.startswith("/\\"):
        return "/"
    if urllib.parse.urlsplit(value).scheme or "\\" in value:
        return "/"
    return value
