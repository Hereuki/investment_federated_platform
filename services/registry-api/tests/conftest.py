"""Shared fixtures: the environment this image gets from Compose.

The values are those of docs/contracts/topology.yaml (registry-api-<cell>, cell eu).
"""

import importlib
import os
import sys

import pytest

ENV = {
    "IFP_CELL": "eu",
    "IFP_REGION": "EU",
    "IFP_SERVICE": "registry-api",
    "PLATFORM_DB_HOST": "platform-db-eu",
    "DB_NAME": "registry",
    "IFP_PW_REGISTRY_OWNER": "demo-eu-registry-owner",
    "IFP_PW_REGISTRY_APP": "demo-eu-registry-app",
    "AUDIT_URL": "http://audit-service-eu:8000",
    "REGISTRY_SLOT_COUNT": "10",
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


@pytest.fixture
def client(env):
    """The stub application, started with the environment above."""
    from fastapi.testclient import TestClient

    for name in [name for name in sys.modules if name == "app" or name.startswith("app.")]:
        del sys.modules[name]
    main = importlib.import_module("app.main")
    with TestClient(main.app) as test_client:
        yield test_client
