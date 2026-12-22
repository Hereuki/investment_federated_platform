"""projection-builder (EP2): a queue worker with the two health paths only.

Start-up: read the generated files (a plan that does not parse stops the process), then the
worker loop starts in the background (projection-builder.md, 13).
"""

import asyncio
import contextlib

import httpx
import psycopg

from ifp_common.app import create_app
from ifp_common.logging import log_event, where

from app import generated
from app.build import serving_conninfo
from app.config import load_settings
from app.worker import Worker

settings = load_settings()
GENERATED = generated.load(settings.builder_generated_dir, settings.builder_agents_dir)
worker = Worker(settings, GENERATED)


def _serving_ok() -> bool:
    try:
        with psycopg.connect(**serving_conninfo(settings, "build_verifier")) as conn:
            conn.execute("SELECT 1")
        return True
    except psycopg.Error:
        return False


async def _serving_db() -> bool:
    return await asyncio.to_thread(_serving_ok)


async def _embedding() -> bool:
    try:
        async with httpx.AsyncClient(base_url=settings.embedding_url, timeout=3.0, trust_env=False) as client:
            return (await client.get("/health")).status_code == 200
    except httpx.HTTPError:
        return False


# Readiness is informational: nothing calls this service, and a dependency that is down only
# delays a build (projection-builder.md, 13).
app = create_app(settings, ready_checks={"serving_db": _serving_db, "embedding": _embedding},
                 informational=frozenset({"serving_db", "embedding"}))
_inner_lifespan = app.router.lifespan_context


async def _run_worker() -> None:
    try:
        await worker.run()
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        log_event("worker_stopped", "error", exception=type(exc).__name__, at=where(exc))


@contextlib.asynccontextmanager
async def _lifespan(application):
    log_event("generated_loaded", plans=sorted(GENERATED.plans), questions=sum(len(v) for v in GENERATED.questions.values()))
    async with _inner_lifespan(application):
        task = asyncio.get_running_loop().create_task(_run_worker())
        yield
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task


app.router.lifespan_context = _lifespan
