"""Refresh and exchange, before every call to ask-service (docs/contracts/api/portal.md, 5.4).

    1. Refresh if needed: if the stored access token expires in less than 30 seconds, Keycloak's
       refresh grant; the new tokens replace the old ones in the row. Refreshes of one session
       are serialised by a row lock.
    2. Exchange: the access token for a token of the platform audience of this cell
       (audience=PLATFORM_AUDIENCE, scope=ifp-aud-platform-<cell>). Used for one call, then
       dropped. Never cached, never stored, never logged.

    Keycloak answers                          the portal
    invalid_grant                             deletes the web session; 401 unauthenticated
    invalid_client, unauthorized_client       503 identity_unavailable; log oidc_client_refused
    not reachable, a 5xx                      503 identity_unavailable; the session is kept
"""

from __future__ import annotations

import datetime

from django.conf import settings
from django.db import transaction

from ifp_common import clock
from ifp_common.logging import log_event

from accounts import crypto, sessions
from accounts.models import WebSession
from core.errors import Unauthenticated, portal_error
from platform_client import keycloak

REFRESH_BEFORE = datetime.timedelta(seconds=30)


def _end(request, row_key: str, user_sub: str | None, why: str) -> Unauthenticated:
    WebSession.objects.filter(pk=row_key).delete()
    request.web_session = None
    request.web_session_ended = True
    log_event("session_ended", ids={"user_sub": user_sub}, why=why)
    return Unauthenticated()


def _identity_error(error: keycloak.KeycloakError, step: str):
    if error.kind in ("client_refused", "refused"):
        log_event("oidc_client_refused", "error", step=step, error=error.error or error.kind)
    else:
        log_event("identity_unreachable", "warning", step=step)
    return portal_error("identity_unavailable")


def current_access_token(request, *, force_refresh: bool = False) -> str:
    """The person's access token, refreshed first if it ends within 30 seconds (or when forced)."""
    row = getattr(request, "web_session", None)
    if row is None:
        raise Unauthenticated()
    key, user_sub = row.session_key, row.user_sub
    outcome = None
    with transaction.atomic():
        locked = WebSession.objects.select_for_update().filter(pk=key).first()
        if locked is None:
            outcome = "gone"
        else:
            access, refresh_token = sessions.stored_tokens(locked)
            if access is None or refresh_token is None:
                outcome = "unreadable"
            elif force_refresh or locked.access_expires_at - clock.now() < REFRESH_BEFORE:
                try:
                    tokens = keycloak.refresh(refresh_token)
                    claims = keycloak.access_token_claims(tokens.access_token)
                except keycloak.KeycloakError as error:
                    if error.kind == "invalid_grant":
                        outcome = "refresh_refused"
                    else:
                        raise _identity_error(error, "refresh") from None
                else:
                    access = tokens.access_token
                    copy = sessions.display_copy(claims)
                    if copy["user_sub"] != locked.user_sub:
                        outcome = "other_person"
                    else:
                        locked.access_token_enc = crypto.seal_token(access, key, "access_token_enc")
                        if tokens.refresh_token:
                            locked.refresh_token_enc = crypto.seal_token(tokens.refresh_token, key, "refresh_token_enc")
                        exp = claims.get("exp")
                        locked.access_expires_at = (datetime.datetime.fromtimestamp(exp, tz=datetime.timezone.utc)
                                                    if isinstance(exp, int) else clock.now())
                        locked.username, locked.display_name = copy["username"], copy["display_name"]
                        locked.job_roles = copy["job_roles"]
                        locked.save(update_fields=["access_token_enc", "refresh_token_enc", "access_expires_at",
                                                   "username", "display_name", "job_roles"])
                        request.web_session = locked
                        log_event("token_refreshed", ids={"user_sub": user_sub})
    if outcome is not None:
        raise _end(request, key, user_sub, outcome)
    return access


def platform_token(request, *, audience: str | None = None, scope: str | None = None,
                   force_refresh: bool = False) -> str:
    """An exchanged token for one call to ask-service. Default: this cell's platform."""
    ifp = settings.IFP
    access = current_access_token(request, force_refresh=force_refresh)
    try:
        return keycloak.exchange(access, audience or ifp.platform_audience, scope or ifp.platform_scope)
    except keycloak.KeycloakError as error:
        if error.kind == "invalid_grant":
            row = request.web_session
            raise _end(request, row.session_key, row.user_sub, "exchange_refused") from None
        raise _identity_error(error, "exchange") from None


def remote_platform_token(request, cell: str) -> str:
    """A cross-region question: the second exchange, for the other cell's platform (portal.md, 7.9)."""
    return platform_token(request, audience=f"ifp-platform-{cell}", scope=f"ifp-aud-platform-{cell}")
