"""What tick-ingest tells audit-service and catalog-api (docs/contracts/api/stream.md, 6.2 and 6.5;
api/audit-service.md 5.1 and 6; api/catalog-api.md 5.5).

- release.loaded at every start; one tick.window per non-empty window, written before the
  window's rows are committed. The idempotency key of tick.window is the 32 hex of the window id,
  so a window written again (after a rollback or a crash) is one event in the trail.
  A write either returns the event id or raises IfpError(503, "audit_unavailable"); the stream
  loop then rolls back, reads nothing new and tries the same window again.
- PUT /v1/products/market.ticks/freshness every TICK_FRESHNESS_SECONDS when ticks were stored.
  A failure is logged and does not stop the stream.

Every call carries the assertion of tick-ingest and nothing else; audit fields hold counts,
offsets and times only, never a tick value (ifp_common.audit.build_event refuses free text).
"""

from __future__ import annotations

from ifp_common.audit import AUDIENCE, EVENTS_PATH, UNAVAILABLE_MESSAGE, build_event
from ifp_common.errors import IfpError
from ifp_common.http import ServiceClient
from ifp_common.logging import log_event

PRODUCT = "market.ticks"
WINDOW_FIELDS = ("window_id", "topic", "partition", "first_offset", "last_offset", "ticks_read", "ticks_stored",
                 "ticks_duplicate", "ticks_rejected", "window_start", "window_end")


class Audit:
    def __init__(self, base_url: str, *, client: ServiceClient | None = None, timeout: float = 5.0):
        self._client = client or ServiceClient(AUDIENCE, base_url, timeout=timeout)

    async def _post(self, body: dict) -> str:
        try:
            response = await self._client.request("POST", EVENTS_PATH, json=body)
        except IfpError:
            log_event("audit_write_failed", "warning", event_type=body["event_type"], why="unreachable")
            raise IfpError(503, "audit_unavailable", UNAVAILABLE_MESSAGE) from None
        if response.status_code in (200, 201):
            try:
                event_id = response.json()["event_id"]
                if isinstance(event_id, str) and event_id.startswith("evt_"):
                    return event_id
            except Exception:  # noqa: BLE001
                pass
        log_event("audit_write_failed", "warning", event_type=body["event_type"], status=response.status_code)
        raise IfpError(503, "audit_unavailable", UNAVAILABLE_MESSAGE)

    async def release_loaded(self, release: dict) -> str:
        fields = {key: release[key] for key in ("release", "ontology_version", "compiler_version", "parts",
                                                "contract_versions")}
        return await self._post(build_event("release.loaded", fields=fields))

    async def tick_window(self, fields: dict) -> str:
        if set(fields) != set(WINDOW_FIELDS):
            raise ValueError("tick.window has exactly the fields of api/audit-service.md, section 6")
        key = fields["window_id"].split("_", 1)[1]
        return await self._post(build_event("tick.window", fields=fields, idempotency_key=key))

    async def aclose(self) -> None:
        await self._client.aclose()


class Catalog:
    def __init__(self, base_url: str, *, client: ServiceClient | None = None, timeout: float = 5.0):
        self._client = client or ServiceClient("catalog-api", base_url, timeout=timeout)

    async def freshness(self, last_loaded_at: str, last_known_at: str) -> bool:
        """Step 8. True when catalog-api took it; a failure is logged only."""
        try:
            response = await self._client.request("PUT", f"/v1/products/{PRODUCT}/freshness",
                                                  json={"last_loaded_at": last_loaded_at,
                                                        "last_known_at": last_known_at})
        except IfpError:
            log_event("freshness_not_recorded", "warning", why="unreachable")
            return False
        if response.status_code != 200:
            log_event("freshness_not_recorded", "warning", status=response.status_code)
            return False
        return True

    async def aclose(self) -> None:
        await self._client.aclose()
