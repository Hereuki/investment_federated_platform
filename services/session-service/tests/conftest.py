"""Shared fixtures of the unit tests (level L1: no database, no network but the loopback).

The application is built from its parts (app.api.create_session_app) with:
- a key folder as keys-init writes it, made new for every test: a key pair for every caller
  name the tests use, and the own folder of session-service (assertion.key, session.key);
- the generated files of the image (/app/generated: policy data, contracts, release.json);
- a test RSA key acting as Keycloak (tests mint the Keycloak tokens; docs/test-plans, "Test data");
- the REAL policy engine: the opa binary of the platform's image with the generated bundle,
  started once on 127.0.0.1 (a fake one, that can say yes, no or nothing, where a test needs it);
- a database in memory (tests/memstore.py) and an audit stand-in that checks every event
  with the shared library's own rules, records it, and fails when told to.
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
import uuid

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ifp_common.logging as ifp_logging  # noqa: E402
from ifp_common import clock  # noqa: E402
from ifp_common.assertion import AssertionSigner  # noqa: E402
from ifp_common.audit import build_event  # noqa: E402
from ifp_common.errors import IfpError  # noqa: E402
from ifp_common.keys import KeySet  # noqa: E402

ISSUER = "http://localhost:8082/realms/ifp"
ENV = {
    "IFP_CELL": "eu",
    "IFP_REGION": "EU",
    "IFP_SERVICE": "session-service",
    "PLATFORM_DB_HOST": "platform-db-eu",
    "DB_NAME": "session",
    "IFP_PW_SESSION_OWNER": "demo-eu-session-owner",
    "IFP_PW_SESSION_APP": "demo-eu-session-app",
    "KEYCLOAK_ISSUER": ISSUER,
    "KEYCLOAK_INTERNAL_URL": "http://keycloak:8080",
    "PLATFORM_AUDIENCE": "ifp-platform-eu",
    "OPA_URL": "http://opa-eu:8181",
    "AUDIT_URL": "http://audit-service-eu:8000",
}

# Every identity that has a key in the platform (tokens.md, 1.3), plus the test identity.
IDENTITIES = (
    "portal", "ask-service", "session-service", "registry-api", "catalog-api", "query-api", "steward-query",
    "systems-query", "xregion-query", "llm-gateway", "oversight-service", "audit-service", "projection-builder",
    "ingest-batch", "tick-ingest", "first-builds", "xregion-broker", "sys-sample-dashboard", "wall-tests",
    "agent-research-public", "agent-research-rl01", "agent-risk-m001", "agent-risk-m002", "agent-client-m001",
    "agent-client-m002", "agent-trading-m001", "agent-ops-public",
)

# The demo users of docs/contracts/demo-world.md, section 4, as Keycloak puts them in a token,
# and the test persons of the test plan ("Test data").
PERSONS = {
    "rita.research": ["/roles/research-analyst", "/regions/EU", "/restricted-lists/RL-EU-01"],
    "ravi.research": ["/roles/research-analyst", "/regions/EU"],
    "rob.risk": ["/roles/risk-analyst", "/regions/EU", "/mandates/M-EU-001", "/mandates/M-EU-002"],
    "clara.client": ["/roles/client-manager", "/regions/EU", "/mandates/M-EU-001"],
    "chen.client": ["/roles/client-manager", "/regions/EU", "/mandates/M-EU-002"],
    "tom.trader": ["/roles/trader", "/regions/EU", "/mandates/M-EU-001"],
    "olga.ops": ["/roles/ops-analyst", "/regions/EU", "/regions/US"],
    "stella.steward": ["/roles/data-steward", "/regions/EU", "/regions/US"],
    "carl.compliance": ["/roles/compliance-officer", "/regions/EU", "/regions/US"],
    "cora.compliance": ["/roles/compliance-officer", "/regions/EU", "/regions/US"],
    "nina.none": [],
    "uma.research": ["/roles/research-analyst", "/regions/US", "/restricted-lists/RL-US-01"],
    "ulf.risk": ["/roles/risk-analyst", "/regions/US", "/mandates/M-US-001", "/mandates/M-US-002"],
    "una.client": ["/roles/client-manager", "/regions/US", "/mandates/M-US-001"],
    "tess.trader": ["/roles/trader", "/regions/US", "/mandates/M-US-001"],
    "gina.global": ["/roles/risk-analyst", "/regions/EU", "/regions/US", "/mandates/M-EU-001", "/mandates/M-US-001"],
    # Test persons: a risk analyst entitled to M-EU-001 only (SES-01, SES-02); one with two
    # mandates and a restricted list (SES-07), plus a wall of the other cell and one nobody registered.
    "ria.one": ["/roles/risk-analyst", "/regions/EU", "/mandates/M-EU-001"],
    "max.many": ["/roles/risk-analyst", "/regions/EU", "/mandates/M-EU-001", "/mandates/M-EU-002",
                 "/restricted-lists/RL-EU-01", "/mandates/M-US-001", "/mandates/M-XX-999", "/teams/quant"],
}
SUBS = {name: str(uuid.uuid5(uuid.NAMESPACE_URL, "ifp-test/" + name)) for name in PERSONS}
DISPLAY = {name: " ".join(part.capitalize() for part in name.split(".")) for name in PERSONS}

_KEEP = ("PATH", "HOME", "LANG", "LC_ALL", "PYTHON", "PIP_", "GPG_KEY", "PYTEST_")


def _write(path: str, data: bytes, mode: int) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(data)
    os.chmod(path, mode)


def _private_pem(key: Ed25519PrivateKey) -> bytes:
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())


def _public_pem(key) -> bytes:
    return key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)


class KeyVolume:
    """A key folder of one cell: own/ of session-service and public/, as keys-init writes them."""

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
        _write(os.path.join(folder, "public", "keys.json"), json.dumps({"cell": cell, "keys": index}).encode(), 0o444)
        _write(os.path.join(folder, "own", "assertion.key"), _private_pem(self.assertion_keys["session-service"]), 0o400)
        _write(os.path.join(folder, "own", "session.key"), _private_pem(self.session_key), 0o400)

    def assertion(self, identity: str, method: str, path: str, *, audience: str = "session-service",
                  cell: str | None = None) -> str:
        """A fresh assertion of `identity`. `cell`: sign as a service of that cell (another
        cell's key, which this cell does not hold)."""
        signer = AssertionSigner(identity, cell or self.cell, self.assertion_keys[identity])
        return signer.make(audience, method, path)

    def keyset(self) -> KeySet:
        return KeySet.load(self.folder, cell=self.cell)


class FakeKeycloak:
    """The realm's signing key: mints Keycloak tokens and hands out the JWKS."""

    def __init__(self):
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.kid = "test-realm-key"
        self.up = True
        self.fetches = 0

    def jwks(self) -> dict:
        public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key()))
        public.update({"kid": self.kid, "use": "sig", "alg": "RS256"})
        return {"keys": [public]}

    async def source(self) -> dict:
        self.fetches += 1
        if not self.up:
            raise OSError("keycloak cannot be reached")
        return self.jwks()

    def token(self, person: str = "ria.one", *, key=None, groups: list[str] | None = None, **changes) -> str:
        """An exchanged token of a person for the EU platform (tokens.md, 2.3). `changes`
        replace claims; a value of ... removes the claim."""
        now = int(clock.now().timestamp())
        claims = {
            "iss": ISSUER, "aud": "ifp-platform-eu", "azp": "ifp-portal-eu", "sub": SUBS[person],
            "preferred_username": person, "name": DISPLAY[person], "auth_time": now - 120, "iat": now - 5,
            "exp": now + 295, "typ": "Bearer", "ifp_groups": list(PERSONS[person] if groups is None else groups),
        }
        claims.update(changes)
        claims = {name: value for name, value in claims.items() if value is not ...}
        return jwt.encode(claims, key or self.key, algorithm="RS256", headers={"kid": self.kid})


class FakeAudit:
    """Stands in for ifp_common.audit.AuditClient. Every event is built with the shared
    library's build_event, so an event the real client would refuse is refused here too.
    `fail` makes every event fail; `fail_types` only those types."""

    def __init__(self):
        self.events: list[dict] = []
        self.fail = False
        self.fail_types: set[str] = set()
        self.closed = False

    async def event(self, event_type: str, **kw) -> str:
        body = build_event(event_type, **kw)  # ValueError on a field or id the real client refuses
        if self.fail or event_type in self.fail_types:
            raise IfpError(503, "audit_unavailable", "The audit trail cannot be written, so nothing may be done.")
        event_id = "evt_" + secrets.token_hex(16)
        self.events.append(dict(body, event_id=event_id))
        return event_id

    async def release_loaded(self, release: dict) -> str:
        return await self.event("release.loaded", fields={
            name: release[name] for name in ("release", "ontology_version", "compiler_version", "parts",
                                             "contract_versions")})

    async def aclose(self) -> None:
        self.closed = True

    def of_type(self, event_type: str) -> list[dict]:
        return [event for event in self.events if event["event_type"] == event_type]


class FakeOpa:
    """A policy engine that says yes, says no, says nothing, errs, or cannot be reached."""

    def __init__(self, mode: str = "allow"):
        self.mode = mode
        self.inputs: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.mode == "down":
            raise httpx.ConnectError("opa is stopped")
        if request.method == "GET":
            return httpx.Response(200, json={})
        self.inputs.append(json.loads(request.content)["input"])
        if self.mode == "allow":
            return httpx.Response(200, json={"decision_id": "7a0b9c3e-1111-4222-8333-944455556666",
                                             "result": {"allow": True, "deny": []}})
        if self.mode == "deny":
            return httpx.Response(200, json={"result": {"allow": False, "deny": ["wall_not_entitled"]}})
        if self.mode == "nothing":
            return httpx.Response(200, json={})
        if self.mode == "not_true":
            return httpx.Response(200, json={"result": {"allow": "true", "deny": []}})
        if self.mode == "error":
            return httpx.Response(500, json={"code": "internal_error"})
        raise AssertionError(self.mode)

    def engine(self):
        from app.opa import PolicyEngine

        return PolicyEngine("http://opa-eu:8181", transport=httpx.MockTransport(self.handler))


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture(scope="session")
def real_opa():
    """The platform's opa with the generated bundle, as opa-<cell> runs it, on the loopback."""
    binary = shutil.which("opa")
    if binary is None:
        pytest.fail("the opa binary is not in this image (the test stage copies it from openpolicyagent/opa)")
    port = _free_port()
    process = subprocess.Popen(
        [binary, "run", "--server", "--addr", f"127.0.0.1:{port}", "--bundle", "/opt/opa/bundle",
         "--authorization=basic", "--set", "decision_logs.console=false"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 30
    while True:
        try:
            if httpx.get(url + "/health", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            pass
        if time.monotonic() > deadline or process.poll() is not None:
            process.kill()
            pytest.fail("opa did not start")
        time.sleep(0.1)
    yield url
    process.terminate()
    process.wait(10)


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
def realm() -> FakeKeycloak:
    return FakeKeycloak()


@pytest.fixture
def policy():
    from app.policydata import load_policy

    return load_policy("eu")


@pytest.fixture
def parts(keys, realm, policy, real_opa):
    """The parts of an application: a namespace with runtime, audit, store, keys, realm."""
    from types import SimpleNamespace

    from ifp_common.keycloak import KeycloakVerifier

    from app.api import Runtime
    from app.config import load_settings
    from app.opa import PolicyEngine
    from memstore import MemoryStore

    settings = load_settings()
    audit, store = FakeAudit(), MemoryStore()
    runtime = Runtime(
        settings=settings, policy=policy, store=store, audit=audit, opa=PolicyEngine(real_opa),
        keycloak=KeycloakVerifier(ISSUER, realm.source, "ifp-platform-eu",
                                  ["ifp-portal-eu"] + policy.system_clients()),
        keyset=keys.keyset(),
    )
    return SimpleNamespace(runtime=runtime, audit=audit, store=store, keys=keys, realm=realm, policy=policy)


class Call:
    """Calls the application in the name of a service: every request carries a fresh assertion."""

    def __init__(self, client, parts):
        self.client = client
        self.parts = parts

    def __call__(self, identity: str | None, method: str, path: str, *, json=None, bearer: str | None = None,
                 headers: dict | None = None, params=None):
        all_headers = dict(headers or {})
        if identity is not None:
            all_headers["X-IFP-Assertion"] = self.parts.keys.assertion(identity, method, path.split("?")[0])
        if bearer is not None:
            all_headers["Authorization"] = "Bearer " + bearer
        return self.client.request(method, path, json=json, headers=all_headers, params=params)


@pytest.fixture
def call(parts):
    """call("ask-service", "POST", "/v1/sessions", json=..., bearer=...) against the application."""
    from fastapi.testclient import TestClient

    from app.api import create_session_app

    app = create_session_app(parts.runtime, start_tasks=False)
    with TestClient(app) as client:
        yield Call(client, parts)


def error_code(response) -> str | None:
    """The code of a standard error body; None for a success."""
    if response.status_code < 400:
        return None
    body = response.json()
    assert set(body) == {"error"} and set(body["error"]) == {"code", "message", "audit_ref"}, body
    return body["error"]["code"]


def run_ids() -> dict:
    """The four ids of one turn, as ask-service makes them."""
    return {
        "conversation_id": "cnv_" + secrets.token_hex(16),
        "turn_id": "trn_" + secrets.token_hex(16),
        "run_id": "run_" + secrets.token_hex(16),
        "question_hash": jwt.utils.base64url_encode(secrets.token_bytes(32)).decode(),
    }


def session_body(context_id: str = "eu-m001", agent: str = "risk", **changes) -> dict:
    body = {"context_id": context_id, "agent": agent, "time_pair": {"mode": "latest"}, **run_ids()}
    body.update(changes)
    return {name: value for name, value in body.items() if value is not ...}


def decode(token: str) -> tuple[dict, dict]:
    """Header and claims of a token, not verified (the tests verify with the shared library)."""
    return jwt.get_unverified_header(token), jwt.decode(token, options={"verify_signature": False})


def arun(coro):
    return asyncio.run(coro)
