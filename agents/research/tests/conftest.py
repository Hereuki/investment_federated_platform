"""Shared fixtures: the environment this agent's container gets from Compose.

The values are those of docs/contracts/topology.yaml (agent-research-public-<cell>, cell eu).
"""

import importlib
import os
import sys

import pytest

ENV = {
    "IFP_CELL": "eu",
    "IFP_REGION": "EU",
    "IFP_SERVICE": "agent-research-public",
    "AGENT_ID": "research",
    "AGENT_WALL_SCOPE": "eu-public",
    "AGENT_SURFACE": "mcp",
    "QUERY_URL": "http://query-api-eu:8000",
    "LLM_GATEWAY_URL": "http://llm-gateway-eu:8000",
}

# Variables Python and pytest need themselves, and AGENT_IMAGE, which the image itself sets.
# Everything else is removed before a test.
_KEEP = ("PATH", "HOME", "LANG", "LC_ALL", "PYTHON", "PIP_", "GPG_KEY", "PYTEST_", "AGENT_IMAGE")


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
