"""Shared fixtures of the unit tests (level L1: no network but the loopback).

The application is built from its parts (app.startup.build_runtime, app.api.create_oversight_app)
with the environment of the topology (oversight-service-<cell>, cell eu), a key folder as
keys-init writes it (made new for every test), the generated files of the image, and the
stand-ins of tests/fakes.py for every callee.
"""

from __future__ import annotations

import importlib
import json
import os
import sys

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import fakes  # noqa: E402
import ifp_common.logging as ifp_logging  # noqa: E402
from ifp_common.assertion import AssertionSigner  # noqa: E402
from ifp_common.keys import KeySet  # noqa: E402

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

IDENTITIES = ("ask-service", "oversight-service", "session-service", "registry-api", "catalog-api", "audit-service",
              "steward-query", "query-api", "portal", "agent-risk-m001", "wall-tests")
ENVELOPE_SIGNERS = ("steward-query", "query-api")


def _write(path: str, data: bytes, mode: int) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(data)
    os.chmod(path, mode)


def _private_pem(key) -> bytes:
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())


def _public_pem(key) -> bytes:
    return key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)


class KeyVolume:
    """A key folder of one cell: own/ of oversight-service and public/, as keys-init writes them."""

    def __init__(self, folder: str, cell: str = "eu", *, without: tuple[str, ...] = ()):
        self.folder = folder
        self.cell = cell
        self.assertion_keys = {identity: Ed25519PrivateKey.generate() for identity in IDENTITIES}
        self.session_key = Ed25519PrivateKey.generate()
        self.envelope_keys = {signer: Ed25519PrivateKey.generate() for signer in ENVELOPE_SIGNERS}
        index = []
        for identity, key in self.assertion_keys.items():
            _write(os.path.join(folder, "public", "assertion", f"{identity}.pub"), _public_pem(key), 0o444)
            index.append({"kid": f"{cell}.{identity}.assertion", "use": "assertion", "identity": identity,
                          "file": f"assertion/{identity}.pub"})
        _write(os.path.join(folder, "public", "session", "session-service.pub"), _public_pem(self.session_key), 0o444)
        index.append({"kid": f"{cell}.session-service.session", "use": "session", "identity": "session-service",
                      "file": "session/session-service.pub"})
        for signer, key in self.envelope_keys.items():
            _write(os.path.join(folder, "public", "envelope", f"{signer}.pub"), _public_pem(key), 0o444)
            index.append({"kid": f"{cell}.{signer}.envelope", "use": "envelope", "identity": signer,
                          "file": f"envelope/{signer}.pub"})
        index = [entry for entry in index if entry["kid"] not in without]
        _write(os.path.join(folder, "public", "keys.json"), json.dumps({"cell": cell, "keys": index}).encode(), 0o444)
        _write(os.path.join(folder, "own", "assertion.key"), _private_pem(self.assertion_keys["oversight-service"]),
               0o400)

    def assertion(self, identity: str, method: str, path: str, *, audience: str = "oversight-service",
                  cell: str | None = None) -> str:
        return AssertionSigner(identity, cell or self.cell, self.assertion_keys[identity]).make(audience, method, path)

    def keyset(self) -> KeySet:
        return KeySet.load(self.folder, cell=self.cell)


def fresh_app_modules() -> None:
    for name in [name for name in sys.modules if name == "app" or name.startswith("app.")]:
        del sys.modules[name]


@pytest.fixture
def env(monkeypatch, tmp_path):
    """Exactly the environment of the topology, and nothing else of ours."""
    for name in list(os.environ):
        if not name.startswith(_KEEP):
            monkeypatch.delenv(name)
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("IFP_KEYS_DIR", str(tmp_path / "keys"))
    monkeypatch.setattr(ifp_logging, "_threshold", None)
    return dict(ENV)


@pytest.fixture(scope="session")
def realm_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


class Service:
    """Calls oversight-service as ask-service does: its assertion and the person's token."""

    def __init__(self, client, rt, keys: KeyVolume, platform: fakes.Platform, realm: fakes.Realm):
        self.client, self.rt, self.keys, self.platform, self.realm = client, rt, keys, platform, realm

    def call(self, method: str, path: str, person: str | None = "stella.steward", *, json=None,
             caller: str | None = "ask-service", token: str | None = None, content: bytes | None = None,
             **token_changes):
        headers = {}
        if caller is not None:
            headers["X-IFP-Assertion"] = self.keys.assertion(caller, method, path.split("?")[0])
        if token is None and person is not None:
            token = self.realm.token(person, **token_changes)
        if token is not None:
            headers["Authorization"] = "Bearer " + token
        if content is not None:
            headers["Content-Type"] = "application/json"
            return self.client.request(method, path, content=content, headers=headers)
        return self.client.request(method, path, json=json, headers=headers)

    def opened_and_closed(self) -> tuple[int, int]:
        sessions = self.platform.sessions.values()
        return len(sessions), sum(1 for session in sessions if session["closed"])


def build_service(env, tmp_path, realm_key, *, settings_changes: dict | None = None, monkeypatch=None):
    from fastapi.testclient import TestClient

    keys = KeyVolume(str(tmp_path / "keys"))
    realm = fakes.Realm(realm_key)
    platform = fakes.Platform(keys, realm)
    for name, value in (settings_changes or {}).items():
        monkeypatch.setenv(name, value)
    fresh_app_modules()
    from ifp_common.keycloak import KeycloakVerifier, session_service_jwks

    from app.api import create_oversight_app
    from app.callees import Callees
    from app.config import load_settings
    from app.startup import build_runtime

    settings = load_settings()
    rt = build_runtime(settings)
    transport = httpx.MockTransport(platform.handler)
    rt.callees = Callees(settings, transport=transport)
    rt.callees.set_wait(0.6)
    rt.execute_pause = 0.05
    rt.keycloak = KeycloakVerifier(settings.keycloak_issuer, session_service_jwks(settings.session_url,
                                                                                    transport=transport),
                                   settings.platform_audience, ["ifp-portal-eu"])

    class Audit:
        """The service's own events go to the platform stand-in too (POST /v1/events)."""

        def __init__(self):
            from ifp_common.audit import AuditClient
            from ifp_common.http import ServiceClient

            self.client = AuditClient(settings.audit_url, client=ServiceClient(
                "audit-service", settings.audit_url, transport=transport), attempts=1)

        async def event(self, *a, **kw):
            return await self.client.event(*a, **kw)

        async def aclose(self):
            await self.client.aclose()

    rt.audit = Audit()
    app = create_oversight_app(rt, start_tasks=False)
    return TestClient(app), rt, keys, platform, realm


@pytest.fixture
def service(env, tmp_path, realm_key):
    client, rt, keys, platform, realm = build_service(env, tmp_path, realm_key)
    with client:
        yield Service(client, rt, keys, platform, realm)


@pytest.fixture
def gate_off_service(env, tmp_path, realm_key, monkeypatch):
    client, rt, keys, platform, realm = build_service(env, tmp_path, realm_key,
                                                      settings_changes={"ROLE_GATE": "off"}, monkeypatch=monkeypatch)
    with client:
        yield Service(client, rt, keys, platform, realm)


def error_code(response) -> str | None:
    if response.status_code < 400:
        return None
    body = response.json()
    assert set(body) == {"error"} and set(body["error"]) == {"code", "message", "audit_ref"}, body
    return body["error"]["code"]


def main_module():
    fresh_app_modules()
    return importlib.import_module("app.main")


@pytest.fixture
def neo4j_service(env, tmp_path, realm_key, monkeypatch):
    """oversight-service with STEWARD_ENGINE=neo4j (branch 46)."""
    client, rt, keys, platform, realm = build_service(env, tmp_path, realm_key,
                                                      settings_changes={"STEWARD_ENGINE": "neo4j"},
                                                      monkeypatch=monkeypatch)
    with client:
        yield Service(client, rt, keys, platform, realm)
