"""Shared fixtures of the ifp_common unit tests."""

import json

import pytest

import ifp_common.logging as ifp_logging
from ifp_common import clock

COMMON_ENV = {
    "IFP_CELL": "eu",
    "IFP_REGION": "EU",
    "IFP_SERVICE": "unit-test",
}


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """Every test starts from the three common variables and nothing else of ours."""
    import os

    for name in list(os.environ):
        if name.startswith("IFP_"):
            monkeypatch.delenv(name)
    for name, value in COMMON_ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(ifp_logging, "_threshold", None)  # as if setup_logging() never ran
    yield
    clock.unfreeze()


@pytest.fixture
def log_lines(capsys):
    """Returns a function that gives the JSON log lines written to stdout so far."""

    def read() -> list[dict]:
        out = capsys.readouterr().out
        return [json.loads(line) for line in out.splitlines() if line.strip()]

    return read
