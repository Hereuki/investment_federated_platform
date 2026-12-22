"""Skeleton cases of the agent runtime (see TESTPLAN.md)."""

import os
import re
import subprocess
import sys

import pytest

from ifp_common.stub import NOT_IMPLEMENTED_MESSAGE

REQUIRED = [
    "IFP_CELL",
    "IFP_REGION",
    "IFP_SERVICE",
    "AGENT_ID",
    "AGENT_WALL_SCOPE",
    "AGENT_SURFACE",
    "QUERY_URL",
    "LLM_GATEWAY_URL",
]


def test_healthz_answers_200(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "agent-risk-m001", "cell": "eu"}


def test_readyz_answers_200(client):
    response = client.get("/readyz")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": {}}


@pytest.mark.parametrize("method,path", [("GET", "/"), ("POST", "/v1/runs"), ("GET", "/v1/runs/x/events")])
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
    del broken["LLM_GATEWAY_URL"]
    result = subprocess.run(
        [sys.executable, "-c", "import app.main"], cwd="/app", env=broken, capture_output=True, text=True
    )
    assert result.returncode != 0
    assert "cannot start: missing required setting LLM_GATEWAY_URL" in result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize(
    "name,value",
    [
        ("AGENT_ID", "poet"),  # not one of the five agents
        ("AGENT_SURFACE", "soap"),  # not mcp or rest
        ("AGENT_WALL_SCOPE", "us-m001"),  # a scope of the other cell
        ("AGENT_WALL_SCOPE", "eu-m002"),  # not the scope in the identity
        ("IFP_SERVICE", "agent-client-m001"),  # not the agent in AGENT_ID
    ],
)
def test_one_container_is_one_agent_and_one_wall_scope(env, monkeypatch, capsys, name, value):
    from app.config import load_settings

    monkeypatch.setenv(name, value)
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert "cannot start" in str(stopped.value)


def test_an_agent_image_refuses_another_agent_id(env, monkeypatch, capsys):
    from app.config import load_settings

    monkeypatch.setenv("AGENT_IMAGE", "risk")
    assert load_settings().agent_id == "risk"
    monkeypatch.setenv("AGENT_IMAGE", "client")
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert "AGENT_ID must be client" in str(stopped.value)
