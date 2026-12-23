"""Skeleton cases of the Research agent image (see TESTPLAN.md)."""

import os
import subprocess
import sys

import pytest



def test_healthz_answers_200(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "agent-research-public", "cell": "eu"}


def test_readyz_reports_the_team_layer_not_ready(client):
    # The real runtime (branch 20) needs the team layer of api/agent-runtime.md, section 3. This
    # image still copies the skeleton's team/ placeholder: generated is false and no run starts
    # until branch 25 gives it its layer.
    response = client.get("/readyz")
    assert response.status_code == 503
    assert response.json()["checks"]["generated"] is False


@pytest.mark.parametrize("method,path,status,code", [
    ("POST", "/v1/runs", 401, "assertion_missing"),  # only ask-service may start a run
    ("GET", "/", 404, "not_found"),
])
def test_the_runtime_answers_as_the_real_runtime(client, tmp_path, method, path, status, code):
    import json

    from ifp_common.keys import KeySet

    (tmp_path / "public").mkdir()
    (tmp_path / "public" / "keys.json").write_text(json.dumps({"cell": "eu", "keys": []}))
    (tmp_path / "public" / "keys.json").chmod(0o444)
    client.app.state.keyset = KeySet.load(str(tmp_path), cell="eu")  # a key folder with no key in it
    response = client.request(method, path)
    assert response.status_code == status
    assert response.json()["error"]["code"] == code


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
