"""sample-system: a tiny registered system that reads through the systems door
(docs/contracts/api/sample-system.md).

Started with: python -m ifp_common.serve app.main:app

Importing this module does the start-up work: the settings and the system's own assertion key
(own/assertion.key, identity sys-sample-dashboard). Without the key it does not start, so
/healthz answers 200 only once the key pair is loaded. Then, for ever: one round (app.door),
a pause of SAMPLE_INTERVAL_SECONDS. A failed round is logged and the next one starts after the
pause; the program never stops because of a refusal.

Its own surface (section 5), on port 8000, for the health check and docker compose exec only:

    GET /healthz     200 once the key is loaded
    GET /readyz      200 {"status": "ready", "checks": {"last_round": true}} after a successful
                     round; 503 with false before the first success and after a failed round
    GET /v1/status   counts and codes only, never a fact
"""

from __future__ import annotations

import asyncio
import contextlib
import sys
import time
from dataclasses import dataclass

from fastapi import FastAPI

from ifp_common import clock
from ifp_common.app import create_app
from ifp_common.assertion import AssertionSigner
from ifp_common.logging import log_event, setup_logging

from app.config import Settings, load_settings
from app.door import Door, StepFailed


@dataclass
class Status:
    """What GET /v1/status shows: counts and codes, never a fact."""

    rounds: int = 0
    last_round_at: str | None = None
    last_round_ok: bool = False
    last_error_code: str | None = None
    facts_last_round: int = 0

    def as_dict(self) -> dict:
        return {"rounds": self.rounds, "last_round_at": self.last_round_at, "last_round_ok": self.last_round_ok,
                "last_error_code": self.last_error_code, "facts_last_round": self.facts_last_round}


async def one_round(door: Door, status: Status) -> None:
    """One round; its outcome goes into `status` and one log line sample.round."""
    started = time.monotonic()
    try:
        result = await door.round()
    except StepFailed as failed:
        status.last_round_ok, status.last_error_code, status.facts_last_round = False, failed.code, 0
        log_event("sample.round", "warning", ok=False, fact_count=0, step=failed.step, code=failed.code,
                  duration_ms=int((time.monotonic() - started) * 1000))
    except Exception as exc:  # never let the loop die
        status.last_round_ok, status.last_error_code, status.facts_last_round = False, "internal_error", 0
        log_event("sample.round", "error", ok=False, fact_count=0, code="internal_error",
                  exception=type(exc).__name__, duration_ms=int((time.monotonic() - started) * 1000))
    else:
        status.last_round_ok, status.last_error_code, status.facts_last_round = True, None, result.facts
        log_event("sample.round", ok=True, fact_count=result.facts,
                  duration_ms=int((time.monotonic() - started) * 1000))
    status.rounds += 1
    status.last_round_at = clock.ts(clock.now())


async def loop(door: Door, status: Status, interval: int, sleep=asyncio.sleep) -> None:
    while True:
        await one_round(door, status)
        await sleep(interval)


def create_sample_app(settings: Settings, door: Door, *, start_loop: bool = True) -> FastAPI:
    status = Status()

    async def last_round() -> bool:
        return status.last_round_ok

    app = create_app(settings, ready_checks={"last_round": last_round})
    app.state.status = status
    app.state.door = door

    @app.get("/v1/status")
    async def get_status() -> dict:
        return status.as_dict()

    inner = app.router.lifespan_context

    @contextlib.asynccontextmanager
    async def lifespan(application: FastAPI):
        task = asyncio.create_task(loop(door, status, settings.sample_interval_seconds)) if start_loop else None
        try:
            async with inner(application):
                yield
        finally:
            if task is not None:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    app.router.lifespan_context = lifespan
    return app


def load_signer(settings: Settings) -> AssertionSigner:
    """The system's own assertion key. Without it the program does not start (one plain line)."""
    try:
        return AssertionSigner.from_env(settings.ifp_keys_dir)
    except Exception as exc:  # KeyFileError and anything a broken key folder gives
        log_event("keys_unusable", "error", exception=type(exc).__name__)
        sys.stderr.write("sample-system cannot start: the key own/assertion.key of sys-sample-dashboard cannot be "
                         f"read in {settings.ifp_keys_dir}. The keys are made by keys-init.\n")
        sys.stderr.flush()
        raise SystemExit(1) from None


def build_app() -> FastAPI:
    settings = load_settings()
    setup_logging()
    signer = load_signer(settings)
    door = Door(door_url=settings.door_url, cell=settings.ifp_cell, client_id=settings.system_client_id,
                client_secret=settings.system_client_secret.get_secret_value(), signer=signer)
    return create_sample_app(settings, door)


app = build_app()
