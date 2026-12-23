"""Shared fixtures of the unit tests (level L1: no network, no database).

The application is built from its parts (app.api.create_ask_app) with:
- a key folder as keys-init writes it, made new for every test run: an assertion key for every
  identity the tests use, the session key of session-service, the envelope key of query-api,
  and the own folder of ask-service (assertion.key, question-hash.key);
- the generated files of the image (/app/generated);
- every callee as a stand-in (tests/neighbours.py) behind httpx.MockTransport: the same code
  ask-service uses for real calls, assertions and all;
- the database as a stand-in with the same methods and rules (tests/memstore.py).
"""

from __future__ import annotations

import base64
import importlib
import json
import os
import secrets
import sys
import time

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ifp_common.assertion import AssertionSigner  # noqa: E402
from ifp_common.keys import KeySet  # noqa: E402

import neighbours  # noqa: E402
from memstore import MemStore  # noqa: E402

GENERATED = "/app/generated"
ENV = {
    "IFP_CELL": "eu",
    "IFP_REGION": "EU",
    "IFP_SERVICE": "ask-service",
    "PLATFORM_DB_HOST": "platform-db-eu",
    "DB_NAME": "ask",
    "IFP_PW_ASK_OWNER": "demo-eu-ask-owner",
    "IFP_PW_ASK_APP": "demo-eu-ask-app",
    "KEYCLOAK_ISSUER": "http://localhost:8082/realms/ifp",
    "PLATFORM_AUDIENCE": "ifp-platform-eu",
    "SESSION_URL": "http://session-service-eu:8000",
    "REGISTRY_URL": "http://registry-api-eu:8000",
    "QUERY_URL": "http://query-api-eu:8000",
    "LLM_GATEWAY_URL": "http://llm-gateway-eu:8000",
    "AUDIT_URL": "http://audit-service-eu:8000",
    "OVERSIGHT_URL": "http://oversight-service-eu:8000",
    "EMBEDDING_URL": "http://embedding-eu:8000",
    "AGENT_URL_TEMPLATE": "http://agent-{agent}-{scope}-eu:8000",
    "XREGION_URL": "http://xregion-broker:8000",
}
REQUIRED = ["IFP_CELL", "IFP_REGION", "IFP_SERVICE", "PLATFORM_DB_HOST", "IFP_PW_ASK_OWNER", "IFP_PW_ASK_APP",
            "KEYCLOAK_ISSUER", "PLATFORM_AUDIENCE", "SESSION_URL", "REGISTRY_URL", "QUERY_URL", "LLM_GATEWAY_URL",
            "AUDIT_URL", "OVERSIGHT_URL", "EMBEDDING_URL", "AGENT_URL_TEMPLATE", "XREGION_URL"]
IDENTITIES = ("portal", "ask-service", "session-service", "query-api", "llm-gateway", "audit-service",
              "oversight-service", "registry-api", "agent-risk-m001", "agent-risk-m002", "agent-client-m001",
              "agent-trading-m001", "agent-research-public", "agent-ops-public", "wall-tests")
_KEEP = ("PATH", "HOME", "LANG", "LC_ALL", "PYTHON", "PIP_", "GPG_KEY", "PYTEST_")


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
    """A key folder of cell eu: own/ of ask-service and public/, as keys-init writes them."""

    def __init__(self, folder: str):
        self.folder = folder
        self.assertion_keys = {identity: Ed25519PrivateKey.generate() for identity in IDENTITIES}
        self.session_key = Ed25519PrivateKey.generate()
        self.envelope_key = Ed25519PrivateKey.generate()
        self.question_key = secrets.token_bytes(32)
        self.realm_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        index = []
        for identity, key in self.assertion_keys.items():
            _write(os.path.join(folder, "public", "assertion", f"{identity}.pub"), _public_pem(key), 0o444)
            index.append({"kid": f"eu.{identity}.assertion", "use": "assertion", "identity": identity,
                          "file": f"assertion/{identity}.pub"})
        _write(os.path.join(folder, "public", "session", "session-service.pub"), _public_pem(self.session_key), 0o444)
        index.append({"kid": "eu.session-service.session", "use": "session", "identity": "session-service",
                      "file": "session/session-service.pub"})
        _write(os.path.join(folder, "public", "envelope", "query-api.pub"), _public_pem(self.envelope_key), 0o444)
        index.append({"kid": "eu.query-api.envelope", "use": "envelope", "identity": "query-api",
                      "file": "envelope/query-api.pub"})
        _write(os.path.join(folder, "public", "keys.json"), json.dumps({"cell": "eu", "keys": index}).encode(), 0o444)
        _write(os.path.join(folder, "own", "assertion.key"), _private_pem(self.assertion_keys["ask-service"]), 0o400)
        secret = base64.urlsafe_b64encode(self.question_key).rstrip(b"=") + b"\n"
        _write(os.path.join(folder, "own", "question-hash.key"), secret, 0o400)

    def assertion(self, identity: str, method: str, path: str, *, audience: str = "ask-service") -> str:
        return AssertionSigner(identity, "eu", self.assertion_keys[identity]).make(audience, method, path)

    def keyset(self) -> KeySet:
        return KeySet.load(self.folder, cell="eu")

    def fake_keys(self) -> neighbours.FakeKeys:
        return neighbours.FakeKeys(keyset=self.keyset(), session_key=self.session_key,
                                   envelope_key=self.envelope_key, question_key=self.question_key,
                                   realm_key=self.realm_key)


@pytest.fixture(scope="session")
def volume(tmp_path_factory) -> KeyVolume:
    return KeyVolume(str(tmp_path_factory.mktemp("keys")))


@pytest.fixture
def env(monkeypatch, volume):
    """Exactly the environment of the topology, and nothing else of ours."""
    for name in list(os.environ):
        if not name.startswith(_KEEP):
            monkeypatch.delenv(name)
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("IFP_KEYS_DIR", volume.folder)
    monkeypatch.setenv("IFP_LOG_LEVEL", "debug")
    return dict(ENV)


def fresh_app_modules():
    for name in [name for name in sys.modules if name == "app" or name.startswith("app.")]:
        del sys.modules[name]


class Ask:
    """The portal's side: calls ask-service with the portal's assertion and a person's token."""

    def __init__(self, client, volume: KeyVolume, platform: neighbours.FakePlatform, rt):
        self.client = client
        self.volume = volume
        self.platform = platform
        self.rt = rt

    def headers(self, method: str, path: str, who: str | None = "rob", *, caller: str = "portal",
                token: str | None = None, extra: dict | None = None) -> dict:
        headers = {"X-IFP-Assertion": self.volume.assertion(caller, method, path)}
        if token is None and who is not None:
            token = self.platform.keycloak_token(who)
        if token is not None:
            headers["Authorization"] = "Bearer " + token
        headers.update(extra or {})
        return headers

    def call(self, method: str, path: str, who: str | None = "rob", *, body=None, params=None, **kw):
        return self.client.request(method, path, json=body, params=params,
                                   headers=self.headers(method, path, who, **kw))

    def turn(self, question: str = neighbours.SLICE_QUESTION, *, who: str = "rob", context: str = "eu-m001",
             agent: str = "automatic", conversation: str | None = None, shown=("local",), time_pair=None,
             build_if_missing=False, cross_region=None, **kw):
        body = {"question": question, "context_id": context, "conversation_id": conversation, "agent": agent,
                "time": time_pair or {"mode": "latest"}, "shown_model_routes": list(shown),
                "build_if_missing": build_if_missing, "cross_region": cross_region}
        return self.call("POST", "/v1/turns", who, body=body, **kw)

    def events_raw(self, turn_id: str, who: str = "rob", *, after=None, last_event_id=None) -> httpx.Response:
        path = f"/v1/turns/{turn_id}/events"
        extra = {"Last-Event-ID": str(last_event_id)} if last_event_id is not None else None
        params = {"after": str(after)} if after is not None else None
        return self.client.get(path, params=params, headers=self.headers("GET", path, who, extra=extra))

    def events(self, turn_id: str, who: str = "rob", **kw) -> list[tuple[int | None, str, dict]]:
        response = self.events_raw(turn_id, who, **kw)
        assert response.status_code == 200, response.text
        return parse_sse(response.text)

    def wait(self, turn_id: str, timeout: float = 20.0) -> dict:
        """Until the turn's task has ended; returns the row."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if turn_id not in self.rt.work:
                return self.client.portal.call(self.rt.store.turn, turn_id)
            time.sleep(0.02)
        raise AssertionError("the turn did not end")

    def row(self, turn_id: str) -> dict:
        return self.client.portal.call(self.rt.store.turn, turn_id)


def parse_sse(text: str) -> list[tuple[int | None, str, dict]]:
    out = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        lines = [line for line in block.split("\n") if line and not line.startswith(":")]
        fields = dict(line.split(": ", 1) for line in lines if ": " in line)
        if "event" not in fields:
            continue
        out.append((int(fields["id"]) if "id" in fields else None, fields["event"], json.loads(fields["data"])))
    return out


def build_runtime(platform: neighbours.FakePlatform, store, volume: KeyVolume):
    from ifp_common.audit import AuditClient
    from ifp_common.keycloak import KeycloakVerifier, session_service_jwks

    from app.clients import Callee, Neighbours
    from app.config import load_settings
    from app.events import EventHub
    from app.generated import Release
    from app.routing import Router
    from app.runtime import Runtime

    settings = load_settings()
    transport = httpx.MockTransport(platform.handle)
    nb = Neighbours(settings, transport=transport)
    nb.set_waits(request=0.3, background=0.3, agent_start=0.3, answer_grace=0.5)
    release = Release.load(GENERATED)
    audit_client = Callee("audit-service", settings.audit_url, timeout=10.0, transport=transport)
    return Runtime(
        settings=settings, release=release, store=store, neighbours=nb,
        audit=AuditClient(settings.audit_url, client=audit_client),
        keycloak=KeycloakVerifier(settings.keycloak_issuer, session_service_jwks(settings.session_url,
                                                                                 transport=transport),
                                  settings.platform_audience, ["ifp-portal-eu"],
                                  cache_seconds=settings.keycloak_jwks_cache_seconds),
        keyset=volume.keyset(), question_key=volume.question_key, hub=EventHub(settings.event_buffer_seconds),
        router=Router(release, settings.ifp_cell, nb.embed, settings.min_similarity()))


@pytest.fixture
def platform(volume):
    from ifp_common.walls import WallScopes

    p = neighbours.FakePlatform(volume.fake_keys(), scopes=WallScopes.load(GENERATED + "/policy/data.json"))
    p.add_build("eu-m001", "risk")
    p.add_build("eu-m002", "risk")
    return p


@pytest.fixture
def store():
    return MemStore()


@pytest.fixture
def make_ask(env, platform, store, volume, monkeypatch):
    """make_ask(**settings) -> an Ask over a running application (TestClient with lifespan)."""
    from fastapi.testclient import TestClient

    opened = []

    def make(**overrides):
        for name, value in overrides.items():
            monkeypatch.setenv(name, str(value))
        fresh_app_modules()
        api = importlib.import_module("app.api")
        rt = build_runtime(platform, store, volume)
        app = api.create_ask_app(rt)
        client = TestClient(app)
        client.__enter__()
        opened.append(client)
        return Ask(client, volume, platform, rt)

    yield make
    for client in reversed(opened):
        try:
            client.__exit__(None, None, None)
        except Exception:  # noqa: BLE001 - an app a test stopped already
            pass


@pytest.fixture
def ask(make_ask):
    return make_ask()


@pytest.fixture
def stopped(make_ask):
    """stopped(ask): stop the application of `ask` (its TestClient), as a restart does."""

    def stop(instance):
        instance.client.__exit__(None, None, None)

    return stop
