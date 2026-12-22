"""Skeleton cases of the Research agent image (see TESTPLAN.md)."""

import os
import subprocess
import sys

import pytest

from ifp_common.stub import NOT_IMPLEMENTED_MESSAGE


def test_healthz_answers_200(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "agent-research-public", "cell": "eu"}


def test_readyz_answers_200(client):
    response = client.get("/readyz")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": {}}


@pytest.mark.parametrize("method,path", [("GET", "/"), ("POST", "/v1/runs")])
def test_every_other_path_answers_501_with_the_standard_error_body(client, method, path):
    response = client.request(method, path)
    assert response.status_code == 501
    assert response.json() == {
        "error": {"code": "not_implemented", "message": NOT_IMPLEMENTED_MESSAGE, "audit_ref": None}
    }


def test_a_missing_setting_stops_the_start_with_a_clear_message(env):
    broken = dict(os.environ)
    del broken["QUERY_URL"]
    result = subprocess.run(
        [sys.executable, "-c", "import app.main"], cwd="/app", env=broken, capture_output=True, text=True
    )
    assert result.returncode != 0
    assert "cannot start: missing required setting QUERY_URL" in result.stderr
    assert "Traceback" not in result.stderr


def test_the_image_knows_which_agent_it_is():
    assert os.environ["AGENT_IMAGE"] == "research"


def test_the_image_refuses_to_run_as_another_agent(env, monkeypatch, capsys):
    from app.config import load_settings

    monkeypatch.setenv("AGENT_ID", "risk")
    monkeypatch.setenv("IFP_SERVICE", "agent-risk-public")
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert "AGENT_ID must be research" in str(stopped.value)


def test_the_team_layer_is_in_the_image():
    import team

    assert team.__doc__
