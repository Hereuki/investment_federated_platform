"""The two health paths every in-house HTTP service has (README.md, section 4.3).

GET /healthz  200 {"status": "ok", "service": "<IFP_SERVICE>", "cell": "<IFP_CELL>"}
              The process is up and its own start-up work is done. Docker's health check.
GET /readyz   200 {"status": "ready", "checks": {"<name>": true}}
              503 {"status": "not_ready", "checks": {"<name>": false}}
              What the service needs is reachable. For callers and for the welcome job.

A check named as informational is reported in "checks" like the others, but it never
changes "status" or the status code.

Neither path needs a credential and neither reveals anything but these fields.
Both also answer HEAD, with the status of GET and no body.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Awaitable, Callable

import fastapi
from fastapi.responses import JSONResponse

from ifp_common.logging import log_event

CHECK_TIMEOUT_SECONDS = 3.0

ReadyCheck = Callable[[], Awaitable[bool]]


async def _run_check(name: str, check: ReadyCheck) -> bool:
    try:
        return bool(await asyncio.wait_for(check(), timeout=CHECK_TIMEOUT_SECONDS))
    except Exception as exc:  # a check that fails or hangs counts as "not ready"
        log_event("ready_check_failed", "warning", check=name, exception=type(exc).__name__)
        return False


def health_router(
    ready_checks: dict[str, ReadyCheck] | None = None,
    informational: frozenset[str] = frozenset(),
) -> fastapi.APIRouter:
    """A router with GET (and HEAD) /healthz and /readyz. Each ready check is an async callable
    that returns True or False. A check that raises, or takes more than 3 seconds, is False.
    A check named in `informational` is reported in "checks" but never changes the status.
    """
    checks = dict(ready_checks or {})
    for_information = frozenset(informational)
    unknown = for_information - set(checks)
    if unknown:
        raise ValueError("informational names a check that is not in ready_checks: " + ", ".join(sorted(unknown)))
    router = fastapi.APIRouter()

    @router.api_route("/healthz", methods=["GET", "HEAD"], include_in_schema=False)
    async def healthz() -> dict:
        return {
            "status": "ok",
            "service": os.environ.get("IFP_SERVICE", ""),
            "cell": os.environ.get("IFP_CELL", ""),
        }

    @router.api_route("/readyz", methods=["GET", "HEAD"], include_in_schema=False)
    async def readyz() -> JSONResponse:
        names = list(checks)
        results = await asyncio.gather(*(_run_check(name, checks[name]) for name in names))
        outcome = dict(zip(names, results))
        ready = all(result for name, result in outcome.items() if name not in for_information)
        return JSONResponse(
            status_code=200 if ready else 503,
            content={"status": "ready" if ready else "not_ready", "checks": outcome},
        )

    return router
