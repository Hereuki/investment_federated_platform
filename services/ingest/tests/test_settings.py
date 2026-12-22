"""Settings and the command line (api/ingest.md, A3 and A12)."""

import os
import subprocess
import sys

import pytest

REQUIRED = ["IFP_CELL", "IFP_REGION", "IFP_SERVICE", "RECORD_DB_HOST", "IFP_PW_RECORD_OWNER",
            "IFP_PW_INGEST_WRITER", "CATALOG_URL", "AUDIT_URL"]


def test_the_defaults_of_the_contract(env):
    from app.config import load_settings

    settings = load_settings()
    assert settings.record_db_port == 5432 and settings.record_db_name == "record"
    assert settings.landing_dirs == "/landing/global:/landing/cell"
    assert settings.ingest_wait_seconds == 600 and settings.ingest_insert_rows == 1000


@pytest.mark.parametrize("name", REQUIRED)
def test_a_missing_setting_is_named(env, monkeypatch, name):
    from app.config import load_settings

    monkeypatch.delenv(name)
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert name in str(stopped.value)


@pytest.mark.parametrize("name, value", [("IFP_SERVICE", "some-other-service"), ("INGEST_INSERT_ROWS", "0"),
                                         ("INGEST_WAIT_SECONDS", "soon"), ("LANDING_DIRS", "landing"),
                                         ("RECORD_DB_PORT", "70000")])
def test_a_wrong_setting_is_refused(env, monkeypatch, name, value):
    from app.config import load_settings

    monkeypatch.setenv(name, value)
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert name in str(stopped.value)


def test_ingestion_runs_in_a_cell(env, monkeypatch):
    from app.config import load_settings

    monkeypatch.setenv("IFP_CELL", "global")
    monkeypatch.setenv("IFP_REGION", "GLOBAL")
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert "IFP_CELL" in str(stopped.value)


def test_a_missing_setting_stops_the_job_with_a_plain_message(env):
    broken = dict(os.environ)
    del broken["AUDIT_URL"]
    result = subprocess.run([sys.executable, "-m", "app.cli", "run"], cwd="/app", env=broken, capture_output=True,
                            text=True)
    assert result.returncode == 1
    assert "cannot start: missing required setting AUDIT_URL" in result.stderr
    assert "Traceback" not in result.stderr


def test_the_command_line_knows_run_and_status(env):
    result = subprocess.run([sys.executable, "-m", "app.cli", "--help"], cwd="/app", env=dict(os.environ),
                            capture_output=True, text=True)
    assert result.returncode == 0 and "run" in result.stdout and "status" in result.stdout


def test_status_without_a_database_ends_with_one_sentence(env, monkeypatch):
    environment = dict(os.environ, RECORD_DB_HOST="127.0.0.1", RECORD_DB_PORT="1")
    result = subprocess.run([sys.executable, "-m", "app.cli", "status"], cwd="/app", env=environment,
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 3
    assert result.stderr.strip() == "ingest-batch: the record database cannot be read."
