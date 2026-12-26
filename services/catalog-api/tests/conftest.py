"""Shared fixtures of the unit tests (level L1: no database, no network).

The application is built from its parts (app.api.create_catalog_app) with:
- a key folder as keys-init writes it, made new for every test, with an assertion key pair for
  every identity of the platform and the session key of session-service;
- the in-memory store of tests/memstore.py in place of the database;
- an audit stand-in that records the events and can be told to fail.

Session tokens are signed here with PyJWT and the cell's session key, exactly in the form of
tokens.md, 3.1, so that a token the shared library would refuse to sign can be made too.
"""

from __future__ import annotations

import json
import os
import secrets
import sys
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
sys.path.insert(0, HERE)  # demo.py and memstore.py

import demo  # noqa: E402
from memstore import MemoryStore  # noqa: E402

RELEASE = "/app/generated/release.json"

ENV = {
    "IFP_CELL": "eu",
    "IFP_REGION": "EU",
    "IFP_SERVICE": "catalog-api",
    "PLATFORM_DB_HOST": "platform-db-eu",
    "DB_NAME": "catalog",
    "IFP_PW_CATALOG_OWNER": "demo-eu-catalog-owner",
    "IFP_PW_CATALOG_APP": "demo-eu-catalog-app",
    "AUDIT_URL": "http://audit-service-eu:8000",
}

# Every identity that has a key in the platform (tokens.md, 1.3).
IDENTITIES = (
    "portal", "ask-service", "session-service", "registry-api", "catalog-api", "query-api", "steward-query",
    "systems-query", "xregion-query", "llm-gateway", "oversight-service", "audit-service", "projection-builder",
    "ingest-batch", "tick-ingest", "first-builds", "xregion-broker", "sys-sample-dashboard", "wall-tests",
    "agent-research-public", "agent-research-rl01", "agent-risk-m001", "agent-risk-m002", "agent-client-m001",
    "agent-client-m002", "agent-trading-m001", "agent-ops-public",
)

# The wall scopes of the EU cell (generated/policy/data.json).
WALLS_OF_SCOPE = {"eu-public": [], "eu-m001": ["M-EU-001"], "eu-m002": ["M-EU-002"], "eu-rl01": ["RL-EU-01"],
                  "eu-all": []}
AGENT_SESSION_AUD = ["query-api", "llm-gateway", "graph-slot", "catalog-api", "audit-service"]
STEWARD_SESSION_AUD = ["steward-query", "neo4j-steward", "catalog-api", "audit-service"]
SYSTEM_SESSION_AUD = ["systems-query", "graph-slot", "catalog-api", "audit-service"]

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
    """A key folder of one cell: own/ of catalog-api and public/, as keys-init writes them."""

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
        _write(os.path.join(folder, "own", "assertion.key"), _private_pem(self.assertion_keys["catalog-api"]), 0o400)

    def assertion(self, identity: str, method: str, path: str, *, audience: str = "catalog-api",
                  cell: str | None = None) -> str:
        return AssertionSigner(identity, cell or self.cell, self.assertion_keys[identity]).make(audience, method, path)


def session_claims(scope: str = "eu-m001", *, kind: str = "agent", holder: str | None = None,
                   aud: list[str] | None = None, cell: str = "eu", lifetime: int = 600, age: int = 0) -> dict:
    """The claims of a session token of tokens.md, 3.1, in one scope of the EU cell."""
    at = int(time.time()) - age
    sid = "ses_" + secrets.token_hex(16)
    all_walls = scope == f"{cell}-all"
    claims = {
        "iss": "session-service", "cell": cell, "region": cell.upper(), "sid": sid, "jti": sid, "kind": kind,
        "sub": "person:7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10", "sub_type": "person", "roles": ["risk-analyst"],
        "agent": "risk", "projection": "risk", "contract": "risk", "holder": holder,
        "wall_scope": scope, "walls": list(WALLS_OF_SCOPE.get(scope, [])), "all_walls": all_walls,
        "purpose": "risk_oversight", "run": None, "cnv": None, "trn": None, "qh": None, "tp": {"mode": "latest"},
        "flags": {"steward": False, "oversight": False, "aggregate_only": False, "all_walls_basis": None,
                  "approval_id": None, "all_walls_exp": None},
        "pdi": "d5b7c9e1-2f4a-4c6e-8b0d-1f3a5c7e9b2d", "iat": at, "nbf": at, "exp": at + lifetime,
        "aud": aud or AGENT_SESSION_AUD,
    }
    if kind == "agent":
        claims["holder"] = holder or "agent-risk-m001"
    elif kind == "steward":
        claims.update(roles=["data-steward"], agent=None, projection=None, contract="steward", purpose="stewardship",
                      aud=aud or STEWARD_SESSION_AUD)
        claims["flags"]["steward"] = True
        if all_walls:
            claims["roles"] = ["compliance-officer"]
            claims["purpose"] = "compliance_oversight"
            claims["flags"].update(oversight=True, all_walls_basis="approval",
                                   approval_id="apr_" + secrets.token_hex(16), all_walls_exp=at + lifetime + 600)
    elif kind == "system":
        claims.update(sub="system:sys-sample-dashboard", sub_type="system", roles=[], agent=None, projection="risk",
                      contract="sys-sample-dashboard", holder=holder or "sys-sample-dashboard",
                      purpose="system_integration", aud=aud or SYSTEM_SESSION_AUD)
    return claims


class FakeAudit:
    """Stands in for ifp_common.audit.AuditClient: records events; fails when told to."""

    def __init__(self):
        self.events: list[dict] = []
        self.fail = False
        self.closed = False

    async def event_receipt(self, event_type: str, **kw):
        if self.fail:
            raise IfpError(503, "audit_unavailable", "The audit trail cannot be written, so nothing may be done.")
        event_id = "evt_" + secrets.token_hex(16)
        self.events.append({"event_type": event_type, "event_id": event_id, **kw})
        return types.SimpleNamespace(event_id=event_id)

    async def event(self, event_type: str, **kw) -> str:
        return (await self.event_receipt(event_type, **kw)).event_id

    async def release_loaded(self, release: dict) -> str:
        return await self.event("release.loaded", fields={"release": release["release"]})

    async def aclose(self) -> None:
        self.closed = True

    def of_type(self, event_type: str) -> list[dict]:
        return [event for event in self.events if event["event_type"] == event_type]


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
def parts(keys):
    """The parts of an application: (runtime, audit, store, keys)."""
    from app.api import Runtime
    from app.config import load_settings

    audit, store = FakeAudit(), MemoryStore()
    runtime = Runtime(settings=load_settings(), store=store, audit=audit, released=True, release_path=RELEASE)
    return runtime, audit, store, keys


class Client:
    """Calls the application in the name of a service: every request carries a fresh assertion,
    and a session token when one is given."""

    def __init__(self, client, keys: KeyVolume):
        self.client = client
        self.keys = keys

    def token(self, scope: str = "eu-m001", *, key: Ed25519PrivateKey | None = None, kid: str | None = None,
              **kw) -> str:
        claims = session_claims(scope, **kw)
        return jwt.encode(claims, key or self.keys.session_key, algorithm="EdDSA",
                          headers={"typ": "ifp-session+jwt", "kid": kid or f"{claims['cell']}.session-service.session"})

    def request(self, identity: str | None, method: str, path: str, *, params=None, json=None, session=None,
                headers=None):
        all_headers = dict(headers or {})
        if identity is not None:
            all_headers["X-IFP-Assertion"] = self.keys.assertion(identity, method, path)
        if session is not None:
            all_headers["Authorization"] = "Bearer " + session
        return self.client.request(method, path, params=params, json=json, headers=all_headers)

    # ---- in the name of the usual callers

    def ingest(self, method: str, path: str, json=None, **kw):
        return self.request("ingest-batch", method, path, json=json, **kw)

    def read(self, path: str, scope: str = "eu-m001", *, identity: str = "query-api", params=None, **claims):
        if identity == "oversight-service":
            claims.setdefault("kind", "steward")
        return self.request(identity, "GET", path, params=params, session=self.token(scope, **claims))

    def steward(self, path: str, scope: str = "eu-all", params=None):
        return self.read(path, scope, identity="oversight-service", params=params)

    # ---- the demo catalog

    def load_lists(self) -> None:
        assert self.ingest("PUT", "/v1/owners", demo.owners_body()).status_code == 200
        assert self.ingest("PUT", "/v1/glossary", demo.glossary_body()).status_code == 200

    def register_demo(self) -> list[str]:
        self.load_lists()
        names = []
        for pid, body in demo.in_lineage_order():
            answer = self.ingest("PUT", f"/v1/products/{pid}", body)
            assert answer.status_code in (200, 201), (pid, answer.text)
            names.append(pid)
        return names


@pytest.fixture
def app_parts(parts):
    from app.api import create_catalog_app

    runtime, _, _, keys = parts
    return create_catalog_app(runtime, keyset=KeySet.load(keys.folder, cell="eu"), start_release_task=False)


@pytest.fixture
def call(parts, app_parts):
    """call.request("ingest-batch", "PUT", "/v1/owners", json=...) against the application."""
    from fastapi.testclient import TestClient

    _, _, _, keys = parts
    with TestClient(app_parts) as client:
        yield Client(client, keys)


@pytest.fixture
def loaded(call):
    """The application with the 21 demo products, the owners and the glossary registered."""
    call.register_demo()
    return call


def error_code(response) -> str | None:
    """The code of a standard error body; None for a success. A refusal carries nothing else."""
    if response.status_code < 400:
        return None
    body = response.json()
    assert set(body) == {"error"} and set(body["error"]) == {"code", "message", "audit_ref"}, body
    return body["error"]["code"]


def ingest_event(product: str, *, run_id: str | None = None, event_type: str = "COMPLETE",
                 event_time: str = "2026-12-21T08:12:44Z", inputs=None, outputs=None, job: str | None = None,
                 facets: dict | None = None) -> dict:
    """An OpenLineage run event as ingest-batch posts it (api/catalog-api.md, 5.3)."""
    import uuid

    return {
        "eventType": event_type, "eventTime": event_time,
        "run": {"runId": run_id or str(uuid.uuid4()), "facets": facets or {}},
        "job": {"namespace": "ifp.eu", "name": job or f"ingest.{product}"},
        "inputs": inputs if inputs is not None else [{"namespace": "ifp.eu", "name": f"landing:{product}/rows.jsonl"}],
        "outputs": outputs if outputs is not None else [{"namespace": "ifp.eu", "name": f"product:{product}"}],
        "producer": "https://ifp.example/services/ingest-batch",
        "schemaURL": "https://openlineage.io/spec/2-0-2/OpenLineage.json#/$defs/RunEvent",
    }


def build_event(projection: str, scope: str, sources: list[str], *, walls: list[str] | None = None,
                run_id: str | None = None, event_time: str = "2026-12-21T08:40:58Z") -> dict:
    """An OpenLineage run event of a build, as projection-builder posts it."""
    return ingest_event(
        "x", run_id=run_id, event_time=event_time, job=f"build.{projection}.{scope}",
        inputs=[{"namespace": "ifp.eu", "name": f"product:{name}"} for name in sources],
        outputs=[{"namespace": "ifp.eu", "name": f"build:{projection}/{scope}"}],
        facets={"ifp_walls": {"walls": walls or []}},
    )
