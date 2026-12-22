"""Shared fixtures: the environment this image gets from Compose.

The values are those of docs/contracts/topology.yaml (audit-service-<cell>, cell eu).
"""

import importlib
import os
import sys

import pytest

ENV = {
    "IFP_CELL": "eu",
    "IFP_REGION": "EU",
    "IFP_SERVICE": "audit-service",
    "AUDIT_DB_HOST": "audit-db-eu",
    "AUDIT_DB_NAME": "audit",
    "IFP_PW_AUDIT_OWNER": "demo-eu-audit-owner",
    "IFP_PW_AUDIT_WRITER": "demo-eu-audit-writer",
    "ANCHOR_URL": "http://audit-anchor-eu:8000",
    "AUDIT_ANCHOR_EVERY_EVENTS": "100",
    "AUDIT_ANCHOR_EVERY_SECONDS": "60",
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
