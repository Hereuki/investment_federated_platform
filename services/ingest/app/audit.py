"""The audit events of ingest-batch (api/audit-service.md 5.1 and 6; api/ingest.md A10, A12, A13).

The events are built and checked by ifp_common.audit.build_event (content-free fields, known
ids). A write that cannot be made now is tried again, with a short growing pause, until
INGEST_WAIT_SECONDS have passed since the write began; the same body (the same idempotency key)
is sent each time, so a repeat never stores the event twice:

- audit-service cannot be reached, does not answer in time, or answers 5xx: tried again;
- it answers 4xx: final.

What cannot be written raises IfpError(503, "audit_unavailable"); the run then stops with exit
code 3 ("write or refuse").
"""

from __future__ import annotations

import asyncio
import time

from ifp_common.audit import AUDIENCE, EVENTS_PATH, UNAVAILABLE_MESSAGE, build_event
from ifp_common.errors import IfpError
from ifp_common.http import ServiceClient
from ifp_common.logging import log_event

FIRST_PAUSE = 0.5
LONGEST_PAUSE = 5.0


async def retrying(call, *, what: str, wait_seconds: float, retry, sleep=asyncio.sleep, monotonic=time.monotonic):
    """call() until retry(outcome) is false or `wait_seconds` have passed; returns the last
    outcome. An outcome is an answer or the exception call() raised."""
    deadline = monotonic() + wait_seconds
    pause = FIRST_PAUSE
    tries = 0
    while True:
        tries += 1
        try:
            outcome = await call()
        except Exception as exc:  # noqa: BLE001 - the caller's retry() decides
            outcome = exc
        if not retry(outcome) or monotonic() + pause > deadline:
            if tries > 1:
                log_event("ingest.retried", "info" if not retry(outcome) else "error", what=what, tries=tries)
            return outcome
        if tries == 1:
            log_event("ingest.retrying", "warning", what=what,
                      status=getattr(outcome, "status_code", None), error=type(outcome).__name__)
        await sleep(pause)
        pause = min(pause * 2, LONGEST_PAUSE)


class Audit:
    def __init__(self, base_url: str, *, wait_seconds: float, client: ServiceClient | None = None,
                 timeout: float = 10.0):
        self._client = client or ServiceClient(AUDIENCE, base_url, timeout=timeout)
        self._wait = wait_seconds

    async def write(self, event_type: str, **kw) -> str:
        body = build_event(event_type, **kw)

        async def post():
            return await self._client.request("POST", EVENTS_PATH, json=body)

        def again(outcome) -> bool:
            return isinstance(outcome, IfpError) or (not isinstance(outcome, Exception) and outcome.status_code >= 500)

        outcome = await retrying(post, what=event_type, wait_seconds=self._wait, retry=again)
        if not isinstance(outcome, Exception) and outcome.status_code in (200, 201):
            try:
                return outcome.json()["event_id"]
            except Exception:
                pass
        log_event("audit_write_failed", "error", event_type=event_type,
                  status=getattr(outcome, "status_code", None), error=type(outcome).__name__)
        raise IfpError(503, "audit_unavailable", UNAVAILABLE_MESSAGE)

    async def release_loaded(self, release: dict) -> str:
        fields = {key: release[key] for key in ("release", "ontology_version", "compiler_version", "parts",
                                                "contract_versions")}
        return await self.write("release.loaded", fields=fields)

    async def opened(self, event_type: str, **kw) -> str:
        return await self.write(event_type, **kw)

    async def closed(self, opened_ref: str, event_type: str, **kw) -> str:
        return await self.write(event_type, pair_of=opened_ref, **kw)

    async def aclose(self) -> None:
        await self._client.aclose()
