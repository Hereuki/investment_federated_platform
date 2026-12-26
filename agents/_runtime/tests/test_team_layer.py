"""What a team layer may configure (api/agent-runtime.md, section 8; case 11).

The image test: each agents/<agent>/Dockerfile may only start from ifp/agent-runtime, set
AGENT_IMAGE and copy the files of section 3; its test stage may add its tests. A Docker build
cannot run Docker, so the Dockerfile is checked here line by line, and the built images are
compared file by file in L2 (checks/l2.sh). The runtime itself refuses a layer that breaks a
limit: /readyz says generated = false and no run starts.
"""

from __future__ import annotations

import os
import re
import shutil

import pytest
import yaml

from conftest import TEST_DATA, team_layer

AGENTS = ("research", "risk", "client", "trading", "ops")


def section3(agent: str) -> set[tuple[str, str]]:
    return {
        (f"agents/{agent}/agent.yaml", "/app/agent.yaml"),
        (f"generated/contracts/{agent}.json", f"/app/generated/contracts/{agent}.json"),
        (f"generated/mcp/{agent}.tools.json", f"/app/generated/mcp/{agent}.tools.json"),
        (f"generated/openapi/{agent}.openapi.json", f"/app/generated/openapi/{agent}.openapi.json"),
        (f"generated/instructions/{agent}.md", f"/app/generated/instructions/{agent}.md"),
        (f"generated/questions/{agent}.json", f"/app/generated/questions/{agent}.json"),
    }


def _instructions(text: str) -> list[str]:
    joined = re.sub(r"\\\n", " ", text)
    return [line.strip() for line in joined.splitlines() if line.strip() and not line.strip().startswith("#")]


def dockerfile_problems(text: str, agent: str) -> list[str]:
    """Why an agent's Dockerfile is more than a team layer may be; [] when it is not."""
    lines = _instructions(text)
    problems = []
    if not lines or lines[0] != "FROM ifp/agent-runtime":
        problems.append("line 1 is not FROM ifp/agent-runtime")
    stages: list[list[str]] = []
    for line in lines[1:]:
        if line.upper().startswith("FROM "):
            stages.append([line])
        elif stages:
            stages[-1].append(line)
        else:
            problems.append(f"an instruction before the first stage: {line[:40]}")
    if len(stages) != 3:
        return problems + ["the stages are not exactly: agent, test, the run-time image"]
    agent_stage, test_stage, last = stages
    if agent_stage[0] != "FROM ifp/agent-runtime AS agent":
        problems.append("the first stage is not FROM ifp/agent-runtime AS agent")
    copies = set()
    for line in agent_stage[1:]:
        parts = line.split()
        if line == f"ENV AGENT_IMAGE={agent}":
            continue
        if parts[0] == "COPY" and len(parts) == 3:
            copies.add((parts[1], parts[2]))
            continue
        problems.append(f"the agent stage does more than ENV AGENT_IMAGE and COPY: {parts[0]}")
    if copies != section3(agent):
        problems.append("the agent stage does not copy exactly the files of section 3")
    if test_stage[0] != "FROM agent AS test":
        problems.append("the second stage is not FROM agent AS test")
    for line in test_stage[1:]:
        word = line.split()[0]
        if word in ("CMD", "ENTRYPOINT", "ENV", "EXPOSE", "HEALTHCHECK", "VOLUME", "WORKDIR"):
            problems.append(f"the test stage sets {word}")
        if word == "COPY" and not line.split()[-1].startswith(("/app/tests", "/opt/test-data")):
            problems.append("the test stage copies into the image's own folders")
    if last != ["FROM agent"]:
        problems.append("the run-time image is not FROM agent alone")
    return problems


def _dockerfile(agent: str) -> str:
    with open(f"{TEST_DATA}/agents/{agent}/Dockerfile", encoding="utf-8") as handle:
        return handle.read()


def test_case11_the_risk_dockerfile_is_a_team_layer_only():
    assert dockerfile_problems(_dockerfile("risk"), "risk") == []


@pytest.mark.parametrize("agent", [agent for agent in AGENTS if agent != "risk"])
def test_case11_the_other_dockerfiles_are_team_layers_only(agent):
    assert dockerfile_problems(_dockerfile(agent), agent) == []


@pytest.mark.parametrize("change,problem", [
    ("COPY agents/risk/hack.py /app/app/hack.py", "does not copy exactly the files of section 3"),
    ('CMD ["python", "-m", "team"]', "does more"),
    ("RUN pip install requests==2.32.0", "does more"),
    ("USER root", "does more"),
    ("ENV QUERY_URL=http://elsewhere:8000", "does more"),
    ("ENTRYPOINT [\"sh\"]", "does more"),
])
def test_case11_an_image_that_adds_code_a_package_a_command_or_a_setting_fails(change, problem):
    text = _dockerfile("risk").replace("ENV AGENT_IMAGE=risk", "ENV AGENT_IMAGE=risk\n" + change)
    assert any(problem in found for found in dockerfile_problems(text, "risk"))


def test_case11_a_last_stage_with_a_command_fails():
    text = _dockerfile("risk").rstrip() + '\nCMD ["python", "-m", "http.server"]\n'
    assert "the run-time image is not FROM agent alone" in dockerfile_problems(text, "risk")


def test_the_risk_team_layer_loads(tmp_path):
    from app.team import load_team

    team = load_team("risk", "rest", team_layer(str(tmp_path)))
    assert (team.agent, team.contract, team.surface, team.max_steps) == ("risk", "risk", "rest", 6)
    assert set(team.operations) == {"factor_exposure_changes", "fund_holding_weight", "holding_totals",
                                    "portfolio_factor_exposures", "portfolio_overview"}
    assert team.operations["holding_totals"] is True
    assert "holding_totals__other_region" in team.tools
    assert all("facts" not in entry["expect"] for entry in team.questions)


def _break(folder: str, how: str) -> None:
    path = f"{folder}/agent.yaml"
    data = yaml.safe_load(open(path, encoding="utf-8"))
    if how == "max_steps":
        data["max_steps"] = 20
    elif how == "citations":
        data["answer"]["citations"] = "optional"
    elif how == "extra":
        data["command"] = "python -m team"
    elif how == "agent":
        data["agent"] = "client"
    if how in ("max_steps", "citations", "extra", "agent"):
        yaml.safe_dump(data, open(path, "w", encoding="utf-8"))
    elif how == "tests_form":
        shutil.copy(f"{TEST_DATA}/generated/questions/risk.tests.json", f"{folder}/generated/questions/")
    elif how == "extra_file":
        open(f"{folder}/generated/mcp/hack.tools.json", "w").write("{}")
    elif how == "policy_extra":
        open(f"{folder}/generated/policy/other.json", "w").write("{}")
    elif how == "policy_missing":
        os.remove(f"{folder}/generated/policy/data.json")
    elif how == "missing":
        os.remove(f"{folder}/generated/openapi/risk.openapi.json")
    elif how == "other_contract":
        shutil.copy(f"{TEST_DATA}/generated/contracts/client.json", f"{folder}/generated/contracts/risk.json")


@pytest.mark.parametrize("how", ["max_steps", "citations", "extra", "agent", "tests_form", "extra_file", "missing",
                                 "other_contract", "policy_extra", "policy_missing"])
def test_case11_a_layer_beyond_its_limits_is_not_ready_and_starts_no_run(env, tmp_path, monkeypatch, how):
    from fastapi.testclient import TestClient

    from app.config import load_settings
    from app.main import Runtime, create_runtime_app
    from app.team import TeamProblem, load_team

    folder = team_layer(str(tmp_path))
    _break(folder, how)
    with pytest.raises(TeamProblem):
        load_team("risk", "rest", folder)
    runtime = Runtime(load_settings(), team_dir=folder)
    assert runtime.team is None
    with TestClient(create_runtime_app(runtime)) as client:
        assert client.get("/readyz").json()["checks"]["generated"] is False


def test_case11_a_layer_that_is_not_ready_refuses_every_run(world, tmp_path):
    os.makedirs(tmp_path / "broken")
    folder = team_layer(str(tmp_path / "broken"))
    _break(folder, "max_steps")
    from app.main import Runtime, create_runtime_app
    from fastapi.testclient import TestClient

    runtime = Runtime(world.settings, team_dir=folder)
    with TestClient(create_runtime_app(runtime)) as client:
        token, claims = world.session()
        response = client.post("/v1/runs", json=world.body(claims), headers=world.headers("/v1/runs", token))
        assert response.status_code == 503 and response.json()["error"]["code"] == "agent_error"
    assert world.query.calls == [] and world.gateway.received == []


def test_case11_a_layer_for_the_mcp_surface_is_refused_on_rest(tmp_path):
    from app.team import TeamProblem, load_team

    with pytest.raises(TeamProblem):
        load_team("risk", "mcp", team_layer(str(tmp_path)))
