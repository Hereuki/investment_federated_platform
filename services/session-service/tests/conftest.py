"""Shared fixtures: the environment this image gets from Compose.

The values are those of docs/contracts/topology.yaml (session-service-<cell>, cell eu).
"""

import importlib
import os
import sys

import pytest

ENV = {
    "IFP_CELL": "eu",
    "IFP_REGION": "EU",
    "IFP_SERVICE": "session-service",
    "PLATFORM_DB_HOST": "platform-db-eu",
    "DB_NAME": "session",
    "IFP_PW_SESSION_OWNER": "demo-eu-session-owner",
    "IFP_PW_SESSION_APP": "demo-eu-session-app",
    "KEYCLOAK_ISSUER": "http://localhost:8082/realms/ifp",
    "KEYCLOAK_INTERNAL_URL": "http://keycloak:8080",
    "PLATFORM_AUDIENCE": "ifp-platform-eu",
    "OPA_URL": "http://opa-eu:8181",
    "AUDIT_URL": "http://audit-service-eu:8000",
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
    """The application, started with the environment above. The start-up (migrations) is
    not run: it needs the database, which the compose test provides."""
    from fastapi.testclient import TestClient

    for name in [name for name in sys.modules if name == "app" or name.startswith("app.")]:
        del sys.modules[name]
    main = importlib.import_module("app.main")
    yield TestClient(main.app)
