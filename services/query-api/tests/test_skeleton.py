"""Skeleton cases of query-api (see TESTPLAN.md). The settings cases run for all four modes; the
health and 501 cases for the mode that is still a stub (xregion). The agents mode is the real
service: tests/test_agents.py; the systems mode (branch 33): tests/test_systems.py; the steward
mode (branch 31): tests/test_steward.py."""

import os
import re
import subprocess
import sys

import pytest

from ifp_common.stub import NOT_IMPLEMENTED_MESSAGE

from conftest import ENV_OF_MODE, MODES, STUB_MODES

# QUERY_ENGINE_<CONTRACT> (ontop) and the STEWARD_* settings (api/query-api.md 3) have defaults:
# leaving one out is not a missing setting.
REQUIRED = [(mode, name) for mode in MODES for name in ENV_OF_MODE[mode]
            if not name.startswith(("QUERY_ENGINE_", "STEWARD_"))]


@pytest.mark.parametrize("mode", STUB_MODES)
def test_healthz_answers_200_with_the_identity_of_the_mode(start, mode):
    response = start(mode).get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": ENV_OF_MODE[mode]["IFP_SERVICE"], "cell": "eu"}


@pytest.mark.parametrize("mode", STUB_MODES)
def test_readyz_answers_200(start, mode):
    response = start(mode).get("/readyz")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": {}}


@pytest.mark.parametrize("mode", STUB_MODES)
@pytest.mark.parametrize(
    "method,path", [("GET", "/"), ("POST", "/v1/operations/anything"), ("POST", "/mcp"), ("GET", "/openapi/x.json")]
)
def test_every_other_path_answers_501_with_the_standard_error_body(start, mode, method, path):
    response = start(mode).request(method, path)
    assert response.status_code == 501
    assert response.json() == {
        "error": {"code": "not_implemented", "message": NOT_IMPLEMENTED_MESSAGE, "audit_ref": None}
    }


def test_the_request_id_is_returned(start):
    client = start("xregion")
    made = client.get("/healthz").headers["X-IFP-Request-Id"]
    assert re.fullmatch(r"[0-9a-f]{32}", made)
    given = "0f3b6c1d2e4a49b5a7c8d9e0f1a2b3c4"
    assert client.get("/v1/anything", headers={"X-IFP-Request-Id": given}).headers["X-IFP-Request-Id"] == given


@pytest.mark.parametrize("mode,name", REQUIRED)
def test_a_missing_setting_is_named(set_env, monkeypatch, capsys, mode, name):
    from app.config import load_settings

    set_env(mode)
    monkeypatch.delenv(name)
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert name in str(stopped.value)


@pytest.mark.parametrize("mode", MODES)
def test_a_missing_setting_stops_the_start_with_a_clear_message(set_env, mode):
    set_env(mode)
    broken = dict(os.environ)
    del broken["AUDIT_URL"]
    result = subprocess.run(
        [sys.executable, "-c", "import app.main"], cwd="/app", env=broken, capture_output=True, text=True
    )
    assert result.returncode != 0
    assert "cannot start: missing required setting AUDIT_URL" in result.stderr
    assert "Traceback" not in result.stderr


def test_an_unknown_mode_is_refused(set_env, monkeypatch, capsys):
    from app.config import load_settings

    set_env("agents")
    monkeypatch.setenv("QUERY_API_MODE", "everything")
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert "QUERY_API_MODE" in str(stopped.value)


@pytest.mark.parametrize("mode", MODES)
def test_the_identity_must_match_the_mode(set_env, monkeypatch, capsys, mode):
    # steward-query must never run with the agents settings, and so on.
    from app.config import load_settings

    set_env(mode)
    wrong = "steward-query" if mode != "steward" else "query-api"
    monkeypatch.setenv("IFP_SERVICE", wrong)
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert "IFP_SERVICE must be " + ENV_OF_MODE[mode]["IFP_SERVICE"] in str(stopped.value)


def test_each_mode_loads_its_own_settings(set_env):
    from app.config import AgentsSettings, StewardSettings, SystemsSettings, XregionSettings, load_settings

    expected = {
        "agents": AgentsSettings,
        "steward": StewardSettings,
        "systems": SystemsSettings,
        "xregion": XregionSettings,
    }
    for mode in MODES:
        set_env(mode)
        assert type(load_settings()) is expected[mode]


def test_secrets_are_not_printed(set_env):
    from app.config import load_settings

    env = set_env("agents")
    assert env["IFP_PW_LIVE_READER"] not in repr(load_settings())
