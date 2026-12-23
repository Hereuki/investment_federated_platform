"""The start-up work of tick-ingest and its application (docs/contracts/api/stream.md, 6.5).

Anything that goes wrong before the server listens stops the process with one plain sentence
and no stack trace (exit code 1); Docker starts it again (restart: unless-stopped). A password
or a key is never part of a message.
"""

from __future__ import annotations

import asyncio
import contextlib

import fastapi

from ifp_common import keys
from ifp_common.app import create_app
from ifp_common.errors import IfpError
from ifp_common.logging import log_event, setup_logging

from app import generated as generated_module
from app.calls import Audit, Catalog
from app.config import load_settings
from app.stores import LiveStore, RecordStore, StoreDown, live_owner_step
from app.stream import Stream

RELEASE_FIRST_PAUSE, RELEASE_LONGEST_PAUSE = 1.0, 30.0


class StartProblem(SystemExit):
    """tick-ingest cannot start. Python prints the message on stderr and exits with code 1."""

    def __init__(self, message: str):
        super().__init__(f"tick-ingest cannot start: {message}")
        self.message = message


def prepare(settings, *, folder: str = generated_module.GENERATED_DIR,
            lib: str = generated_module.DATA_PRODUCTS_LIB, migrations: str = "/app/migrations",
            source_factory=None, record=None, live=None, owner_step=live_owner_step) -> Stream:
    """Steps of 6.5 before /healthz: keys, generated files, live-db migrations, ctl.wall, the
    consumer. Returns the stream, not started."""
    try:
        keys.own_private_key("assertion", settings.ifp_keys_dir)
    except Exception as exc:  # KeyFileError and anything a broken key folder gives
        log_event("keys_unusable", "error", exception=type(exc).__name__)
        detail = str(exc) if isinstance(exc, keys.KeyFileError) else "the key folder cannot be read."
        raise StartProblem(f"{detail} The keys are made by keys-init and mounted at {settings.ifp_keys_dir}.") from None
    try:
        files = generated_module.load(folder, cell=settings.ifp_cell, lib=lib)
    except generated_module.GeneratedProblem as problem:
        log_event("generated_files_unusable", "error")
        raise StartProblem(f"{problem}. The generated files are baked into the image.") from None
    try:
        applied = owner_step(host=settings.live_db_host, port=settings.live_db_port, dbname=settings.live_db_name,
                             password=settings.ifp_pw_live_owner.get_secret_value(), walls=files.walls,
                             region=settings.ifp_region, folder=migrations)
    except Exception as exc:  # MigrationError, a live-db of another region, a refused sign-in
        log_event("live_db_migrations_failed", "error", exception=type(exc).__name__)
        raise StartProblem(f"the live database could not be prepared: {exc}") from None
    log_event("live_db_migrations", applied=applied)
    record = record or RecordStore(host=settings.record_db_host, port=settings.record_db_port,
                                   dbname=settings.record_db_name,
                                   password=settings.ifp_pw_tick_writer.get_secret_value())
    live = live or LiveStore(host=settings.live_db_host, port=settings.live_db_port, dbname=settings.live_db_name,
                             password=settings.ifp_pw_live_writer.get_secret_value())
    try:
        walls = record.walls()
    except StoreDown as exc:
        raise StartProblem(f"ctl.wall cannot be read in the record database ({exc}).") from None
    if not walls:
        raise StartProblem("ctl.wall is empty: ingest-batch has not registered the walls of this cell yet.")
    try:
        if source_factory is None:
            from app.kafka_io import KafkaSource  # noqa: PLC0415

            source = KafkaSource.create(settings.kafka_bootstrap, settings.tick_group_id, settings.tick_topic)
        else:
            source = source_factory()
    except Exception as exc:  # noqa: BLE001 - a wrong client setting
        log_event("kafka_consumer_failed", "error", exception=type(exc).__name__)
        raise StartProblem("the Kafka consumer could not be created.") from None
    return Stream(settings=settings, generated=files, source=source, record=record, live=live,
                  audit=Audit(settings.audit_url), catalog=Catalog(settings.catalog_url), walls=walls)


async def record_release_then_stream(stream: Stream, sleep=asyncio.sleep) -> None:
    """release.loaded at every start (tried again, 1 s doubling to 30 s), then the stream."""
    pause = RELEASE_FIRST_PAUSE
    while True:
        try:
            ref = await stream.audit.release_loaded(stream.generated.release)
            log_event("release_recorded", audit_ref=ref, release=stream.generated.release["release"])
            break
        except IfpError:
            stream.health.audit = False
            log_event("release_not_recorded", "warning", retry_in=pause)
        await sleep(pause)
        pause = min(pause * 2, RELEASE_LONGEST_PAUSE)
    stream.health.audit = True
    await stream.run_forever()


def create(settings, stream: Stream, *, start_tasks: bool = True) -> fastapi.FastAPI:
    """The application: health paths only; the stream runs as a task of the lifespan."""

    async def kafka_ready() -> bool:
        return stream.health.kafka or bool(await asyncio.to_thread(stream.source.ping))

    async def record_ready() -> bool:
        return stream.health.record_db and bool(await asyncio.to_thread(stream.record.ping))

    async def live_ready() -> bool:
        return stream.health.live_db and bool(await asyncio.to_thread(stream.live.ping))

    async def audit_ready() -> bool:
        return stream.health.audit

    app = create_app(settings, ready_checks={"kafka": kafka_ready, "record_db": record_ready,
                                             "live_db": live_ready, "audit": audit_ready})
    app.state.stream = stream
    inner = app.router.lifespan_context

    @contextlib.asynccontextmanager
    async def lifespan(application: fastapi.FastAPI):
        task = asyncio.create_task(record_release_then_stream(stream)) if start_tasks else None
        try:
            async with inner(application):
                yield
        finally:
            if task is not None:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            for closer in (stream.audit.aclose, stream.catalog.aclose):
                with contextlib.suppress(Exception):
                    await closer()
            for closer in (stream.source.close, stream.record.close, stream.live.close):
                with contextlib.suppress(Exception):
                    closer()

    app.router.lifespan_context = lifespan
    return app


def build_app() -> fastapi.FastAPI:
    setup_logging()
    settings = load_settings()
    return create(settings, prepare(settings))
