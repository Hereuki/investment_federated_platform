"""The web session (docs/contracts/api/portal.md, 5.3).

The browser holds 32 random bytes as base64url (43 characters) in the cookie
SESSION_COOKIE_NAME. The portal stores only their SHA-256. A session ends when it was not used
for SESSION_IDLE_SECONDS, or SESSION_MAX_SECONDS after sign-in: the row is deleted, the cookie
is cleared, the request is answered 401 unauthenticated.
"""

from __future__ import annotations

import datetime
import hashlib
import re
import secrets

from django.conf import settings

from ifp_common import clock
from ifp_common.logging import log_event

from accounts import crypto
from accounts.models import WebSession

COOKIE_VALUE = re.compile(r"^[A-Za-z0-9_-]{43}$")
LAST_SEEN_STEP = datetime.timedelta(seconds=60)
ROLE_PREFIX = "/roles/"


def key_of(cookie_value: str) -> str:
    """session_key: the lower-case hex SHA-256 of the cookie value."""
    return hashlib.sha256(cookie_value.encode("ascii")).hexdigest()


def _cookie_value(request) -> str | None:
    value = request.COOKIES.get(settings.SESSION_COOKIE_NAME)
    return value if isinstance(value, str) and COOKIE_VALUE.fullmatch(value) else None


def ended(row: WebSession, now: datetime.datetime) -> bool:
    idle = datetime.timedelta(seconds=settings.IFP.session_idle_seconds)
    return now >= row.expires_at or now - row.last_seen_at > idle


def from_request(request) -> WebSession | None:
    """The web session of this request, or None. An ended session is deleted here."""
    value = _cookie_value(request)
    if value is None:
        return None
    key = key_of(value)
    row = WebSession.objects.filter(pk=key).first()
    if row is None:
        return None
    now = clock.now()
    if ended(row, now):
        WebSession.objects.filter(pk=key).delete()
        log_event("session_ended", ids={"user_sub": row.user_sub})
        return None
    if now - row.last_seen_at >= LAST_SEEN_STEP:  # written at most once a minute
        WebSession.objects.filter(pk=key).update(last_seen_at=now)
        row.last_seen_at = now
    return row


def display_copy(claims: dict) -> dict:
    """What the screen shows of the person, from the access token (portal.md, 5.3)."""
    groups = claims.get("ifp_groups")
    roles = []
    if isinstance(groups, list):
        roles = sorted({g[len(ROLE_PREFIX):] for g in groups if isinstance(g, str) and g.startswith(ROLE_PREFIX)
                        and len(g) > len(ROLE_PREFIX)})
    username = claims.get("preferred_username")
    name = claims.get("name")
    return {
        "user_sub": str(claims["sub"])[:64],
        "username": username[:150] if isinstance(username, str) else None,
        "display_name": name[:200] if isinstance(name, str) else None,
        "job_roles": roles,
    }


def _moment(value, fallback: datetime.datetime) -> datetime.datetime:
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return datetime.datetime.fromtimestamp(value, tz=datetime.timezone.utc)
    return fallback


def create(access_token: str, refresh_token: str, claims: dict) -> tuple[str, WebSession]:
    """A new web session after a sign-in. Returns the cookie value and the row."""
    now = clock.now()
    value = secrets.token_urlsafe(32)  # 32 random bytes, 43 characters
    key = key_of(value)
    row = WebSession(
        session_key=key,
        **display_copy(claims),
        access_token_enc=crypto.seal_token(access_token, key, "access_token_enc"),
        refresh_token_enc=crypto.seal_token(refresh_token, key, "refresh_token_enc"),
        access_expires_at=_moment(claims.get("exp"), now),
        auth_time=_moment(claims.get("auth_time"), _moment(claims.get("iat"), now)),
        created_at=now,
        last_seen_at=now,
        expires_at=now + datetime.timedelta(seconds=settings.IFP.session_max_seconds),
    )
    row.save(force_insert=True)
    return value, row


def delete_of_request(request) -> WebSession | None:
    """Deletes the web session the browser presents, if any; returns the deleted row."""
    value = _cookie_value(request)
    if value is None:
        return None
    key = key_of(value)
    row = WebSession.objects.filter(pk=key).first()
    if row is not None:
        WebSession.objects.filter(pk=key).delete()
    return row


def purge_expired() -> int:
    """Deletes sessions past their limits (done at every sign-in; no background worker)."""
    now = clock.now()
    idle = datetime.timedelta(seconds=settings.IFP.session_idle_seconds)
    from django.db.models import Q

    deleted, _ = WebSession.objects.filter(Q(expires_at__lte=now) | Q(last_seen_at__lt=now - idle)).delete()
    return deleted


def stored_tokens(row: WebSession) -> tuple[str | None, str | None]:
    return (crypto.open_token(row.access_token_enc, row.session_key, "access_token_enc"),
            crypto.open_token(row.refresh_token_enc, row.session_key, "refresh_token_enc"))


# ------------------------------------------------------------------ cookies (portal.md, 5.1)


def set_cookie(response, value: str) -> None:
    response.set_cookie(settings.SESSION_COOKIE_NAME, value, max_age=settings.IFP.session_max_seconds, path="/api",
                        httponly=True, samesite="Lax", secure=settings.IFP.cookie_secure)


def clear_cookie(response) -> None:
    response.delete_cookie(settings.SESSION_COOKIE_NAME, path="/api", samesite="Lax")
    if settings.IFP.cookie_secure:
        response.cookies[settings.SESSION_COOKIE_NAME]["secure"] = True
    response.cookies[settings.SESSION_COOKIE_NAME]["httponly"] = True
