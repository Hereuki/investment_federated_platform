"""Settings, start and the request id of sample-system (see TESTPLAN.md)."""

import os
import re
import subprocess
import sys

import pytest

REQUIRED = ['IFP_CELL', 'IFP_REGION', 'IFP_SERVICE', 'DOOR_URL', 'SYSTEM_CLIENT_SECRET']


def test_the_request_id_is_returned(client):
    made = client.get("/healthz").headers["X-IFP-Request-Id"]
    assert re.fullmatch(r"[0-9a-f]{32}", made)
    given = "0f3b6c1d2e4a49b5a7c8d9e0f1a2b3c4"
    assert client.get("/v1/status", headers={"X-IFP-Request-Id": given}).headers["X-IFP-Request-Id"] == given


@pytest.mark.parametrize("name", REQUIRED)
def test_a_missing_setting_is_named(env, monkeypatch, capsys, name):
    from app.config import load_settings

    monkeypatch.delenv(name)
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert name in str(stopped.value)


def test_a_missing_setting_stops_the_start_with_a_clear_message(env):
    broken = dict(os.environ)
    del broken[REQUIRED[-1]]
    result = subprocess.run(
        [sys.executable, "-c", "import app.main"], cwd="/app", env=broken, capture_output=True, text=True
    )
    assert result.returncode != 0
    assert "cannot start: missing required setting " + REQUIRED[-1] in result.stderr
    assert "Traceback" not in result.stderr


def test_the_image_refuses_another_service_name(env, monkeypatch, capsys):
    from app.config import load_settings

    monkeypatch.setenv("IFP_SERVICE", "some-other-service")
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert "IFP_SERVICE" in str(stopped.value)


@pytest.mark.parametrize("name,value", [("SAMPLE_INTERVAL_SECONDS", "0"), ("SAMPLE_INTERVAL_SECONDS", "x"),
                                        ("DOOR_URL", "api-door-eu:8090"), ("DOOR_URL", "http://a/?x=1")])
def test_a_wrong_value_is_named(env, monkeypatch, capsys, name, value):
    from app.config import load_settings

    monkeypatch.setenv(name, value)
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert name in str(stopped.value)


def test_secrets_are_not_printed(env):
    from app.config import load_settings

    settings = load_settings()
    assert env["SYSTEM_CLIENT_SECRET"] not in repr(settings)


def test_without_its_key_it_does_not_start(env, tmp_path):
    broken = dict(os.environ, IFP_KEYS_DIR=str(tmp_path / "empty"))
    result = subprocess.run(
        [sys.executable, "-c", "import app.main"], cwd="/app", env=broken, capture_output=True, text=True
    )
    assert result.returncode == 1
    assert "sample-system cannot start: the key own/assertion.key of sys-sample-dashboard" in result.stderr
    assert "Traceback" not in result.stderr
