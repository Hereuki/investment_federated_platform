"""The API the React pages call, under /api/ (django-ninja).

Skeleton: only the two health answers are real. Every path under /api/v1/ answers
501 not_implemented with the standard error body. The portal branch replaces the catch-all
below by the real routes (docs/contracts/api/portal.md).
"""

from django.http import HttpRequest, JsonResponse
from ninja import NinjaAPI

from ifp_common.errors import IfpError

from portal import health

NOT_IMPLEMENTED_MESSAGE = "The portal is a skeleton stub. This path is not built yet."

# No documentation pages: the portal publishes only the paths its contract names.
api = NinjaAPI(title="portal", docs_url=None, openapi_url=None)


@api.exception_handler(IfpError)
def ifp_error(request: HttpRequest, exc: IfpError) -> JsonResponse:
    return JsonResponse(exc.body(), status=exc.status)


@api.get("/healthz", include_in_schema=False)
def healthz(request: HttpRequest) -> JsonResponse:
    return JsonResponse(health.healthz_body())


@api.get("/readyz", include_in_schema=False)
def readyz(request: HttpRequest) -> JsonResponse:
    status, body = health.readyz_answer()
    return JsonResponse(body, status=status)


_ALL_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE"]


@api.api_operation(_ALL_METHODS, "/v1", include_in_schema=False)
@api.api_operation(_ALL_METHODS, "/v1/", include_in_schema=False)
def not_implemented_root(request: HttpRequest):
    raise IfpError(501, "not_implemented", NOT_IMPLEMENTED_MESSAGE)


@api.api_operation(_ALL_METHODS, "/v1/{path:rest}", include_in_schema=False)
def not_implemented(request: HttpRequest, rest: str):
    raise IfpError(501, "not_implemented", NOT_IMPLEMENTED_MESSAGE)
