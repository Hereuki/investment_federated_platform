"""Skeleton cases of llm-egress (see TESTPLAN.md)."""

import os
import re
import subprocess
import sys

import pytest

from ifp_common.stub import NOT_IMPLEMENTED_MESSAGE

REQUIRED = ['IFP_CELL', 'IFP_REGION', 'IFP_SERVICE']


def test_healthz_answers_200(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "llm-egress", "cell": "eu"}


def test_readyz_answers_200(client):
    response = client.get("/readyz")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": {"config": True}}


@pytest.mark.parametrize("method,path", [("GET", "/"), ("GET", "/v1/anything"), ("POST", "/v1/anything")])
def test_every_other_path_answers_501_with_the_standard_error_body(client, method, path):
    response = client.request(method, path)
    assert response.status_code == 501
    assert response.json() == {
        "error": {"code": "not_implemented", "message": NOT_IMPLEMENTED_MESSAGE, "audit_ref": None}
    }


def test_the_request_id_is_returned(client):
    made = client.get("/healthz").headers["X-IFP-Request-Id"]
    assert re.fullmatch(r"[0-9a-f]{32}", made)
    given = "0f3b6c1d2e4a49b5a7c8d9e0f1a2b3c4"
    assert client.get("/v1/anything", headers={"X-IFP-Request-Id": given}).headers["X-IFP-Request-Id"] == given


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


def test_the_settings_have_the_defaults_of_the_contract(env, monkeypatch):
    from app.config import load_settings

    monkeypatch.delenv("EGRESS_ALLOW")
    made = load_settings()
    assert made.egress_allow == "api.anthropic.com:443"
    assert (made.egress_connect_timeout_seconds, made.egress_idle_timeout_seconds, made.egress_max_connections) == (
        10, 300, 32)


@pytest.mark.parametrize("value", ["api.anthropic.com:443", "fake-anthropic:8000", "10.0.0.7:8443"])
def test_one_host_and_port_is_accepted(value):
    from app.config import parse_allow

    host, port = value.rsplit(":", 1)
    assert parse_allow(value) == (host, int(port))


@pytest.mark.parametrize(
    "value",
    [
        "", " ", "api.anthropic.com", "api.anthropic.com:", ":443", "api.anthropic.com:0", "api.anthropic.com:70000",
        "api.anthropic.com:443,example.org:443", "api.anthropic.com:443 example.org:443", "*:443",
        "*.anthropic.com:443", "https://api.anthropic.com:443", "api.anthropic.com:443/v1", "API.anthropic.com:443",
        "api.anthropic.com:https", " api.anthropic.com:443",
    ],
)
def test_a_wrong_egress_allow_stops_the_start_with_exit_code_2(env, value):
    broken = dict(os.environ)
    broken["EGRESS_ALLOW"] = value
    result = subprocess.run(
        [sys.executable, "-c", "import app.main"], cwd="/app", env=broken, capture_output=True, text=True
    )
    assert result.returncode == 2, (value, result.stderr)
    assert "llm-egress cannot start: EGRESS_ALLOW" in result.stderr and "Traceback" not in result.stderr
    assert '"event": "egress.config_invalid"' in result.stdout
