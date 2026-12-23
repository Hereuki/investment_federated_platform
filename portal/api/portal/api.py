"""The API the React pages call, under /api/ (django-ninja; docs/contracts/api/portal.md, 7).

The OpenAPI document of this API is served at /api/openapi.json (a web session is needed) and
committed at portal/api-contract/portal.openapi.json (python manage.py export_openapi_schema).
The browsable page /api/docs exists only with PORTAL_DEV_DOCS=true.

Errors: every refusal has the standard body (core/errors.py). Validation errors of django-ninja
become 422 validation_failed, an unreachable database 503 portal_db_unavailable.
"""

from django.conf import settings
from django.core.exceptions import RequestDataTooBig
from django.db import DatabaseError
from django.http import HttpRequest, JsonResponse
from ninja import NinjaAPI
from ninja.errors import HttpError, ValidationError

from ifp_common import errors
from ifp_common.errors import IfpError
from ifp_common.logging import log_event

from accounts.api import router as accounts_router
from ask.api import router as ask_router
from contexts.api import router as contexts_router
from conversations.api import router as conversations_router
from core import health
from core.errors import error_response, ifp_error_response
from feedback.api import router as feedback_router
from library.api import router as library_router
from oversight.api import router as oversight_router
from stewardship.api import router as stewardship_router

DESCRIPTION = (
    "The portal's API (docs/contracts/api/portal.md). Same-origin only. Sign in with GET /api/v1/auth/login; the "
    "browser then holds an opaque session cookie (HttpOnly, Path=/api) and a CSRF cookie. Every POST, PUT, PATCH and "
    "DELETE needs the header X-CSRFToken with the value of the CSRF cookie. Errors have the body "
    '{"error": {"code", "message", "audit_ref"}}. Bodies passed through from ask-service are returned unchanged.'
)

api = NinjaAPI(
    title="portal",
    version="1.0.0",
    description=DESCRIPTION,
    openapi_url="/openapi.json",
    docs_url="/docs" if getattr(settings.IFP, "portal_dev_docs", False) else None,
    urls_namespace="api",
)


@api.exception_handler(IfpError)
def ifp_error(request: HttpRequest, exc: IfpError) -> JsonResponse:
    return ifp_error_response(exc)


@api.exception_handler(ValidationError)
def validation_error(request: HttpRequest, exc: ValidationError) -> JsonResponse:
    return error_response("validation_failed")


@api.exception_handler(HttpError)
def http_error(request: HttpRequest, exc: HttpError) -> JsonResponse:
    if exc.status_code == 400:  # a body django-ninja cannot read (not JSON): the wrong shape
        return error_response("validation_failed")
    return JsonResponse(errors.body_for_status(exc.status_code), status=exc.status_code)


@api.exception_handler(RequestDataTooBig)
def too_big(request: HttpRequest, exc: RequestDataTooBig) -> JsonResponse:
    return error_response("payload_too_large")


@api.exception_handler(DatabaseError)
def database_down(request: HttpRequest, exc: DatabaseError) -> JsonResponse:
    log_event("portal_db_unreachable", "warning", exception=type(exc).__name__)
    return error_response("portal_db_unavailable")


@api.api_operation(["GET", "HEAD"], "/healthz", include_in_schema=False)
def healthz(request: HttpRequest) -> JsonResponse:
    return JsonResponse(health.healthz_body())


@api.api_operation(["GET", "HEAD"], "/readyz", include_in_schema=False)
def readyz(request: HttpRequest) -> JsonResponse:
    status, body = health.readyz_answer()
    return JsonResponse(body, status=status)


for router in (accounts_router, contexts_router, ask_router, feedback_router, conversations_router, library_router,
               stewardship_router, oversight_router):
    api.add_router("/", router)
