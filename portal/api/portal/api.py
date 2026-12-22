"""The API the React pages call, under /api/ (django-ninja; docs/contracts/api/portal.md).

Built in the demo branch (the one end-to-end path):
    GET  /api/v1/auth/login, GET /api/v1/auth/callback, POST /api/v1/auth/logout, GET /api/v1/me
    GET  /api/v1/contexts
    POST /api/v1/turns, GET /api/v1/turns/{turn_id}/events, GET /api/v1/turns/{turn_id}
Every other path under /api/v1/ answers 501 not_implemented (README, "Not built in the demo branch").
"""

from django.http import HttpRequest, JsonResponse
from ninja import NinjaAPI, Router

from ifp_common.errors import IfpError

from portal import health
from portal.accounts import views as accounts
from portal.ask import views as ask

NOT_IMPLEMENTED_MESSAGE = "This path is not built in the demo branch."

# No documentation pages: the portal publishes only the paths its contract names.
api = NinjaAPI(title="portal", docs_url=None, openapi_url=None)


@api.exception_handler(IfpError)
def ifp_error(request: HttpRequest, exc: IfpError) -> JsonResponse:
    response = JsonResponse(exc.body(), status=exc.status)
    response["Cache-Control"] = "no-store"
    if exc.status == 401 and exc.code == "unauthenticated":
        accounts.clear_session_cookie(response)
    return response


@api.get("/healthz", include_in_schema=False)
def healthz(request: HttpRequest) -> JsonResponse:
    return JsonResponse(health.healthz_body())


@api.get("/readyz", include_in_schema=False)
def readyz(request: HttpRequest) -> JsonResponse:
    status, body = health.readyz_answer()
    return JsonResponse(body, status=status)


api.add_router("/v1", accounts.router)
api.add_router("/v1", ask.router)

_ALL_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE"]

# Added last, so the built paths above are matched first.
fallback = Router()


@fallback.api_operation(_ALL_METHODS, "/v1", include_in_schema=False)
@fallback.api_operation(_ALL_METHODS, "/v1/", include_in_schema=False)
def not_implemented_root(request: HttpRequest):
    raise IfpError(501, "not_implemented", NOT_IMPLEMENTED_MESSAGE)


@fallback.api_operation(_ALL_METHODS, "/v1/{path:rest}", include_in_schema=False)
def not_implemented(request: HttpRequest, rest: str):
    raise IfpError(501, "not_implemented", NOT_IMPLEMENTED_MESSAGE)


api.add_router("", fallback)
