"""The Research agent image: the runtime plus the Research team layer (api/agent-runtime.md, 3 and 8)."""

import json
import os
import subprocess
import sys

import pytest

SECTION3 = ["/app/agent.yaml", "/app/generated/contracts/research.json", "/app/generated/mcp/research.tools.json",
            "/app/generated/openapi/research.openapi.json", "/app/generated/instructions/research.md",
            "/app/generated/questions/research.json",
            "/app/generated/policy/data.json"]  # added by the runtime image (branch 45)


def test_healthz_answers_200(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "agent-research-public", "cell": "eu"}


def test_the_team_layer_is_ready_in_the_image(client):
    # keys, query_api and llm_gateway are not there in a build; the team layer is.
    checks = client.get("/readyz").json()["checks"]
    assert checks["generated"] is True


def test_the_image_knows_which_agent_it_is():
    assert os.environ["AGENT_IMAGE"] == "research"


def test_the_image_refuses_to_run_as_another_agent(env, monkeypatch, capsys):
    from app.config import load_settings

    monkeypatch.setenv("AGENT_ID", "ops")
    monkeypatch.setenv("IFP_SERVICE", "agent-ops-public")
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert "AGENT_ID must be research" in str(stopped.value)


def test_a_missing_setting_stops_the_start_with_a_clear_message(env):
    broken = dict(os.environ)
    del broken["QUERY_URL"]
    result = subprocess.run(
        [sys.executable, "-c", "import app.main"], cwd="/app", env=broken, capture_output=True, text=True
    )
    assert result.returncode != 0
    assert "cannot start: missing required setting QUERY_URL" in result.stderr
    assert "Traceback" not in result.stderr


def test_the_image_holds_exactly_the_files_of_section_3():
    for path in SECTION3:
        assert os.path.isfile(path), path
    held = []
    for root, _, files in os.walk("/app/generated"):
        held.extend(os.path.join(root, name) for name in files)
    assert sorted(held) == sorted(SECTION3[1:])
    assert not os.path.exists("/app/team")  # no program code of the team


def test_the_routing_form_holds_no_expected_value():
    form = json.load(open("/app/generated/questions/research.json", encoding="utf-8"))
    for entry in form["questions"]:
        assert set(entry["expect"]) <= {"operation", "parameters"}
        assert "must_not_contain" not in entry


def test_the_team_layer_loads_as_the_runtime_reads_it():
    from app.team import load_team

    team = load_team("research", "mcp")
    assert team.contract == "research" and team.max_steps == 6 and team.surface == "mcp"


def test_the_image_files_cannot_be_changed_by_the_runtime_user():
    for path in SECTION3:
        with pytest.raises(OSError):
            open(path, "a").close()


def test_the_team_layer_is_refused_on_the_other_surface():
    from app.team import TeamProblem, load_team

    with pytest.raises(TeamProblem):
        load_team("research", "rest")
