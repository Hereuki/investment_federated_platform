"""Shared fixtures of the ifp_common unit tests."""

import datetime
import json
import os

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import ifp_common.logging as ifp_logging
from ifp_common import clock

COMMON_ENV = {
    "IFP_CELL": "eu",
    "IFP_REGION": "EU",
    "IFP_SERVICE": "unit-test",
}

# The moment most token tests happen at (the example time of tokens.md).
NOW = datetime.datetime(2026, 12, 21, 9, 15, 0, tzinfo=datetime.timezone.utc)
T0 = int(NOW.timestamp())


def at(seconds: int) -> datetime.datetime:
    """NOW plus a number of seconds."""
    return NOW + datetime.timedelta(seconds=seconds)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """Every test starts from the three common variables and nothing else of ours."""
    for name in list(os.environ):
        if name.startswith("IFP_"):
            monkeypatch.delenv(name)
    for name, value in COMMON_ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(ifp_logging, "_threshold", None)  # as if setup_logging() never ran
    yield
    clock.unfreeze()


@pytest.fixture
def log_lines(capsys):
    """Returns a function that gives the JSON log lines written to stdout so far."""

    def read() -> list[dict]:
        out = capsys.readouterr().out
        return [json.loads(line) for line in out.splitlines() if line.strip()]

    return read


@pytest.fixture
def frozen_now():
    """The clock stands at NOW for the test."""
    clock.freeze(NOW)
    yield NOW
    clock.unfreeze()


# ------------------------------------------------------------------ a key volume, as keys-init makes it


def private_pem(key: Ed25519PrivateKey) -> bytes:
    return key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )


def public_pem(key: Ed25519PrivateKey) -> bytes:
    return key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )


def write_file(path: str, data: bytes, mode: int) -> None:
    """Write as keys-init does: a temporary name in the same folder, then a rename."""
    temporary = path + ".tmp"
    if os.path.exists(temporary):
        os.chmod(temporary, 0o600)
    with open(temporary, "wb") as handle:
        handle.write(data)
    os.chmod(temporary, mode)
    os.replace(temporary, path)


class KeyVolume:
    """The volume <cell>-keys in a temporary folder, with the layout of tokens.md, 1.4.

    mount(identity) gives the folder a service sees as its keys folder: "own" is its private
    folder and "public" the public folder, as in the Compose files.
    """

    def __init__(self, root, cell: str = "eu"):
        self.root = str(root)
        self.cell = cell
        self.keys: dict[tuple[str, str], Ed25519PrivateKey] = {}
        for folder in ("private", "public", "public/assertion", "public/session", "public/envelope", "mounts"):
            os.makedirs(os.path.join(self.root, folder), exist_ok=True)
        self.write_index()

    def public_path(self, identity: str, use: str = "assertion") -> str:
        return os.path.join(self.root, "public", use, f"{identity}.pub")

    def private_path(self, identity: str, name: str = "assertion") -> str:
        return os.path.join(self.root, "private", identity, f"{name}.key")

    def index_path(self) -> str:
        return os.path.join(self.root, "public", "keys.json")

    def add(self, identity: str, use: str = "assertion", *, index: bool = True) -> Ed25519PrivateKey:
        """Make a key pair of one use for an identity, and list it in keys.json."""
        key = Ed25519PrivateKey.generate()
        self.keys[(identity, use)] = key
        os.makedirs(os.path.join(self.root, "private", identity), exist_ok=True)
        write_file(self.private_path(identity, use), private_pem(key), 0o400)
        write_file(self.public_path(identity, use), public_pem(key), 0o444)
        if index:
            self.write_index()
        return key

    def add_secret(self, identity: str, name: str, text: bytes) -> None:
        os.makedirs(os.path.join(self.root, "private", identity), exist_ok=True)
        write_file(self.private_path(identity, name), text, 0o400)

    def write_index(self, entries: list[dict] | None = None, cell: str | None = None) -> None:
        if entries is None:
            entries = [
                {"kid": f"{self.cell}.{identity}.{use}", "use": use, "identity": identity,
                 "file": f"{use}/{identity}.pub"}
                for (identity, use) in sorted(self.keys)
            ]
        document = {"cell": cell or self.cell, "keys": entries}
        write_file(self.index_path(), json.dumps(document, indent=2).encode("utf-8"), 0o444)

    def mount(self, identity: str) -> str:
        """The keys folder as the service `identity` mounts it."""
        folder = os.path.join(self.root, "mounts", identity)
        if not os.path.isdir(folder):
            os.makedirs(folder)
            os.makedirs(os.path.join(self.root, "private", identity), exist_ok=True)
            os.symlink(os.path.join(self.root, "private", identity), os.path.join(folder, "own"))
            os.symlink(os.path.join(self.root, "public"), os.path.join(folder, "public"))
        return folder

    def keyset(self):
        from ifp_common.keys import KeySet

        return KeySet.load(self.mount("verifier-only"))


@pytest.fixture
def volume(tmp_path):
    """An EU key volume with a few identities that have an assertion key."""
    vol = KeyVolume(tmp_path / "eu-keys", "eu")
    for identity in ("ask-service", "query-api", "agent-risk-m001", "sys-sample-dashboard", "wall-tests"):
        vol.add(identity, "assertion")
    return vol


@pytest.fixture
def be(monkeypatch):
    """Returns a function that makes this process "be" one service: its identity, cell and
    keys folder, as the Compose files would set them."""

    def become(vol: KeyVolume, identity: str) -> None:
        monkeypatch.setenv("IFP_SERVICE", identity)
        monkeypatch.setenv("IFP_CELL", vol.cell)
        monkeypatch.setenv("IFP_REGION", vol.cell.upper())
        monkeypatch.setenv("IFP_KEYS_DIR", vol.mount(identity))

    return become


class TwoCells:
    """The key volumes of both cells, and the keys folder of xregion-broker: it mounts, per
    cell, its own private folder and the public folder (api/xregion-broker.md, 5.1)."""

    def __init__(self, root):
        self.root = str(root)
        self.volumes = {cell: KeyVolume(os.path.join(self.root, f"{cell}-keys"), cell) for cell in ("eu", "us")}
        for vol in self.volumes.values():
            for identity in ("ask-service", "query-api", "session-service", "xregion-broker", "wall-tests"):
                vol.add(identity, "assertion", index=False)
            vol.add("session-service", "session", index=False)
            vol.write_index()
        self.broker_keys_dir = os.path.join(self.root, "broker-keys")
        for cell, vol in self.volumes.items():
            os.makedirs(os.path.join(self.broker_keys_dir, cell))
            os.symlink(os.path.join(vol.root, "private", "xregion-broker"),
                       os.path.join(self.broker_keys_dir, cell, "own"))
            os.symlink(os.path.join(vol.root, "public"), os.path.join(self.broker_keys_dir, cell, "public"))

    def key(self, cell: str, identity: str, use: str = "assertion") -> Ed25519PrivateKey:
        return self.volumes[cell].keys[(identity, use)]


@pytest.fixture
def two_cells(tmp_path):
    return TwoCells(tmp_path / "cells")


@pytest.fixture
def be_broker(monkeypatch):
    """Returns a function that makes this process be xregion-broker: the global cell and the
    keys folder with one sub-folder per cell."""

    def become(cells: TwoCells) -> None:
        monkeypatch.setenv("IFP_SERVICE", "xregion-broker")
        monkeypatch.setenv("IFP_CELL", "global")
        monkeypatch.setenv("IFP_REGION", "GLOBAL")
        monkeypatch.setenv("IFP_KEYS_DIR", cells.broker_keys_dir)

    return become


@pytest.fixture(autouse=True)
def fresh_replay_cache(monkeypatch):
    """Each test has its own memory of one-time ids, as each process has."""
    from ifp_common import assertion

    monkeypatch.setattr(assertion, "_process_replay_cache", assertion.ReplayCache())


# ------------------------------------------------------------------ policy data and session claims


def policy_data() -> dict:
    """The wall scopes and walls of demo-world.md, section 2, in the generated form
    (generated-layout.md, 7.8)."""
    walls = {}
    scopes = {}
    for cell, region in (("eu", "EU"), ("us", "US")):
        m1, m2, rl = f"M-{region}-001", f"M-{region}-002", f"RL-{region}-01"
        walls[m1] = {"cell": cell, "kind": "mandate", "label": f"Mandate {m1}"}
        walls[m2] = {"cell": cell, "kind": "mandate", "label": f"Mandate {m2}"}
        walls[rl] = {"cell": cell, "kind": "restricted_list", "label": f"Restricted list {rl}"}
        for slug, scope_walls in (("public", []), ("m001", [m1]), ("m002", [m2]), ("rl01", [rl])):
            scopes[f"{cell}-{slug}"] = {"cell": cell, "label": slug, "region": region, "slug": slug,
                                        "walls": scope_walls}
        scopes[f"{cell}-all"] = {"cell": cell, "label": "All walls", "region": region, "slug": "all",
                                 "all_walls": True}
    return {"ifp": {"wall_scopes": scopes, "walls": walls}}


@pytest.fixture
def scopes():
    from ifp_common.walls import WallScopes

    return WallScopes.from_policy_data(policy_data())


@pytest.fixture(autouse=True)
def image_policy_data(tmp_path, monkeypatch):
    """The image of the service under test holds the generated policy data, as the images
    of query-api, llm-gateway and session-service do: the session token functions read it
    when they are given no scopes. Returns the path of the file. A test of an image
    WITHOUT policy data uses the fixture no_policy_data."""
    from ifp_common import walls

    path = tmp_path / "image-generated-policy-data.json"
    path.write_text(json.dumps(policy_data()))
    monkeypatch.setattr(walls, "DEFAULT_POLICY_DATA", str(path))
    monkeypatch.setattr(walls, "_default", None)
    return path


@pytest.fixture
def no_policy_data(image_policy_data):
    """The image of the service under test holds no policy data (ifp/audit-service,
    ifp/catalog-api, ifp/ontop: generated-layout.md, 7.1)."""
    image_policy_data.unlink()


def session_claims(**over) -> dict:
    """The claims session-service gives sign_session_token() for a person's turn through the
    Risk agent (the example of tokens.md, 3.1), issued at NOW. `...` removes a claim."""
    claims = {
        "region": "EU",
        "aud": ["query-api", "llm-gateway", "ontop-slot", "catalog-api", "audit-service"],
        "sid": "ses_0b6e1f4a9c2d4e7f8a1b3c5d7e9f0a2b",
        "kind": "agent",
        "sub": "person:7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10", "sub_type": "person",
        "roles": ["risk-analyst"],
        "agent": "risk", "projection": "risk", "contract": "risk",
        "holder": "agent-risk-m001",
        "wall_scope": "eu-m001", "walls": ["M-EU-001"], "all_walls": False,
        "purpose": "risk_oversight",
        "run": "run_3c9a7e1b5d2f4a6c8e0b1d3f5a7c9e1b",
        "cnv": "cnv_a1b2c3d4e5f60718293a4b5c6d7e8f90",
        "trn": "trn_f0e1d2c3b4a5968778695a4b3c2d1e0f",
        "qh": "p3Yk0n1mHq7uV9sXw2bD4fG6jL8zQ0rT1yU3iO5aS7c",
        "tp": {"mode": "latest"},
        "flags": {"steward": False, "oversight": False, "aggregate_only": False,
                  "all_walls_basis": None, "approval_id": None, "all_walls_exp": None},
        "pdi": "d5b7c9e1-2f4a-4c6e-8b0d-1f3a5c7e9b2d",
        "iat": T0, "nbf": T0, "exp": T0 + 600,
    }
    claims.update(over)
    return {name: value for name, value in claims.items() if value is not ...}


def full_session_claims(cell: str = "eu", **over) -> dict:
    """All 28 claims, as they stand in a signed token; for tokens built by hand."""
    claims = session_claims()
    claims.update({"iss": "session-service", "cell": cell, "jti": claims["sid"]})
    claims.update(over)
    if "sid" in over and "jti" not in over:
        claims["jti"] = over["sid"]
    return {name: value for name, value in claims.items() if value is not ...}


@pytest.fixture
def session_volume(volume):
    """The key volume plus the keys of session-service and of the four query API instances."""
    volume.add("session-service", "assertion", index=False)
    volume.add("session-service", "session", index=False)
    for instance in ("query-api", "steward-query", "systems-query", "xregion-query"):
        if (instance, "assertion") not in volume.keys:
            volume.add(instance, "assertion", index=False)
        volume.add(instance, "envelope", index=False)
    volume.write_index()
    return volume
