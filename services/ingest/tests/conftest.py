"""Shared fixtures: the environment this image gets from Compose.

The values are those of docs/contracts/topology.yaml (ingest-batch-<cell>, cell eu).
"""

import os

import pytest

ENV = {
    "IFP_CELL": "eu",
    "IFP_REGION": "EU",
    "IFP_SERVICE": "ingest-batch",
    "RECORD_DB_HOST": "record-db-eu",
    "RECORD_DB_NAME": "record",
    "IFP_PW_RECORD_OWNER": "demo-eu-record-owner",
    "IFP_PW_INGEST_WRITER": "demo-eu-ingest-writer",
    "CATALOG_URL": "http://catalog-api-eu:8000",
    "AUDIT_URL": "http://audit-service-eu:8000",
    "LANDING_DIRS": "/landing/global:/landing/cell",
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
