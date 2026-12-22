"""Stubs for the skeleton branch.

A stub service starts, reads its settings, answers GET /healthz and GET /readyz with 200,
and answers every other path with 501 not_implemented and the standard error body.
A stub job logs one line and exits with code 0.

When a service is built for real, it stops using this module: it calls
ifp_common.app.create_app() and adds its own routes. When the last stub is gone, delete
this file.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ifp_common.logging import log_event, setup_logging
from ifp_common.settings import BaseSettings

if TYPE_CHECKING:
    import fastapi

NOT_IMPLEMENTED_MESSAGE = "This service is a skeleton stub. This path is not built yet."
NOTHING_TO_DO_MESSAGE = "skeleton: nothing to do yet"

_ALL_METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]


def create_stub_app(settings: BaseSettings, *, ready_checks: dict | None = None) -> "fastapi.FastAPI":
    """The application of a stub service. `ready_checks` are the checks of GET /readyz, as in
    ifp_common.app.create_app; a stub that has a real check to report passes it here."""
    # Imported here, so that a stub job (run_stub_job) does not load FastAPI.
    from ifp_common.app import create_app
    from ifp_common.errors import IfpError

    app = create_app(settings, ready_checks=ready_checks)
    app.state.stub = True

    @app.api_route("/{path:path}", methods=_ALL_METHODS, include_in_schema=False)
    async def not_implemented(path: str) -> None:
        raise IfpError(501, "not_implemented", NOT_IMPLEMENTED_MESSAGE)

    return app


def run_stub_job(settings: BaseSettings) -> int:
    """The whole work of a stub job: one log line. Returns the exit code 0."""
    setup_logging()
    log_event("skeleton", message=NOTHING_TO_DO_MESSAGE)
    return 0
