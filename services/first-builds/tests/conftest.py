"""Shared fixtures: the environment this image gets from Compose.

The values are those of docs/contracts/topology.yaml (first-builds-<cell>, cell eu).
"""

import os

import pytest

ENV = {
    "IFP_CELL": "eu",
    "IFP_REGION": "EU",
    "IFP_SERVICE": "first-builds",
    "REGISTRY_URL": "http://registry-api-eu:8000",
    "FIRST_BUILDS_TIMEOUT_SECONDS": "900",
    "FIRST_BUILDS_STATUS_FILE": "/status/first-builds.json",
}

# Variables Python and pytest need themselves; everything else is removed before a test.
_KEEP = ("PATH", "HOME", "LANG", "LC_ALL", "PYTHON", "PIP_", "GPG_KEY", "PYTEST_")


@pytest.fixture
def env(monkeypatch):
    """Exactly the environment above, and nothing else of ours."""
    for name in list(os.environ):
        if not name.startswith(_KEEP):
            monkeypatch.delenv(name)
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    return dict(ENV)
