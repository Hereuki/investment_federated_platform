"""projection-builder: the second enforcement point (EP2). api/projection-builder.md.

It serves GET /healthz and GET /readyz only; nobody calls it. Its work is the queue worker
(app/worker.py), started with the application and stopped with it.

Start-up, before /healthz answers 200: settings, keys, the generated files (a plan that does not
parse, or that breaks the plan rules, stops the process). Then the worker starts: release.loaded,
the reconciliation, then the loop.
"""

from __future__ import annotations

import asyncio
import contextlib

import httpx

from ifp_common.app import create_app
from ifp_common.keys import load_private_key
from ifp_common.logging import log_event

from app import generated, store
from app.config import load_settings
from app.worker import Worker

settings = load_settings()
try:
    GENERATED = generated.load()
except (generated.PlanError, ValueError, OSError) as exc:
    code = getattr(exc, "code", type(exc).__name__)
    log_event("generated_files_refused", "error", code=code)
    raise SystemExit(f"projection-builder cannot start: the generated files are not usable ({code}).") from None
load_private_key("assertion", settings.ifp_keys_dir)  # signs every call it makes


async def _http_ok(url: str) -> bool:
    async with httpx.AsyncClient(timeout=2.5, trust_env=False) as client:
        return (await client.get(url)).status_code == 200


def _db_ok(database: str) -> bool:
    connect = store.connect_record if database == "record" else (lambda s: store.connect_serving(s, "builder"))
    try:
        conn = connect(settings)
    except store.DatabaseDown:
        return False
    try:
        conn.execute("SELECT 1")
        return True
    finally:
        conn.close()


async def _record_db() -> bool:
    return await asyncio.to_thread(_db_ok, "record")


async def _serving_db() -> bool:
    return await asyncio.to_thread(_db_ok, "serving")


READY_CHECKS = {
    "record_db": _record_db,
    "serving_db": _serving_db,
    "registry": lambda: _http_ok(settings.registry_url.rstrip("/") + "/healthz"),
    "audit": lambda: _http_ok(settings.audit_url.rstrip("/") + "/healthz"),
    "catalog": lambda: _http_ok(settings.catalog_url.rstrip("/") + "/healthz"),
    "embedding": lambda: _http_ok(settings.embedding_url.rstrip("/") + "/health"),
    "opa": lambda: _http_ok(settings.opa_url.rstrip("/") + "/health"),
}

app = create_app(settings, ready_checks=READY_CHECKS)
worker = Worker(settings, GENERATED)
app.state.worker = worker
_base_lifespan = app.router.lifespan_context


@contextlib.asynccontextmanager
async def _lifespan(application):
    async with _base_lifespan(application):
        task = asyncio.create_task(worker.run(), name="projection-builder-worker")

        def _ended(done: asyncio.Task) -> None:
            if not done.cancelled() and done.exception() is not None:
                log_event("worker_ended", "error", exception=type(done.exception()).__name__)

        task.add_done_callback(_ended)
        application.state.worker_task = task
        try:
            yield
        finally:
            worker.stopping = True
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
            await worker.aclose()


app.router.lifespan_context = _lifespan
