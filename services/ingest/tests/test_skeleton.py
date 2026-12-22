"""Skeleton cases of ingest (see TESTPLAN.md)."""

import json
import os
import subprocess
import sys

import pytest

REQUIRED = ['IFP_CELL', 'IFP_REGION', 'IFP_SERVICE', 'RECORD_DB_HOST', 'RECORD_DB_NAME', 'IFP_PW_RECORD_OWNER', 'IFP_PW_INGEST_WRITER', 'CATALOG_URL', 'AUDIT_URL', 'LANDING_DIRS']


def run_job(environment):
    return subprocess.run([sys.executable, "-m", "app"], cwd="/app", env=environment, capture_output=True, text=True)


def test_the_job_logs_one_line_and_exits_0(env):
    result = run_job(dict(os.environ))
    assert result.returncode == 0
    lines = [json.loads(line) for line in result.stdout.splitlines()]
    assert len(lines) == 1
    assert lines[0]["service"] == "ingest-batch"
    assert lines[0]["cell"] == "eu"
    assert lines[0]["event"] == "skeleton"
    assert lines[0]["detail"] == {"message": "skeleton: nothing to do yet"}


def test_the_job_can_run_again(env):
    assert run_job(dict(os.environ)).returncode == 0
    assert run_job(dict(os.environ)).returncode == 0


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
    result = run_job(broken)
    assert result.returncode != 0
    assert "cannot start: missing required setting " + REQUIRED[-1] in result.stderr
    assert "Traceback" not in result.stderr


def test_the_image_refuses_another_service_name(env, monkeypatch, capsys):
    from app.config import load_settings

    monkeypatch.setenv("IFP_SERVICE", "some-other-service")
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert "IFP_SERVICE" in str(stopped.value)
