"""Views Django itself calls."""

from django.http import HttpRequest, JsonResponse

from core.errors import error_response


def csrf_failed(request: HttpRequest, reason: str = "") -> JsonResponse:
    """CSRF_FAILURE_VIEW: 403 csrf_failed (portal.md, 5.6). The reason is not shown or logged."""
    return error_response("csrf_failed")
