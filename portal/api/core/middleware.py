"""What every portal request shares (docs/contracts/api/portal.md, 6; README.md, section 4).

request_context (outermost):
- X-IFP-Request-Id: the portal makes a new one for every request and returns it. A value sent
  by a browser is ignored (portal.md, 6). The id is in every log line of the request and goes
  on to ask-service.
- Every response with a status of 400 or above has the standard error body and nothing else,
  also the ones Django or django-ninja make themselves (unknown path, wrong method, refused
  Host header, ...). The 503 of /readyz keeps its own body.
- Every response carries Cache-Control: no-store.
- An exception nobody handled becomes 500 internal_error. It is logged by type and place only.
- A Host header that is not in ALLOWED_HOSTS is refused with 400.
- One log line per request, event "request": method, status, milliseconds and the route
  pattern. Never the real path, a query string, a header value or content.

body_limit: a request body over 64 KiB is refused with 413 payload_too_large before it is read.
"""

import json
import time

from asgiref.sync import iscoroutinefunction
from django.conf import settings
from django.core.exceptions import DisallowedHost
from django.http import HttpResponse, JsonResponse
from django.utils.decorators import sync_and_async_middleware

from ifp_common import errors, ids, request_id
from ifp_common.logging import log_event, where

from core.errors import error_response

HEADER = request_id.HEADER
HEALTH_PATHS = ("/healthz", "/readyz", "/api/healthz", "/api/readyz")


def _begin(request):
    rid = ids.new_request_id()  # a value from the browser is ignored
    request.ifp_request_id = rid
    return rid, request_id.set_request_id(rid), time.monotonic()


def _is_standard_error(response: HttpResponse) -> bool:
    if getattr(response, "streaming", False):
        return False
    if not response.headers.get("Content-Type", "").startswith("application/json"):
        return False
    try:
        body = json.loads(response.content)
    except ValueError:
        return False
    return (
        isinstance(body, dict)
        and set(body) == {"error"}
        and isinstance(body["error"], dict)
        and set(body["error"]) == {"code", "message", "audit_ref"}
    )


def _is_health_answer(request, response: HttpResponse) -> bool:
    # GET /readyz answers 503 with its own body: {"status": "not_ready", "checks": {...}}.
    return response.status_code == 503 and request.path in HEALTH_PATHS


def route_of(request) -> str:
    """The route pattern that served the request (never the real path)."""
    match = getattr(request, "resolver_match", None)
    route = getattr(match, "route", None) if match is not None else None
    return route if isinstance(route, str) else "-"


def _finish(request, response: HttpResponse, rid: str, began: float) -> HttpResponse:
    if response.status_code >= 400 and not _is_standard_error(response) and not _is_health_answer(request, response):
        response = JsonResponse(errors.body_for_status(response.status_code), status=response.status_code)
    response.headers[HEADER] = rid
    response.headers["Cache-Control"] = "no-store"
    quiet = request.path in HEALTH_PATHS and response.status_code < 400
    log_event(
        "request",
        "debug" if quiet else "info",
        method=request.method or "",
        route=route_of(request),
        status=response.status_code,
        ms=int((time.monotonic() - began) * 1000),
    )
    return response


def _refused_host(request) -> HttpResponse | None:
    try:
        request.get_host()
        return None
    except DisallowedHost:
        return JsonResponse(errors.body_for_status(400), status=400)


def _failed(exc: Exception) -> HttpResponse:
    log_event("internal_error", "error", exception=type(exc).__name__, at=where(exc))
    return JsonResponse(errors.body_for_status(500), status=500)


@sync_and_async_middleware
def request_context(get_response):
    if iscoroutinefunction(get_response):

        async def middleware(request):
            rid, token, began = _begin(request)
            try:
                try:
                    response = _refused_host(request) or await get_response(request)
                except Exception as exc:
                    response = _failed(exc)
                return _finish(request, response, rid, began)
            finally:
                request_id.reset_request_id(token)

    else:

        def middleware(request):
            rid, token, began = _begin(request)
            try:
                try:
                    response = _refused_host(request) or get_response(request)
                except Exception as exc:
                    response = _failed(exc)
                return _finish(request, response, rid, began)
            finally:
                request_id.reset_request_id(token)

    return middleware


def _too_large(request) -> HttpResponse | None:
    raw = request.META.get("CONTENT_LENGTH") or ""
    try:
        length = int(raw) if raw else 0
    except ValueError:
        return error_response("validation_failed")
    if length > settings.MAX_BODY_BYTES:
        return error_response("payload_too_large")
    return None


@sync_and_async_middleware
def body_limit(get_response):
    if iscoroutinefunction(get_response):

        async def middleware(request):
            return _too_large(request) or await get_response(request)

    else:

        def middleware(request):
            return _too_large(request) or get_response(request)

    return middleware
