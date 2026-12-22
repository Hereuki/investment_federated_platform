"""Shared fixtures: the environment this image gets from Compose.

The values are those of docs/contracts/topology.yaml (ask-service-<cell>, cell eu).
"""

import importlib
import os
import sys

import pytest

ENV = {
    "IFP_CELL": "eu",
    "IFP_REGION": "EU",
    "IFP_SERVICE": "ask-service",
    "PLATFORM_DB_HOST": "platform-db-eu",
    "DB_NAME": "ask",
    "IFP_PW_ASK_OWNER": "demo-eu-ask-owner",
    "IFP_PW_ASK_APP": "demo-eu-ask-app",
    "KEYCLOAK_ISSUER": "http://localhost:8082/realms/ifp",
    "PLATFORM_AUDIENCE": "ifp-platform-eu",
    "SESSION_URL": "http://session-service-eu:8000",
    "REGISTRY_URL": "http://registry-api-eu:8000",
    "QUERY_URL": "http://query-api-eu:8000",
    "LLM_GATEWAY_URL": "http://llm-gateway-eu:8000",
    "AUDIT_URL": "http://audit-service-eu:8000",
    "OVERSIGHT_URL": "http://oversight-service-eu:8000",
    "EMBEDDING_URL": "http://embedding-eu:8000",
    "AGENT_URL_TEMPLATE": "http://agent-{agent}-{scope}-eu:8000",
    "XREGION_URL": "http://xregion-broker:8000",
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
