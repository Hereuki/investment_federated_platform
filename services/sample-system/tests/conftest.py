"""Shared fixtures: the environment this image gets from Compose, its key folder, and a fake door.

The values are those of docs/contracts/topology.yaml (sample-system-<cell>, cell eu). The key
folder is made new for every test as keys-init makes it: own/assertion.key of
sys-sample-dashboard and public/keys.json with its public half.

FakeDoor stands in for api-door-eu and the three services behind it (Keycloak's token path,
session-service, systems-query). It is at least as strict as they are on what the sample
system sends: Basic client credentials and the exact form body; a fresh assertion of
sys-sample-dashboard on every call, addressed to the forwarded service, with the method and
the path that service sees (one use); the Keycloak token on the session call and the session
token on the operations; the exact bodies. Envelopes are signed with a test envelope key of
systems-query.
"""

from __future__ import annotations

import base64
import importlib
import json
import os
import secrets
import sys
import urllib.parse

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ifp_common.assertion import ReplayCache, verify_assertion
from ifp_common.envelope import canonical_json
from ifp_common.errors import IfpError
from ifp_common.keys import KeySet

ENV = {
    "IFP_CELL": "eu",
    "IFP_REGION": "EU",
    "IFP_SERVICE": "sys-sample-dashboard",
    "DOOR_URL": "http://api-door-eu:8090",
    "SYSTEM_CLIENT_ID": "sys-sample-dashboard",
    "SYSTEM_CLIENT_SECRET": "demo-sample-dashboard-secret",
    "SAMPLE_INTERVAL_SECONDS": "60",
}

# Variables Python and pytest need themselves; everything else is removed before a test.
_KEEP = ("PATH", "HOME", "LANG", "LC_ALL", "PYTHON", "PIP_", "GPG_KEY", "PYTEST_")

IDENTITY = "sys-sample-dashboard"
CONTRACT = "sys-sample-dashboard"


def _write(path: str, data: bytes, mode: int) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(data)
    os.chmod(path, mode)


def _pem_private(key: Ed25519PrivateKey) -> bytes:
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())


def _pem_public(key: Ed25519PrivateKey) -> bytes:
    return key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)


def make_key_folder(folder: str, cell: str = "eu") -> Ed25519PrivateKey:
    """own/assertion.key of the sample system and public/keys.json, as keys-init writes them."""
    key = Ed25519PrivateKey.generate()
    _write(os.path.join(folder, "public", "assertion", f"{IDENTITY}.pub"), _pem_public(key), 0o444)
    index = {"cell": cell, "keys": [{"kid": f"{cell}.{IDENTITY}.assertion", "use": "assertion",
                                     "identity": IDENTITY, "file": f"assertion/{IDENTITY}.pub"}]}
    _write(os.path.join(folder, "public", "keys.json"), json.dumps(index).encode(), 0o444)
    _write(os.path.join(folder, "own", "assertion.key"), _pem_private(key), 0o400)
    return key


@pytest.fixture
def key_folder(tmp_path) -> str:
    folder = str(tmp_path / "keys")
    make_key_folder(folder)
    return folder


@pytest.fixture
def env(monkeypatch, key_folder):
    """Exactly the environment above, and nothing else of ours; IFP_KEYS_DIR is this test's folder."""
    for name in list(os.environ):
        if not name.startswith(_KEEP):
            monkeypatch.delenv(name)
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("IFP_KEYS_DIR", key_folder)
    import ifp_common.logging as ifp_logging

    monkeypatch.setattr(ifp_logging, "_threshold", None)
    return dict(ENV, IFP_KEYS_DIR=key_folder)


def fresh_app_modules() -> None:
    for name in [name for name in sys.modules if name == "app" or name.startswith("app.")]:
        del sys.modules[name]


@pytest.fixture
def client(env):
    """The application as app.main builds it (the loop runs, against an address nobody answers)."""
    from fastapi.testclient import TestClient

    fresh_app_modules()
    main = importlib.import_module("app.main")
    with TestClient(main.app) as test_client:
        yield test_client


def error(status: int, code: str) -> httpx.Response:
    return httpx.Response(status, json={"error": {"code": code, "message": "x", "audit_ref": None}})


class FakeDoor:
    """api-door-eu and the three services behind it, as strict as they are (module docstring)."""

    KEYCLOAK_TOKEN = "kc." + secrets.token_hex(8)

    def __init__(self, key_folder: str, cell: str = "eu"):
        self.keyset = KeySet.load(key_folder, cell=cell)
        self.cell = cell
        self.replay = ReplayCache()
        self.envelope_key = Ed25519PrivateKey.generate()
        self.calls: list[dict] = []
        self.down = False
        self.answer: dict[str, httpx.Response] = {}  # path at the door -> forced answer
        self.session_token = "st." + secrets.token_hex(8)
        self.sid = "ses_" + secrets.token_hex(16)
        self.scope = f"{cell}-public"
        self.tamper = False
        self.facts = {"funds_by_domicile": [("FND-EU-0001", "Atlas Europe Equity Fund"),
                                            ("FND-EU-0002", "Borealis Euro Bond Fund")],
                      "fund_regulation": [("FND-EU-0001", "Atlas Europe Equity Fund")]}

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)

    def _caller(self, request: httpx.Request, audience: str, path: str) -> str:
        caller = verify_assertion(request.headers.get("X-IFP-Assertion"), request.method, path, self.keyset,
                                  audience=audience, cell=self.cell, replay=self.replay)
        self.calls[-1]["jti"] = caller.jti
        self.calls[-1]["audience"] = audience
        self.calls[-1]["pth"] = path
        return caller.identity

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("the door is stopped")
        assert request.url.host == "api-door-eu" and request.url.port == 8090, request.url
        path = request.url.path
        self.calls.append({"method": request.method, "path": path})
        if path in self.answer:
            return self.answer[path]
        try:
            if path == "/realms/ifp/protocol/openid-connect/token":
                return self.token(request)
            if path == "/session/v1/system-sessions":
                return self.session(request)
            if path == "/v1/keys/envelope":
                assert request.method == "GET"
                assert self._caller(request, "systems-query", path) == IDENTITY
                pem = self.envelope_key.public_key().public_bytes(
                    serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
                return httpx.Response(200, json={"kid": f"{self.cell}.systems-query.envelope", "alg": "EdDSA",
                                                 "public_key_pem": pem})
            if path.startswith(f"/v1/{CONTRACT}/"):
                return self.operation(request, path.rsplit("/", 1)[1])
        except IfpError as refused:
            return error(refused.status, refused.code)
        return httpx.Response(404)

    def token(self, request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert "X-IFP-Assertion" not in request.headers
        basic = base64.b64encode(b"sys-sample-dashboard:demo-sample-dashboard-secret").decode()
        if request.headers.get("Authorization") != f"Basic {basic}":
            return httpx.Response(401, json={"error": "unauthorized_client", "error_description": "x"})
        assert request.headers["Content-Type"] == "application/x-www-form-urlencoded"
        assert urllib.parse.parse_qs(request.content.decode()) == {"grant_type": ["client_credentials"],
                                                                     "scope": ["openid"]}
        return httpx.Response(200, json={"access_token": self.KEYCLOAK_TOKEN, "token_type": "Bearer",
                                         "expires_in": 300})

    def session(self, request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        # pth is the path session-service sees: the door removed /session.
        assert self._caller(request, "session-service", "/v1/system-sessions") == IDENTITY
        assert request.headers["Authorization"] == f"Bearer {self.KEYCLOAK_TOKEN}"
        assert json.loads(request.content) == {}
        return httpx.Response(201, json={"session_token": self.session_token, "session": {
            "sid": self.sid, "kind": "system", "sub": "system:sample-dashboard", "wall_scope": self.scope,
            "walls": [] if self.scope.endswith("-public") else ["M-EU-001"], "holder": IDENTITY,
            "contract": CONTRACT}, "audit_ref": "evt_" + secrets.token_hex(16)})

    def operation(self, request: httpx.Request, name: str) -> httpx.Response:
        assert request.method == "POST"
        assert self._caller(request, "systems-query", request.url.path) == IDENTITY
        assert request.headers["Authorization"] == f"Bearer {self.session_token}"
        body = json.loads(request.content)
        expected = {"funds_by_domicile": {"jurisdiction": "JUR-LU"}, "fund_regulation": {"fund": "FND-EU-0001"}}
        assert body == expected[name], body
        envelope_id = "env_" + secrets.token_hex(16)
        facts = [{"fact_id": f"{envelope_id}:{n}", "statement": f"{label} ...",
                  "subject": {"class": "ifp:Fund", "id": fund, "label": label}, "values": {}, "provenance": {},
                  "live": False} for n, (fund, label) in enumerate(self.facts[name], start=1)]
        envelope_body = {"envelope_id": envelope_id, "kind": "graph", "cell": self.cell, "region": "EU",
                         "signer": "systems-query", "session_id": self.sid, "run_id": None,
                         "operation": {"contract": CONTRACT, "name": name, "surface": "rest"},
                         "build": {"build_id": "b_" + "5" * 32, "projection": "ops", "wall_scope": self.scope},
                         "facts": facts}
        signature = self.envelope_key.sign(canonical_json(envelope_body))
        if self.tamper:
            envelope_body["facts"] = envelope_body["facts"][:1]
        return httpx.Response(200, json={"body": envelope_body, "sig": {
            "alg": "EdDSA", "kid": f"{self.cell}.systems-query.envelope",
            "value": base64.urlsafe_b64encode(signature).decode().rstrip("=")}})


@pytest.fixture
def door(key_folder) -> FakeDoor:
    return FakeDoor(key_folder)


@pytest.fixture
def system(env, door):
    """The sample system's Door, with the fake door as its only network."""
    from ifp_common.assertion import AssertionSigner

    fresh_app_modules()
    from app.door import Door

    return Door(door_url=env["DOOR_URL"], cell="eu", client_id=env["SYSTEM_CLIENT_ID"],
                client_secret=env["SYSTEM_CLIENT_SECRET"], signer=AssertionSigner.from_env(env["IFP_KEYS_DIR"]),
                transport=door.transport())
