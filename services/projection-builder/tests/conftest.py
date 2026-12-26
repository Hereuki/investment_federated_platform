"""Shared fixtures of the unit tests (level L1: no database, no network).

The worker is tested with stand-ins for every callee and for the databases (FakeDb), so the
protocol of api/projection-builder.md, sections 4 to 9, can be followed call by call. The
generated files are the ones of the image (/app/generated).
"""

from __future__ import annotations

import asyncio
import datetime
import importlib
import os
import sys

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import ifp_common.logging as ifp_logging
from ifp_common import clock

ENV = {
    "IFP_CELL": "eu",
    "IFP_REGION": "EU",
    "IFP_SERVICE": "projection-builder",
    "RECORD_DB_HOST": "record-db-eu",
    "RECORD_DB_NAME": "record",
    "IFP_PW_BUILDER_READER": "demo-eu-builder-reader",
    "SERVING_DB_HOST": "serving-db-eu",
    "SERVING_DB_NAME": "serving",
    "IFP_PW_BUILDER": "demo-eu-builder",
    "IFP_PW_BUILD_VERIFIER": "demo-eu-build-verifier",
    "REGISTRY_URL": "http://registry-api-eu:8000",
    "SESSION_URL": "http://session-service-eu:8000",
    "OPA_URL": "http://opa-eu:8181",
    "CATALOG_URL": "http://catalog-api-eu:8000",
    "AUDIT_URL": "http://audit-service-eu:8000",
    "EMBEDDING_URL": "http://embedding-eu:8000",
    "SLOT_URL_TEMPLATE": "http://neo4j-slot-{nn}-eu:8000",
    "SLOTS_DIR": "/run/ifp/slots",
    "BUILD_CREDS_DIR": "/run/ifp/build-creds",
    "BUILD_ROW_CAP": "50000",
    "IFP_DEMO_DATE": "2026-12-18",
    "STANDING_REBUILD_AFTER_HOURS": "84",
}

_KEEP = ("PATH", "HOME", "LANG", "LC_ALL", "PYTHON", "PIP_", "GPG_KEY", "PYTEST_")
NOW = datetime.datetime(2026, 12, 21, 8, 40, 11, tzinfo=datetime.timezone.utc)


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(ifp_logging, "_threshold", None)
    yield
    clock.unfreeze()


@pytest.fixture
def env(monkeypatch, tmp_path):
    """Exactly the environment of the Compose file, with folders of the test."""
    for name in list(os.environ):
        if not name.startswith(_KEEP):
            monkeypatch.delenv(name)
    values = dict(ENV)
    keys = tmp_path / "keys"
    own = keys / "own"
    own.mkdir(parents=True)
    key = Ed25519PrivateKey.generate()
    path = own / "assertion.key"
    path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                       serialization.NoEncryption()))
    os.chmod(path, 0o400)
    slots = tmp_path / "slots"
    for n in range(1, 11):
        (slots / f"neo4j-slot-{n:02d}").mkdir(parents=True)
    creds = tmp_path / "creds"
    creds.mkdir()
    values.update(IFP_KEYS_DIR=str(keys), SLOTS_DIR=str(slots), BUILD_CREDS_DIR=str(creds),
                  BUILDER_STATUS_FILE=str(tmp_path / "status.json"))
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    return values


@pytest.fixture
def settings(env):
    from app.config import load_settings

    return load_settings()


@pytest.fixture(scope="session")
def gen():
    from app import generated

    return generated.load("/app/generated")


def fresh_main():
    for name in [n for n in sys.modules if n == "app.main"]:
        del sys.modules[name]
    return importlib.import_module("app.main")


def run(coro):
    return asyncio.run(coro)
