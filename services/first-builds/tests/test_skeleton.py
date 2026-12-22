"""Skeleton cases of first-builds (see TESTPLAN.md)."""

import json
import os
import subprocess
import sys

import pytest

REQUIRED = ['IFP_CELL', 'IFP_REGION', 'IFP_SERVICE', 'REGISTRY_URL']


def run_job(environment):
    return subprocess.run([sys.executable, "-m", "app"], cwd="/app", env=environment, capture_output=True, text=True)


@pytest.fixture
def status_file(env, monkeypatch, tmp_path):
    path = tmp_path / "first-builds.json"
    monkeypatch.setenv("FIRST_BUILDS_STATUS_FILE", str(path))
    return path


def test_the_job_exits_0_and_writes_the_status_file(status_file):
    result = run_job(dict(os.environ))
    assert result.returncode == 0
    status = json.loads(status_file.read_text(encoding="utf-8"))
    assert status["version"] == 1
    assert status["cell"] == "eu"
    assert [(build["agent"], build["scope"]) for build in status["builds"]] == [
        ("research", "public"),
        ("research", "rl01"),
        ("risk", "m001"),
        ("risk", "m002"),
        ("client", "m001"),
        ("client", "m002"),
        ("trading", "m001"),
        ("ops", "public"),
    ]
    # The layout of docs/contracts/api/jobs.md, section 5.
    assert list(status) == [
        "version", "cell", "started_at", "finished_at", "complete", "timed_out", "builds", "summary"]
    assert status["complete"] is True and status["timed_out"] is False
    assert len(status["started_at"]) == 20 and status["started_at"].endswith("Z")
    assert status["builds"][2] == {
        "agent": "risk", "projection": "risk", "scope": "m001", "wall_scope": "eu-m001",
        "state": "failed", "failure_code": "not_implemented",
    }
    assert {build["state"] for build in status["builds"]} == {"failed"}
    assert status["summary"] == {"total": 8, "live": 0, "failed": 8, "pending": 0}
    assert not status_file.with_name("first-builds.json.tmp").exists()


def test_the_job_logs_the_skeleton_line(status_file):
    result = run_job(dict(os.environ))
    lines = [json.loads(line) for line in result.stdout.splitlines()]
    assert lines[0]["event"] == "skeleton"
    assert lines[0]["detail"] == {"message": "skeleton: nothing to do yet"}
    assert lines[1]["event"] == "status_written"
    assert lines[1]["detail"] == {"total": 8, "live": 0, "failed": 8, "pending": 0}


def test_the_job_can_run_again(status_file):
    assert run_job(dict(os.environ)).returncode == 0
    assert run_job(dict(os.environ)).returncode == 0
    assert len(json.loads(status_file.read_text(encoding="utf-8"))["builds"]) == 8


def test_the_job_still_exits_0_when_the_status_file_cannot_be_written(env, monkeypatch):
    monkeypatch.setenv("FIRST_BUILDS_STATUS_FILE", "/no-such-folder/first-builds.json")
    result = run_job(dict(os.environ))
    assert result.returncode == 0
    events = [json.loads(line)["event"] for line in result.stdout.splitlines()]
    assert "status_not_written" in events


def test_the_settings_with_a_default_take_the_value_of_the_contract(env, monkeypatch):
    from app.config import load_settings

    for name in ("FIRST_BUILDS_TIMEOUT_SECONDS", "FIRST_BUILDS_STATUS_FILE"):
        monkeypatch.delenv(name)
    made = load_settings()
    assert made.first_builds_timeout_seconds == 900 and made.first_builds_poll_seconds == 5
    assert made.first_builds_status_file == "/status/first-builds.json"


@pytest.mark.parametrize("name", REQUIRED)
def test_a_missing_setting_is_named(env, monkeypatch, capsys, name):
    from app.config import load_settings

    monkeypatch.delenv(name)
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert name in str(stopped.value)


def test_a_missing_setting_stops_the_start_with_a_clear_message(env):
    broken = dict(os.environ)
    del broken["REGISTRY_URL"]
    result = run_job(broken)
    assert result.returncode != 0
    assert "cannot start: missing required setting REGISTRY_URL" in result.stderr
    assert "Traceback" not in result.stderr
