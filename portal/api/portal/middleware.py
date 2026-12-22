"""What every portal request shares with the other in-house services (README.md, section 4).

- X-IFP-Request-Id: taken from the request if well formed, made otherwise; returned on every
  response; present in every log line of the request.
- Every response with a status of 400 or above has the standard error body and nothing else,
  also the ones Django or django-ninja make themselves (unknown path, wrong method, refused
  Host header, ...).
- An exception nobody handled becomes 500 internal_error. It is logged by type and place only.
- A Host header that is not in ALLOWED_HOSTS is refused with 400 (Django itself checks the
  header only when some code asks for the host).
- One log line per request: method, status, milliseconds. Never the path or the content.
"""

import json
import time

from asgiref.sync import iscoroutinefunction
from django.core.exceptions import DisallowedHost
from django.http import HttpResponse, JsonResponse
from django.utils.decorators import sync_and_async_middleware

from ifp_common import errors, request_id
from ifp_common.logging import log_event, where

HEADER = request_id.HEADER
_QUIET_PATHS = ("/healthz", "/readyz", "/api/healthz", "/api/readyz")


def _begin(request):
    rid = request_id.accept_or_new(request.headers.get(HEADER))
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
    return response.status_code == 503 and request.path in _QUIET_PATHS


def _finish(request, response: HttpResponse, rid: str, began: float) -> HttpResponse:
    if response.status_code >= 400 and not _is_standard_error(response) and not _is_health_answer(request, response):
        response = JsonResponse(errors.body_for_status(response.status_code), status=response.status_code)
    response.headers[HEADER] = rid
    quiet = request.path in _QUIET_PATHS and response.status_code < 400
    log_event(
        "http.request",
        "debug" if quiet else "info",
        method=request.method or "",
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
