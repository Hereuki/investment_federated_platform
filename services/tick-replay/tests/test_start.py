"""Settings, health and the topic: TRP-06 of docs/test-plans/tick-replay.md and cases 5 and 6 of
docs/contracts/api/stream.md, section 8."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys

import pytest

from conftest import Clock, FakeSink, fresh_app_modules

REQUIRED = ['IFP_CELL', 'IFP_REGION', 'IFP_SERVICE', 'KAFKA_BOOTSTRAP', 'TICK_TOPIC', 'TICK_RATE_PER_SECOND', 'SEED_VALUE']


@pytest.mark.parametrize("name", REQUIRED)
def test_a_missing_setting_is_named(env, monkeypatch, name):
    fresh_app_modules()
    from app.config import load_settings

    monkeypatch.delenv(name)
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert name in str(stopped.value)


def test_a_missing_setting_stops_the_start_with_a_clear_message(env):
    broken = dict(os.environ)
    del broken[REQUIRED[-1]]
    result = subprocess.run([sys.executable, "-c", "import app.main"], cwd="/app", env=broken, capture_output=True,
                            text=True)
    assert result.returncode != 0
    assert "cannot start: missing required setting " + REQUIRED[-1] in result.stderr
    assert "Traceback" not in result.stderr


def test_the_image_refuses_another_service_name(env, monkeypatch):
    fresh_app_modules()
    from app.config import load_settings

    monkeypatch.setenv("IFP_SERVICE", "some-other-service")
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert "IFP_SERVICE" in str(stopped.value)


def test_a_negative_rate_is_refused(env, monkeypatch):
    fresh_app_modules()
    from app.config import load_settings

    monkeypatch.setenv("TICK_RATE_PER_SECOND", "-1")
    with pytest.raises(SystemExit):
        load_settings()


def test_the_defaults_are_off(env):
    fresh_app_modules()
    from app.config import load_settings

    settings = load_settings()
    assert settings.tick_awkward is False and settings.tick_limit == 0 and settings.tick_rate_per_second == 5


# ------------------------------------------------------------------ health (TRP-06)


@pytest.fixture
def app_client(env):
    from fastapi.testclient import TestClient

    fresh_app_modules()
    from app.startup import build_app

    sinks = []

    def factory(settings):
        sink = FakeSink(Clock())
        sinks.append(sink)
        return sink

    app = build_app(sink_factory=factory)
    # The background replay is not started here: the lifespan task is replaced by nothing.
    app.router.lifespan_context = _no_tasks(app.router.lifespan_context)
    with TestClient(app) as client:
        yield client, sinks[0]


def _no_tasks(inner):
    import contextlib

    @contextlib.asynccontextmanager
    async def lifespan(application):
        yield

    return lifespan


def test_trp06_healthz_answers_200_before_the_broker_answers(app_client):
    client, sink = app_client
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "tick-replay", "cell": "eu"}


def test_trp06_readyz_follows_the_last_send(app_client):
    client, sink = app_client
    sink.healthy = False
    assert client.get("/readyz").status_code == 503
    sink.healthy = True
    response = client.get("/readyz")
    assert response.status_code == 200 and response.json() == {"status": "ready", "checks": {"kafka": True}}


@pytest.mark.parametrize("method,path", [("GET", "/"), ("GET", "/v1/ticks"), ("POST", "/v1/anything")])
def test_trp06_every_other_path_is_404(app_client, method, path):
    client, _ = app_client
    response = client.request(method, path)
    assert response.status_code in (404, 405)
    assert response.json()["error"]["code"] in ("not_found", "method_not_allowed")


# ------------------------------------------------------------------ broker down at start (case 6)


def test_case_6_broker_down_at_start_stays_up_and_publishes_once_it_answers(env):
    fresh_app_modules()
    from app.replay import Replay
    from app.startup import topic_then_replay
    from app.source import tick_messages

    clock = Clock()
    sink = FakeSink(clock)
    sink.topic_down = 4
    replay = Replay(sink=sink, messages=tick_messages("eu", "EU", seed=20261221, start_ms=1, clock=clock.ts), rate=5,
                    limit=6, sleep=clock.sleep, monotonic=clock)
    pauses = []

    async def sleep(seconds):
        pauses.append(seconds)
        await clock.sleep(seconds)

    asyncio.run(topic_then_replay(sink, replay, sleep=sleep))
    assert sink.topic_tries == 5 and pauses == [1.0, 2.0, 4.0, 8.0]
    assert len(sink.sent) == 6
