"""Shared fixtures of the unit tests (level L1: no database, no network).

The application is built from its parts (app.api.create_registry_app) with:
- a key folder as keys-init writes it, made new for every test, with a key pair for every
  caller name the tests use;
- the policy data of l2/generated (the demo wall scopes of both cells);
- a database stand-in that records whether a route opened a transaction, and whose rows are
  whatever the test puts into app.repo with monkeypatch;
- an audit stand-in that records the events and can be told to fail.
"""

from __future__ import annotations

import contextlib
import json
import os
import secrets
import time
import types

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import ifp_common.logging as ifp_logging
from ifp_common import clock
from ifp_common.assertion import AssertionSigner
from ifp_common.errors import IfpError
from ifp_common.keys import KeySet

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURES = os.path.join(HERE, "fixtures", "generated")
POLICY_DATA = os.path.join(FIXTURES, "policy", "data.json")
RELEASE = os.path.join(FIXTURES, "release.json")

ENV = {
    "IFP_CELL": "eu",
    "IFP_REGION": "EU",
    "IFP_SERVICE": "registry-api",
    "PLATFORM_DB_HOST": "platform-db-eu",
    "DB_NAME": "registry",
    "IFP_PW_REGISTRY_OWNER": "demo-eu-registry-owner",
    "IFP_PW_REGISTRY_APP": "demo-eu-registry-app",
    "AUDIT_URL": "http://audit-service-eu:8000",
    "REGISTRY_SLOT_COUNT": "10",
}

# Every identity that has a key in the platform (tokens.md, 1.3), plus the test identity.
IDENTITIES = (
    "portal", "ask-service", "session-service", "registry-api", "catalog-api", "query-api", "steward-query",
    "systems-query", "xregion-query", "llm-gateway", "oversight-service", "audit-service", "projection-builder",
    "ingest-batch", "tick-ingest", "first-builds", "xregion-broker", "sys-sample-dashboard", "wall-tests",
    "agent-research-public", "agent-research-rl01", "agent-risk-m001", "agent-risk-m002", "agent-client-m001",
    "agent-client-m002", "agent-trading-m001", "agent-ops-public",
)

# Variables Python and pytest need themselves; everything else is removed before a test.
_KEEP = ("PATH", "HOME", "LANG", "LC_ALL", "PYTHON", "PIP_", "GPG_KEY", "PYTEST_")


def _write(path: str, data: bytes, mode: int) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(data)
    os.chmod(path, mode)


def _private_pem(key: Ed25519PrivateKey) -> bytes:
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())


def _public_pem(key: Ed25519PrivateKey) -> bytes:
    return key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)


class KeyVolume:
    """A key folder of one cell: own/ of registry-api and public/, as keys-init writes them."""

    def __init__(self, folder: str, cell: str = "eu"):
        self.folder = folder
        self.cell = cell
        self.assertion_keys = {identity: Ed25519PrivateKey.generate() for identity in IDENTITIES}
        self.session_key = Ed25519PrivateKey.generate()
        index = []
        for identity, key in self.assertion_keys.items():
            _write(os.path.join(folder, "public", "assertion", f"{identity}.pub"), _public_pem(key), 0o444)
            index.append({"kid": f"{cell}.{identity}.assertion", "use": "assertion", "identity": identity,
                          "file": f"assertion/{identity}.pub"})
        _write(os.path.join(folder, "public", "session", "session-service.pub"), _public_pem(self.session_key), 0o444)
        index.append({"kid": f"{cell}.session-service.session", "use": "session", "identity": "session-service",
                      "file": "session/session-service.pub"})
        _write(os.path.join(folder, "public", "keys.json"),
               json.dumps({"cell": cell, "keys": index}).encode("ascii"), 0o444)
        _write(os.path.join(folder, "own", "assertion.key"), _private_pem(self.assertion_keys["registry-api"]), 0o400)

    def assertion(self, identity: str, method: str, path: str, *, audience: str = "registry-api") -> str:
        """A fresh assertion of `identity` for one request to registry-api."""
        return AssertionSigner(identity, self.cell, self.assertion_keys[identity]).make(audience, method, path)

    def approval(self, *, key: Ed25519PrivateKey | None = None, typ: str = "ifp-approval+jwt", **changes) -> str:
        """An approval token (tokens.md, 5.3), signed with the session key. `changes` replace
        claims; a value of ... removes the claim. Built with PyJWT, not with the shared
        library, so that a token the library would refuse to sign can be made."""
        now = int(time.time())
        apr = "apr_" + secrets.token_hex(16)
        claims = {
            "iss": "session-service", "cell": self.cell, "aud": "registry-api", "apr": apr, "jti": apr,
            "kind": "restriction_add", "requested_by": "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d",
            "approved_by": "9f8e7d6c-5b4a-4f3e-9d2c-1b0a9f8e7d6c",
            "target": {"entities": [{"class": "ifp:Issuer", "id": "ISS-GL-0042"}]},
            "reason_code": "inside_information", "iat": now, "exp": now + 120,
        }
        claims.update(changes)
        if "apr" in changes and "jti" not in changes:
            claims["jti"] = claims["apr"]
        claims = {name: value for name, value in claims.items() if value is not ...}
        return jwt.encode(claims, key or self.session_key, algorithm="EdDSA",
                          headers={"typ": typ, "kid": f"{self.cell}.session-service.session"})


class FakeAudit:
    """Stands in for ifp_common.audit.AuditClient: records events; fails when told to.

    Like audit-service, it answers a repeated idempotency key with the event it stored the
    first time and stores nothing. `lose_answer`: it stores the event and then fails, as when
    audit-service answered too late for the client.
    """

    def __init__(self):
        self.events: list[dict] = []
        self.fail = False
        self.lose_answer = False
        self.closed = False
        self._first: dict[str, str] = {}  # idempotency key -> the id of the event stored for it

    async def event_receipt(self, event_type: str, *, idempotency_key: str | None = None, **kw):
        unavailable = IfpError(503, "audit_unavailable", "The audit trail cannot be written, so nothing may be done.")
        if self.fail:
            raise unavailable
        if idempotency_key in self._first:
            return types.SimpleNamespace(event_id=self._first[idempotency_key])
        event_id = "evt_" + secrets.token_hex(16)
        self.events.append({"event_type": event_type, "event_id": event_id, "idempotency_key": idempotency_key, **kw})
        if idempotency_key is not None:
            self._first[idempotency_key] = event_id
        if self.lose_answer:
            raise unavailable
        return types.SimpleNamespace(event_id=event_id)

    async def event(self, event_type: str, **kw) -> str:
        return (await self.event_receipt(event_type, **kw)).event_id

    async def release_loaded(self, release: dict) -> str:
        return await self.event("release.loaded", fields={"release": release["release"]})

    async def aclose(self) -> None:
        self.closed = True

    def of_type(self, event_type: str) -> list[dict]:
        return [event for event in self.events if event["event_type"] == event_type]


class FakeDatabase:
    """Stands in for app.db.Database. It has no rows: a test gives the rows by replacing
    functions of app.repo. It records every transaction a route opened and how it ended."""

    def __init__(self):
        self.transactions: list[dict] = []
        self.up = True

    @contextlib.asynccontextmanager
    async def transaction(self, *, read_only: bool = False):
        if not self.up:
            raise IfpError(503, "registry_api_unavailable", "The registry cannot be used at the moment.")
        record = {"read_only": read_only, "outcome": "open"}
        self.transactions.append(record)
        try:
            yield object()
        except BaseException:
            record["outcome"] = "rolled_back"
            raise
        else:
            record["outcome"] = "committed"

    async def ping(self) -> bool:
        return self.up

    async def close(self) -> None:
        pass


@pytest.fixture(autouse=True)
def env(monkeypatch):
    """Exactly the environment of the topology, and nothing else of ours."""
    for name in list(os.environ):
        if not name.startswith(_KEEP):
            monkeypatch.delenv(name)
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(ifp_logging, "_threshold", None)
    yield dict(ENV)
    clock.unfreeze()


@pytest.fixture
def keys(tmp_path, monkeypatch) -> KeyVolume:
    volume = KeyVolume(str(tmp_path / "keys"))
    monkeypatch.setenv("IFP_KEYS_DIR", volume.folder)
    return volume


@pytest.fixture
def policy():
    from app.policy import load_policy

    return load_policy("eu", POLICY_DATA)


@pytest.fixture
def parts(keys, policy):
    """The parts of an application: (runtime, audit, database, keys)."""
    from app.api import Runtime
    from app.config import load_settings

    audit, database = FakeAudit(), FakeDatabase()
    runtime = Runtime(settings=load_settings(), policy=policy, db=database, audit=audit, released=True,
                      release_path=RELEASE)
    return runtime, audit, database, keys


class Caller:
    """Calls the application in the name of a service: every request carries a fresh assertion."""

    def __init__(self, client, keys: KeyVolume):
        self.client = client
        self.keys = keys

    def request(self, identity: str | None, method: str, path: str, *, params=None, json=None, headers=None):
        all_headers = dict(headers or {})
        if identity is not None:
            all_headers["X-IFP-Assertion"] = self.keys.assertion(identity, method, path)
        return self.client.request(method, path, params=params, json=json, headers=all_headers)


@pytest.fixture
def call(parts):
    """call.request("ask-service", "GET", "/v1/live-builds", params={...}) against the application."""
    from fastapi.testclient import TestClient

    from app.api import create_registry_app

    runtime, _, _, keys = parts
    app = create_registry_app(runtime, keyset=KeySet.load(keys.folder, cell="eu"), start_release_task=False)
    with TestClient(app) as client:
        yield Caller(client, keys)


def error_code(response) -> str | None:
    """The code of a standard error body; None for a success."""
    if response.status_code < 400:
        return None
    body = response.json()
    assert set(body) == {"error"} and set(body["error"]) == {"code", "message", "audit_ref"}, body
    return body["error"]["code"]
