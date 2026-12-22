"""Shared fixtures: the environment this image gets from Compose.

The values are those of docs/contracts/topology.yaml (llm-gateway-<cell>, cell eu).
"""

import importlib
import os
import sys

import pytest

ENV = {
    "IFP_CELL": "eu",
    "IFP_REGION": "EU",
    "IFP_SERVICE": "llm-gateway",
    "SESSION_URL": "http://session-service-eu:8000",
    "OPA_URL": "http://opa-eu:8181",
    "AUDIT_URL": "http://audit-service-eu:8000",
    "LOCAL_ROUTE": "llama",
    "LOCAL_LLM_URL": "http://local-llm-eu:8000",
    "LOCAL_PLAN_MODE": "guided",
    "HOSTED_PLAN_MODE": "model",
    "HOSTED_BASE_URL": "https://api.anthropic.com",
    "HOSTED_MODEL": "claude-opus-5-5",
    "HOSTED_PROXY_URL": "http://llm-egress-eu:8000",
    "CELL_SYNTHETIC_DEMO": "false",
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
