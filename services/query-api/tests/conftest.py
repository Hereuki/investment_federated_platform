"""Shared fixtures: the environment each of the four instances gets from Compose.

The values are those of docs/contracts/topology.yaml, cell eu.
"""

import importlib
import os
import sys

import pytest

_SHARED = {
    "IFP_CELL": "eu",
    "IFP_REGION": "EU",
    "SESSION_URL": "http://session-service-eu:8000",
    "OPA_URL": "http://opa-eu:8181",
    "REGISTRY_URL": "http://registry-api-eu:8000",
    "AUDIT_URL": "http://audit-service-eu:8000",
}

ENV_OF_MODE = {
    "agents": {
        **_SHARED,
        "IFP_SERVICE": "query-api",
        "QUERY_API_MODE": "agents",
        "CATALOG_URL": "http://catalog-api-eu:8000",
        "EMBEDDING_URL": "http://embedding-eu:8000",
        "SLOT_URL_TEMPLATE": "http://ontop-slot-{nn}-eu:8000",
        "SERVING_DB_HOST": "serving-db-eu",
        "SERVING_DB_NAME": "serving",
        "LIVE_DB_HOST": "live-db-eu",
        "LIVE_DB_NAME": "live",
        "IFP_PW_LIVE_READER": "demo-eu-live-reader",
        "BUILD_CREDS_DIR": "/run/ifp/build-creds",
        "XREGION_URL": "http://xregion-broker:8000",
    },
    "steward": {
        **_SHARED,
        "IFP_SERVICE": "steward-query",
        "QUERY_API_MODE": "steward",
        "STEWARD_ONTOP_URL": "http://ontop-steward-eu:8000",
        "STEWARD_ALLWALLS_ONTOP_URL": "http://ontop-steward-allwalls-eu:8000",
    },
    "systems": {
        **_SHARED,
        "IFP_SERVICE": "systems-query",
        "QUERY_API_MODE": "systems",
        "CATALOG_URL": "http://catalog-api-eu:8000",
        "SLOT_URL_TEMPLATE": "http://ontop-slot-{nn}-eu:8000",
        "SERVING_DB_HOST": "serving-db-eu",
        "SERVING_DB_NAME": "serving",
        "BUILD_CREDS_DIR": "/run/ifp/build-creds",
    },
    "xregion": {
        **_SHARED,
        "IFP_SERVICE": "xregion-query",
        "QUERY_API_MODE": "xregion",
        "SLOT_URL_TEMPLATE": "http://ontop-slot-{nn}-eu:8000",
        "SERVING_DB_HOST": "serving-db-eu",
        "SERVING_DB_NAME": "serving",
        "BUILD_CREDS_DIR": "/run/ifp/build-creds",
    },
}

MODES = list(ENV_OF_MODE)

# Variables Python and pytest need themselves; everything else is removed before a test.
_KEEP = ("PATH", "HOME", "LANG", "LC_ALL", "PYTHON", "PIP_", "GPG_KEY", "PYTEST_")


@pytest.fixture
def set_env(monkeypatch):
    """Returns a function that sets exactly the environment of one mode."""

    def apply(mode: str) -> dict:
        for name in list(os.environ):
            if not name.startswith(_KEEP):
                monkeypatch.delenv(name)
        for name, value in ENV_OF_MODE[mode].items():
            monkeypatch.setenv(name, value)
        return dict(ENV_OF_MODE[mode])

    return apply


@pytest.fixture
def start(set_env):
    """Returns a function that starts the stub application in one mode."""
    from fastapi.testclient import TestClient

    opened = []

    def apply(mode: str) -> TestClient:
        set_env(mode)
        for name in [name for name in sys.modules if name == "app" or name.startswith("app.")]:
            del sys.modules[name]
        main = importlib.import_module("app.main")
        client = TestClient(main.app)
        client.__enter__()
        opened.append(client)
        return client

    yield apply
    for client in opened:
        client.__exit__(None, None, None)
