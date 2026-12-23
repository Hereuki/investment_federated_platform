"""CSRF and the web session, for every path under /api/ (docs/contracts/api/portal.md, 5.6 and 6).

In this order:

1. A changing request (POST, PUT, PATCH, DELETE) must carry X-CSRFToken equal to the CSRF
   cookie, and its Origin header, when present, must equal PORTAL_PUBLIC_URL. Otherwise 403
   csrf_failed. (django-ninja marks its views exempt from Django's own check; the check is
   made here, with Django's own code, for every view alike.)
2. The web session is looked up from the session cookie; an ended one is deleted.
3. A path that needs a session and has none: 401 unauthenticated, nothing passed on. The paths
   that need none: /api/v1/auth/login, /api/v1/auth/callback, /api/v1/auth/logout, /api/v1/me
   and the health paths.
4. When the portal's database cannot be reached: 503 portal_db_unavailable.

When a session ended during the request (refresh refused, idle, too old), the response clears
the session cookie.
"""

from __future__ import annotations

from django.conf import settings
from django.db import DatabaseError
from django.middleware.csrf import CsrfViewMiddleware

from ifp_common.logging import log_event

from accounts import sessions
from core.errors import error_response

UNSAFE = ("POST", "PUT", "PATCH", "DELETE")
NO_SESSION_NEEDED = ("/api/v1/auth/login", "/api/v1/auth/callback", "/api/v1/auth/logout", "/api/v1/me")
NO_SESSION_LOOKUP = ("/api/healthz", "/api/readyz", "/api/docs")


def _no_view(request):  # the callback Django's CSRF check is asked about
    return None


_no_view.csrf_exempt = False


def csrf_refused(request) -> bool:
    origin = request.headers.get("Origin")
    if origin is not None and origin.rstrip("/") != settings.IFP.portal_public_url:
        return True
    checker = CsrfViewMiddleware(lambda r: None)
    request.csrf_processing_done = False
    checker.process_request(request)
    return checker.process_view(request, _no_view, (), {}) is not None


def needs_session(path: str) -> bool:
    if path == "/api/openapi.json":
        return True
    return path.startswith("/api/v1") and path not in NO_SESSION_NEEDED


def web_session(get_response):
    def middleware(request):
        path = request.path
        request.web_session = None
        request.web_session_ended = False
        if not path.startswith("/api/") or path in NO_SESSION_LOOKUP:
            return get_response(request)
        if request.method in UNSAFE and csrf_refused(request):
            log_event("csrf_refused", "warning")
            return error_response("csrf_failed")
        had_cookie = settings.SESSION_COOKIE_NAME in request.COOKIES
        try:
            request.web_session = sessions.from_request(request)
        except DatabaseError as exc:
            log_event("portal_db_unreachable", "warning", exception=type(exc).__name__)
            return error_response("portal_db_unavailable")
        if request.web_session is None and needs_session(path):
            response = error_response("unauthenticated")
            if had_cookie:
                sessions.clear_cookie(response)
            return response
        stale_cookie = had_cookie and request.web_session is None
        response = get_response(request)
        if (request.web_session_ended or stale_cookie) and had_cookie \
                and settings.SESSION_COOKIE_NAME not in response.cookies:
            sessions.clear_cookie(response)
        return response

    return middleware
