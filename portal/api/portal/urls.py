"""The paths of the portal.

/healthz, /readyz            for Docker's health check, straight to the container
/api/healthz, /api/readyz    the same two, reachable through the front door
/api/...                     the API the React pages call (portal/api.py)

Anything else answers 404 not_found with the standard error body (core/middleware.py).
"""

from django.http import HttpRequest, JsonResponse
from django.urls import path
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_safe

from core import health
from portal.api import api


@csrf_exempt
@require_safe
def healthz(request: HttpRequest) -> JsonResponse:
    return JsonResponse(health.healthz_body())


@csrf_exempt
@require_safe
def readyz(request: HttpRequest) -> JsonResponse:
    status, body = health.readyz_answer()
    return JsonResponse(body, status=status)


urlpatterns = [
    path("healthz", healthz),
    path("readyz", readyz),
    path("api/", api.urls),
]
