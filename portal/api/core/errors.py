"""The error shape of the portal (docs/contracts/api/portal.md, 6; README.md, 4.4).

    {"error": {"code": "<snake_case>", "message": "<plain sentence>", "audit_ref": null}}

The codes the portal makes itself, each with one fixed sentence. Every other code comes from
ask-service and is passed on unchanged, body and all.
"""

from django.http import JsonResponse

from ifp_common.errors import IfpError, error_body

MESSAGES = {
    "unauthenticated": "You are not signed in, or your session has ended. Sign in again.",
    "csrf_failed": "The request was refused: it did not come from this site's own pages.",
    "not_found": "Nothing was found at this address.",
    "method_not_allowed": "This method is not allowed on this path.",
    "payload_too_large": "The request is too large.",
    "validation_failed": "The request does not have the expected shape.",
    "internal_error": "An internal error occurred.",
    "identity_unavailable": "Sign-in cannot be reached at the moment. Try again in a moment.",
    "ask_service_unavailable": "The platform cannot be reached at the moment. Try again in a moment.",
    "portal_db_unavailable": "The portal's database cannot be reached at the moment. Try again in a moment.",
    "not_implemented": "This part of the portal is not built yet.",
}

STATUS = {
    "unauthenticated": 401,
    "csrf_failed": 403,
    "not_found": 404,
    "method_not_allowed": 405,
    "payload_too_large": 413,
    "validation_failed": 422,
    "internal_error": 500,
    "not_implemented": 501,
    "identity_unavailable": 503,
    "ask_service_unavailable": 503,
    "portal_db_unavailable": 503,
}


def portal_error(code: str, message: str | None = None) -> IfpError:
    """An IfpError with one of the portal's own codes."""
    return IfpError(STATUS[code], code, message or MESSAGES[code])


def error_response(code: str, message: str | None = None) -> JsonResponse:
    return JsonResponse(error_body(code, message or MESSAGES[code]), status=STATUS[code])


def ifp_error_response(exc: IfpError) -> JsonResponse:
    return JsonResponse(exc.body(), status=exc.status)


class Unauthenticated(IfpError):
    """401 unauthenticated; the session cookie is cleared on the way out (accounts middleware)."""

    def __init__(self):
        super().__init__(401, "unauthenticated", MESSAGES["unauthenticated"])
