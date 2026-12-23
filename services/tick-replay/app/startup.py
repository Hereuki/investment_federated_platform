"""The application of tick-replay and its background work (docs/contracts/api/stream.md, 5)."""

from __future__ import annotations

import asyncio
import contextlib
import time

import fastapi

from ifp_common.app import create_app
from ifp_common.logging import log_event, setup_logging

from app.config import load_settings
from app.replay import FIRST_PAUSE, LONGEST_PAUSE, Replay, SinkDown
from app.source import SourceProblem, tick_messages


class StartProblem(SystemExit):
    def __init__(self, message: str):
        super().__init__(f"tick-replay cannot start: {message}")
        self.message = message


async def topic_then_replay(sink, replay: Replay, sleep=asyncio.sleep) -> None:
    """The topic first (tried again for ever: the process stays up while the broker is down),
    then the replay."""
    pause = FIRST_PAUSE
    while True:
        try:
            await sink.ensure_topic()
            break
        except SinkDown:
            log_event("tick_replay.waiting_for_broker", "warning", retry_in=pause)
            await sleep(pause)
            pause = min(pause * 2, LONGEST_PAUSE)
    await replay.run()


def create(settings, sink, replay: Replay, *, start_tasks: bool = True) -> fastapi.FastAPI:
    async def kafka_ready() -> bool:
        return bool(sink.healthy)

    app = create_app(settings, ready_checks={"kafka": kafka_ready})
    app.state.replay = replay
    inner = app.router.lifespan_context

    @contextlib.asynccontextmanager
    async def lifespan(application: fastapi.FastAPI):
        task = asyncio.create_task(topic_then_replay(sink, replay)) if start_tasks else None
        try:
            async with inner(application):
                yield
        finally:
            if task is not None:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            with contextlib.suppress(Exception):
                sink.close()

    app.router.lifespan_context = lifespan
    return app


def build_app(sink_factory=None) -> fastapi.FastAPI:
    setup_logging()
    settings = load_settings()
    start_ms = int(time.time() * 1000)
    try:
        messages = tick_messages(settings.ifp_cell, settings.ifp_region, seed=settings.seed_value, start_ms=start_ms)
    except SourceProblem as problem:
        raise StartProblem(f"{problem}. It is baked into the image.") from None
    try:
        if sink_factory is None:
            from app.kafka_out import KafkaSink  # noqa: PLC0415

            sink = KafkaSink.create(settings.kafka_bootstrap, settings.tick_topic)
        else:
            sink = sink_factory(settings)
    except Exception as exc:  # noqa: BLE001 - a wrong client setting
        log_event("kafka_producer_failed", "error", exception=type(exc).__name__)
        raise StartProblem("the Kafka producer could not be created.") from None
    log_event("tick_replay.ready", topic=settings.tick_topic, rate=settings.tick_rate_per_second,
              awkward=settings.tick_awkward, limit=settings.tick_limit, start_ms=start_ms)
    replay = Replay(sink=sink, messages=messages, rate=settings.tick_rate_per_second, awkward=settings.tick_awkward,
                    limit=settings.tick_limit)
    return create(settings, sink, replay)
