"""The standard error body and the exception handlers (README.md, section 4.4; tokens.md, 8.1).

Every response with a status of 400 or above has this body and nothing else:

    {"error": {"code": "<snake_case>", "message": "<plain sentence>", "audit_ref": "<id or null>"}}

A message never contains request content, a fact, an identifier of data, or a stack trace.

IfpError and error_body() need no web framework, so jobs and the Django portal can use them.
FastAPI is imported only inside the two functions that need it.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from ifp_common.logging import log_event, where

if TYPE_CHECKING:
    import fastapi
    from fastapi.responses import JSONResponse

_CODE = re.compile(r"^[a-z][a-z0-9_]*$")

VALIDATION_FAILED_MESSAGE = "The request does not have the expected shape."
INTERNAL_ERROR_MESSAGE = "An internal error occurred."
NOT_FOUND_MESSAGE = "Nothing was found at this address."
METHOD_NOT_ALLOWED_MESSAGE = "This method is not allowed on this path."
REQUEST_REFUSED_MESSAGE = "The request was refused."


class IfpError(Exception):
    """A refusal: an HTTP status, a stable code, one plain sentence, and an audit reference."""

    def __init__(self, status: int, code: str, message: str, audit_ref: str | None = None):
        if not isinstance(status, int) or not 400 <= status <= 599:
            raise ValueError("an IfpError needs an HTTP status between 400 and 599")
        if not _CODE.fullmatch(code):
            raise ValueError("an error code is snake_case")
        super().__init__(f"{status} {code}")
        self.status = status
        self.code = code
        self.message = message
        self.audit_ref = audit_ref

    def body(self) -> dict:
        return error_body(self.code, self.message, self.audit_ref)


def error_body(code: str, message: str, audit_ref: str | None = None) -> dict:
    """The standard error body as a dict."""
    return {"error": {"code": code, "message": message, "audit_ref": audit_ref}}


def body_for_status(status: int) -> dict:
    """The standard error body for a failure that has only an HTTP status (an unknown path,
    a wrong method, a framework's own error page)."""
    if status == 404:
        return error_body("not_found", NOT_FOUND_MESSAGE)
    if status == 405:
        return error_body("method_not_allowed", METHOD_NOT_ALLOWED_MESSAGE)
    if status == 422:
        return error_body("validation_failed", VALIDATION_FAILED_MESSAGE)
    if status >= 500:
        return error_body("internal_error", INTERNAL_ERROR_MESSAGE)
    return error_body("request_refused", REQUEST_REFUSED_MESSAGE)


def error_response(status: int, code: str, message: str, audit_ref: str | None = None) -> "JSONResponse":
    """The standard error body as a FastAPI response."""
    from fastapi.responses import JSONResponse

    return JSONResponse(status_code=status, content=error_body(code, message, audit_ref))


def install_error_handlers(app: "fastapi.FastAPI") -> None:
    """IfpError -> its status and body; validation errors -> 422 validation_failed;
    an unknown path -> 404 not_found; a wrong method -> 405 method_not_allowed;
    anything else -> 500 internal_error. Never puts request content in the message.
    """
    import fastapi
    from fastapi.exceptions import RequestValidationError
    from fastapi.responses import JSONResponse
    from starlette.exceptions import HTTPException as StarletteHTTPException

    async def _ifp_error(request: fastapi.Request, exc: IfpError) -> JSONResponse:
        # exc.body(): a subclass may add error.detail (plan_invalid's reason, branch 56b)
        return JSONResponse(status_code=exc.status, content=exc.body())

    async def _validation(request: fastapi.Request, exc: RequestValidationError) -> JSONResponse:
        return error_response(422, "validation_failed", VALIDATION_FAILED_MESSAGE)

    async def _http(request: fastapi.Request, exc: StarletteHTTPException) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=body_for_status(exc.status_code))

    async def _anything_else(request: fastapi.Request, exc: Exception) -> JSONResponse:
        log_event("internal_error", "error", exception=type(exc).__name__, at=where(exc))
        return error_response(500, "internal_error", INTERNAL_ERROR_MESSAGE)

    app.add_exception_handler(IfpError, _ifp_error)
    app.add_exception_handler(RequestValidationError, _validation)
    app.add_exception_handler(StarletteHTTPException, _http)
    app.add_exception_handler(Exception, _anything_else)
