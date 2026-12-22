"""The application factory of the in-house HTTP services.

create_app() gives a FastAPI application that already has what every service shares:
- JSON logs (ifp_common.logging),
- the request id header (ifp_common.request_id),
- the standard error body for every failure (ifp_common.errors),
- GET /healthz and GET /readyz (ifp_common.health).

A service adds its own routes to the application it gets back, and protects them with the
dependencies require_caller() and require_session() (ifp_common.assertion, ifp_common.session).
The automatic documentation pages of FastAPI are switched off: a service publishes only the
paths its contract names.
"""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator

import fastapi

from ifp_common.errors import install_error_handlers
from ifp_common.health import ReadyCheck, health_router
from ifp_common.logging import log_event, setup_logging
from ifp_common.request_id import RequestIdMiddleware
from ifp_common.settings import BaseSettings


def create_app(
    settings: BaseSettings,
    *,
    ready_checks: dict[str, ReadyCheck] | None = None,
    informational: frozenset[str] = frozenset(),
) -> fastapi.FastAPI:
    """A FastAPI application with logging, request ids, error handling and the health paths.

    `ready_checks` are the checks of GET /readyz: name -> async callable returning True/False.
    `informational` names the checks that are reported but never change the status.
    The settings are kept at app.state.settings.
    """
    setup_logging()

    @contextlib.asynccontextmanager
    async def lifespan(app: fastapi.FastAPI) -> AsyncIterator[None]:
        log_event("service.started", stub=bool(getattr(app.state, "stub", False)))
        yield
        log_event("service.stopped")

    app = fastapi.FastAPI(
        title=settings.ifp_service,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.stub = False
    install_error_handlers(app)
    app.add_middleware(RequestIdMiddleware)
    app.include_router(health_router(ready_checks, informational))
    return app
