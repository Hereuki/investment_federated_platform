"""Start-up, settings and health of the runtime (api/agent-runtime.md, sections 3 and 5.3)."""

import os
import re
import subprocess
import sys

import pytest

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


def test_readyz_names_its_four_checks_and_the_bare_runtime_is_not_ready(client):
    # The bare runtime image holds no team layer: generated is false, so no run is started.
    response = client.get("/readyz")
    assert response.status_code == 503
    assert response.json()["status"] == "not_ready"
    assert set(response.json()["checks"]) == {"keys", "generated", "query_api", "llm_gateway"}
    assert response.json()["checks"]["generated"] is False


def test_readyz_is_ready_with_keys_team_layer_and_callees(world):
    response = world.client.get("/readyz")
    assert response.status_code == 200, response.json()
    assert response.json() == {"status": "ready", "checks": {"keys": True, "generated": True, "query_api": True,
                                                              "llm_gateway": True}}


@pytest.mark.parametrize("method,path", [("GET", "/"), ("GET", "/v1/runs"), ("GET", "/v1/runs/x/events"),
                                         ("POST", "/v1/runs/x/answer")])
def test_there_is_nothing_else(client, method, path):
    response = client.request(method, path)
    assert response.status_code in (404, 405)
    assert response.json()["error"]["code"] in ("not_found", "method_not_allowed")


def test_the_request_id_is_returned(client):
    made = client.get("/healthz").headers["X-IFP-Request-Id"]
    assert re.fullmatch(r"[0-9a-f]{32}", made)
    given = "0f3b6c1d2e4a49b5a7c8d9e0f1a2b3c4"
    assert client.get("/healthz", headers={"X-IFP-Request-Id": given}).headers["X-IFP-Request-Id"] == given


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
        ("AGENT_MAX_CONCURRENT_RUNS", "0"),
        ("AGENT_RUN_TIMEOUT_SECONDS", "601"),  # longer than a session lives
        ("AGENT_GUIDED_MAX_OPERATIONS", "zero"),
    ],
)
def test_one_container_is_one_agent_and_one_wall_scope(env, monkeypatch, capsys, name, value):
    from app.config import load_settings

    monkeypatch.setenv(name, value)
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert "cannot start" in str(stopped.value)


def test_the_defaults_of_section_3(env):
    from app.config import load_settings

    settings = load_settings()
    assert (settings.agent_max_concurrent_runs, settings.agent_run_timeout_seconds,
            settings.agent_guided_max_operations) == (2, 540, 4)


def test_an_agent_image_refuses_another_agent_id(env, monkeypatch, capsys):
    from app.config import load_settings

    monkeypatch.setenv("AGENT_IMAGE", "risk")
    assert load_settings().agent_id == "risk"
    monkeypatch.setenv("AGENT_IMAGE", "client")
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert "AGENT_ID must be client" in str(stopped.value)
