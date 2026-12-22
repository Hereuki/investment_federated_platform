"""The paths of the portal.

/healthz, /readyz            for Docker's health check, straight to the container
/api/healthz, /api/readyz    the same two, reachable through the front door
/api/v1/...                  the API the React pages call (501 in the skeleton)

Anything else answers 404 not_found with the standard error body (portal/middleware.py).
"""

from django.http import HttpRequest, JsonResponse
from django.urls import path
from django.views.decorators.http import require_GET

from portal import health
from portal.api import api


@require_GET
def healthz(request: HttpRequest) -> JsonResponse:
    return JsonResponse(health.healthz_body())


@require_GET
def readyz(request: HttpRequest) -> JsonResponse:
    status, body = health.readyz_answer()
    return JsonResponse(body, status=status)


urlpatterns = [
    path("healthz", healthz),
    path("readyz", readyz),
    path("api/", api.urls),
]
