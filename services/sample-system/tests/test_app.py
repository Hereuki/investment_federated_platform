"""The sample system's own surface and its loop (api/sample-system.md, sections 4 to 6; S6)."""

from __future__ import annotations

import asyncio
import json

import pytest


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def sample(env, system):
    """The application with the fake door and no loop: rounds are run by the test."""
    from fastapi.testclient import TestClient

    from app.config import load_settings
    from app.main import create_sample_app

    app = create_sample_app(load_settings(), system, start_loop=False)
    with TestClient(app) as client:
        client.app_status = app.state.status
        yield client


def test_healthz_once_the_key_is_loaded(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "sys-sample-dashboard", "cell": "eu"}


def test_readyz_is_not_ready_before_the_first_successful_round(sample):
    response = sample.get("/readyz")
    assert response.status_code == 503
    assert response.json()["checks"] == {"last_round": False}
    assert sample.get("/healthz").status_code == 200


def test_a_successful_round_then_a_failed_one_then_a_successful_one(sample, system, door):
    from app.main import one_round

    status = sample.app_status
    run(one_round(system, status))
    assert sample.get("/readyz").status_code == 200
    assert sample.get("/readyz").json() == {"status": "ready", "checks": {"last_round": True}}
    body = sample.get("/v1/status").json()
    assert set(body) == {"rounds", "last_round_at", "last_round_ok", "last_error_code", "facts_last_round"}
    assert (body["rounds"], body["last_round_ok"], body["last_error_code"], body["facts_last_round"]) == \
        (1, True, None, 3)

    # S6: the door is stopped for one round.
    door.down = True
    run(one_round(system, status))
    body = sample.get("/v1/status").json()
    assert (body["rounds"], body["last_round_ok"], body["last_error_code"], body["facts_last_round"]) == \
        (2, False, "door_unreachable", 0)
    assert sample.get("/readyz").status_code == 503
    assert sample.get("/healthz").status_code == 200

    door.down = False
    run(one_round(system, status))
    assert sample.get("/v1/status").json()["last_round_ok"] is True


def test_the_status_and_the_log_hold_no_fact(sample, system, door, capsys):
    from app.main import one_round

    capsys.readouterr()
    run(one_round(system, sample.app_status))
    out = capsys.readouterr()
    text = out.out + out.err + json.dumps(sample.get("/v1/status").json())
    for value in ("Atlas", "Borealis", "FND-EU-0001", "JUR-LU", door.session_token, door.KEYCLOAK_TOKEN,
                  "demo-sample-dashboard-secret"):
        assert value not in text, value
    lines = [json.loads(line) for line in out.out.splitlines() if line.startswith("{")]
    rounds = [line["detail"] for line in lines if line.get("event") == "sample.round"]
    assert rounds and rounds[-1]["ok"] is True and rounds[-1]["fact_count"] == 3 and "duration_ms" in rounds[-1]


def test_a_failed_round_logs_the_step_and_the_code(sample, system, door, capsys):
    from conftest import error

    from app.main import one_round

    door.answer["/session/v1/system-sessions"] = error(403, "system_key_mismatch")
    capsys.readouterr()
    run(one_round(system, sample.app_status))
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    [line] = [line["detail"] for line in lines if line.get("event") == "sample.round"]
    assert (line["ok"], line["step"], line["code"]) == (False, 2, "system_key_mismatch")


def test_an_unexpected_error_does_not_stop_the_loop(sample, system, monkeypatch):
    from app.main import loop

    calls = []

    async def broken():
        calls.append(1)
        raise RuntimeError("boom")

    async def sleep(seconds):
        assert seconds == 60
        if len(calls) >= 3:
            raise asyncio.CancelledError

    monkeypatch.setattr(system, "round", broken)
    with pytest.raises(asyncio.CancelledError):
        run(loop(system, sample.app_status, 60, sleep=sleep))
    assert len(calls) == 3 and sample.app_status.rounds == 3
    assert sample.app_status.last_error_code == "internal_error"


def test_other_paths(sample):
    assert sample.get("/v1/anything").status_code == 404
    assert sample.post("/v1/status").status_code == 405
