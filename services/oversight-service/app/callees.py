"""The services oversight-service calls (api/oversight-service.md, section 7), one client each.

Every call carries a fresh service assertion (ifp_common.http.ServiceClient). Services start in
any order: a callee that cannot be reached, or answers 503, is asked again for a short while
(REQUEST_WAIT_SECONDS) before the request is refused. An answer of 4xx is final.

Nothing here decides anything about access.
"""

from __future__ import annotations

import asyncio
import time

import httpx

from ifp_common.errors import IfpError
from ifp_common.http import ServiceClient

REQUEST_WAIT_SECONDS = 5.0
FIRST_PAUSE_SECONDS = 0.25
MAX_PAUSE_SECONDS = 1.0

TIMEOUTS = {"session-service": 15.0, "registry-api": 30.0, "catalog-api": 15.0, "audit-service": 30.0,
            "steward-query": 35.0}


class Callee(ServiceClient):
    """A ServiceClient that asks again while the callee is starting."""

    wait = REQUEST_WAIT_SECONDS

    async def call(self, method: str, path: str, *, wait: float | None = None, **kw) -> httpx.Response:
        deadline = time.monotonic() + (self.wait if wait is None else wait)
        pause = FIRST_PAUSE_SECONDS
        while True:
            try:
                response = await self.request(method, path, **kw)
            except IfpError:
                if time.monotonic() + pause >= deadline:
                    raise
            else:
                if response.status_code != 503 or time.monotonic() + pause >= deadline:
                    return response
            await asyncio.sleep(pause)
            pause = min(pause * 2, MAX_PAUSE_SECONDS)


class Callees:
    """Every callee of one cell. Made once at start and kept."""

    def __init__(self, settings, *, transport: httpx.AsyncBaseTransport | None = None):
        def make(audience: str, url: str) -> Callee:
            return Callee(audience, url, timeout=TIMEOUTS[audience], transport=transport)

        self.session = make("session-service", settings.session_url)
        self.registry = make("registry-api", settings.registry_url)
        self.catalog = make("catalog-api", settings.catalog_url)
        self.audit = make("audit-service", settings.audit_url)
        self.steward_query = make("steward-query", settings.steward_query_url)
        self._plain = httpx.AsyncClient(timeout=2.5, follow_redirects=False, trust_env=False, transport=transport)
        self.urls = {"session-service": settings.session_url, "registry-api": settings.registry_url,
                     "audit-service": settings.audit_url}

    def all(self) -> tuple[Callee, ...]:
        return (self.session, self.registry, self.catalog, self.audit, self.steward_query)

    def set_wait(self, seconds: float) -> None:
        """How long a starting callee is waited for (the tests make this short)."""
        for client in self.all():
            client.wait = seconds

    async def healthz(self, name: str) -> bool:
        try:
            return (await self._plain.get(self.urls[name] + "/healthz")).status_code == 200
        except httpx.HTTPError:
            return False

    async def aclose(self) -> None:
        for client in self.all():
            try:
                await client.aclose()
            except Exception:  # noqa: BLE001 - closing at shutdown
                pass
        await self._plain.aclose()
