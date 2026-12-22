"""Shared fixtures: the environment this image gets from Compose, a keys folder in the
layout keys-init writes (public part only: this service verifies and never signs), and
signers for the callers the tests play.

The values are those of docs/contracts/topology.yaml (audit-anchor-<cell>, cell eu).
"""

import importlib
import json
import os
import sys

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

# Variables Python and pytest need themselves; everything else is removed before a test.
_KEEP = ("PATH", "HOME", "LANG", "LC_ALL", "PYTHON", "PIP_", "GPG_KEY", "PYTEST_")

IDENTITIES = ("audit-service", "ask-service")


def write_public_keys(folder, cell, identities):
    """<folder>/public/keys.json and assertion/<identity>.pub; returns identity -> private key."""
    public = os.path.join(folder, "public")
    os.makedirs(os.path.join(public, "assertion"))
    private, entries = {}, []
    for identity in identities:
        key = Ed25519PrivateKey.generate()
        private[identity] = key
        path = os.path.join(public, "assertion", identity + ".pub")
        with open(path, "wb") as handle:
            handle.write(key.public_key().public_bytes(
                serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
        os.chmod(path, 0o444)
        entries.append({"kid": f"{cell}.{identity}.assertion", "use": "assertion", "identity": identity,
                        "file": f"assertion/{identity}.pub"})
    index = os.path.join(public, "keys.json")
    with open(index, "w", encoding="utf-8") as handle:
        json.dump({"cell": cell, "keys": sorted(entries, key=lambda entry: entry["kid"])}, handle)
    os.chmod(index, 0o444)
    return private


@pytest.fixture
def env(monkeypatch, tmp_path):
    """Exactly the environment of the topology, with the keys folder and the anchor file in
    a temporary folder."""
    for name in list(os.environ):
        if not name.startswith(_KEEP):
            monkeypatch.delenv(name)
    values = {
        "IFP_CELL": "eu",
        "IFP_REGION": "EU",
        "IFP_SERVICE": "audit-anchor",
        "IFP_KEYS_DIR": str(tmp_path / "keys"),
        "ANCHOR_FILE": str(tmp_path / "anchor" / "anchor.log"),
    }
    os.makedirs(tmp_path / "anchor")
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    return values


@pytest.fixture
def private_keys(env):
    return write_public_keys(env["IFP_KEYS_DIR"], "eu", IDENTITIES)


@pytest.fixture
def client(env, private_keys):
    """The application, started with the environment above."""
    from fastapi.testclient import TestClient

    for name in [name for name in sys.modules if name == "app" or name.startswith("app.")]:
        del sys.modules[name]
    main = importlib.import_module("app.main")
    with TestClient(main.app) as test_client:
        yield test_client


class Caller:
    """Plays a calling service: signs a fresh assertion for every request."""

    def __init__(self, client, private_keys, identity="audit-service", cell="eu"):
        from ifp_common.assertion import AssertionSigner

        self.client = client
        self.signer = AssertionSigner(identity, cell, private_keys[identity])

    def assertion(self, method, path, audience="audit-anchor"):
        return self.signer.make(audience, method, path)

    def post(self, body, **kw):
        headers = {"X-IFP-Assertion": self.assertion("POST", "/v1/anchors")}
        if isinstance(body, (bytes, str)):
            return self.client.post("/v1/anchors", content=body, headers=headers, **kw)
        return self.client.post("/v1/anchors", json=body, headers=headers, **kw)

    def get(self, params=None):
        headers = {"X-IFP-Assertion": self.assertion("GET", "/v1/anchors")}
        return self.client.get("/v1/anchors", params=params or {}, headers=headers)


@pytest.fixture
def audit(client, private_keys):
    return Caller(client, private_keys, "audit-service")


@pytest.fixture
def stranger(client, private_keys):
    return Caller(client, private_keys, "ask-service")
