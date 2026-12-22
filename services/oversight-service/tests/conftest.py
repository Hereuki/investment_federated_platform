"""Shared fixtures: the environment this image gets from Compose.

The values are those of docs/contracts/topology.yaml (oversight-service-<cell>, cell eu).
"""

import importlib
import os
import sys

import pytest

ENV = {
    "IFP_CELL": "eu",
    "IFP_REGION": "EU",
    "IFP_SERVICE": "oversight-service",
    "KEYCLOAK_ISSUER": "http://localhost:8082/realms/ifp",
    "PLATFORM_AUDIENCE": "ifp-platform-eu",
    "SESSION_URL": "http://session-service-eu:8000",
    "REGISTRY_URL": "http://registry-api-eu:8000",
    "CATALOG_URL": "http://catalog-api-eu:8000",
    "AUDIT_URL": "http://audit-service-eu:8000",
    "STEWARD_QUERY_URL": "http://steward-query-eu:8000",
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
