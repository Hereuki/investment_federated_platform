"""What the L2 tests of the steward route share (run.sh runs them phase by phase, by marker).

Test keys: an assertion key for steward-query and the session key, written once (phase setup) to
the keys volume as keys-init writes the public half; the private halves stay in /keys/test-private
for the later phases. Nothing here is a real secret: the project is thrown away.
"""

from __future__ import annotations

import json
import os
import secrets
import time

import httpx
import psycopg
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ifp_common import _jws
from ifp_common.assertion import AssertionSigner

KEYS = "/keys"
PRIVATE = os.path.join(KEYS, "test-private")
MARKER = "WALLMARK-T46-P7Q2"
QUARANTINE_MARKER = "QUARANTINE-T46-Z9"
RESTRICTED_LIKE = "ISS-T46-0002"
BATCH = "bat_" + "4" * 32


def pytest_configure(config):
    for name in ("setup", "loader", "instance", "role", "reload", "allwalls"):
        config.addinivalue_line("markers", f"{name}: L2 phase {name}")


def _write(path: str, data: bytes, mode: int) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        os.chmod(path, 0o600)
    with open(path, "wb") as handle:
        handle.write(data)
    os.chmod(path, mode)


def make_keys() -> None:
    entries = []
    for identity, use in (("steward-query", "assertion"), ("session-service", "session")):
        key = Ed25519PrivateKey.generate()
        _write(os.path.join(PRIVATE, f"{identity}.{use}.pem"),
               key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                 serialization.NoEncryption()), 0o400)
        pem = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        _write(os.path.join(KEYS, "public", use, f"{identity}.pub"), pem, 0o444)
        entries.append({"kid": f"eu.{identity}.{use}", "use": use, "identity": identity, "file": f"{use}/{identity}.pub"})
    _write(os.path.join(KEYS, "public", "keys.json"), json.dumps({"cell": "eu", "keys": entries}).encode(), 0o444)


def _private(identity: str, use: str) -> Ed25519PrivateKey:
    with open(os.path.join(PRIVATE, f"{identity}.{use}.pem"), "rb") as handle:
        return serialization.load_pem_private_key(handle.read(), password=None)


def assertion(audience: str, method: str, path: str) -> str:
    return AssertionSigner("steward-query", "eu", _private("steward-query", "assertion")).make(audience, method, path)


def session(*, all_walls: bool = False, **flags) -> str:
    now = int(time.time())
    sid = "ses_" + secrets.token_hex(16)
    claims = {
        "iss": "session-service", "cell": "eu", "region": "EU",
        "aud": ["steward-query", "neo4j-steward"] + (["neo4j-steward-allwalls"] if all_walls else []),
        "sid": sid, "jti": sid, "kind": "steward", "sub": "person:7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10",
        "sub_type": "person", "roles": ["data-steward"], "agent": None, "projection": None, "contract": "steward",
        "holder": None, "wall_scope": "eu-all" if all_walls else "eu-public", "walls": [], "all_walls": all_walls,
        "purpose": "stewardship", "run": None, "cnv": None, "trn": None, "qh": None, "tp": {"mode": "latest"},
        "flags": {"steward": True, "oversight": False, "aggregate_only": False,
                  "all_walls_basis": "approval" if all_walls else None,
                  "approval_id": ("apr_" + secrets.token_hex(16)) if all_walls else None,
                  "all_walls_exp": now + 600 if all_walls else None},
        "pdi": "d5b7c9e1-2f4a-4c6e-8b0d-1f3a5c7e9b2d", "iat": now, "nbf": now, "exp": now + 600,
    }
    claims["flags"].update(flags)
    return _jws.encode("ifp-session+jwt", "eu.session-service.session", claims, _private("session-service", "session"))


class Instance:
    """One steward instance through its supervisor, as steward-query calls it."""

    def __init__(self, host: str, identity: str):
        self.url, self.identity = f"http://{host}:8000", identity
        self.http = httpx.Client(timeout=40, trust_env=False)

    def status(self) -> dict:
        response = self.http.get(self.url + "/v1/status",
                                 headers={"X-IFP-Assertion": assertion(self.identity, "GET", "/v1/status")})
        response.raise_for_status()
        return response.json()

    def wait(self, state: str = "ready", *, stamp: str | None = None, seconds: float = 240) -> dict:
        deadline, last = time.monotonic() + seconds, None
        while time.monotonic() < deadline:
            try:
                last = self.status()
                if last["state"] == state and (stamp is None or (last["load_stamp"] or {}).get("loaded_at") == stamp):
                    return last
            except httpx.HTTPError:
                pass
            time.sleep(2)
        raise AssertionError(f"{self.identity} not {state} in time: {last}")

    def cypher(self, query: str, *, token: str | None = None, **body) -> httpx.Response:
        headers = {"X-IFP-Assertion": assertion(self.identity, "POST", "/v1/cypher"),
                   "Authorization": "Bearer " + (token or session())}
        return self.http.post(self.url + "/v1/cypher", json={"query": query, **body}, headers=headers)

    def rows(self, query: str, **kw) -> list:
        response = self.cypher(query, **kw)
        assert response.status_code == 200, response.text
        return response.json()["rows"]


@pytest.fixture
def steward_a() -> Instance:
    return Instance("neo4j-steward-a", "neo4j-steward-a")


@pytest.fixture
def allwalls_a() -> Instance:
    return Instance("neo4j-steward-allwalls-a", "neo4j-steward-allwalls-a")


def connect(user: str, password: str):
    return psycopg.connect(host=os.environ["RECORD_DB_HOST"], dbname="record", user=user, password=password,
                           connect_timeout=10, autocommit=True)


def loader_settings(role: str, copy_dir: str):
    from app.config import Settings

    password = os.environ["T46_PW_STEWARD_RO" if role == "steward_ro" else "T46_PW_STEWARD_ALLWALLS"]
    service = "steward-loader-ro" if role == "steward_ro" else "steward-loader-allwalls"
    return Settings(ifp_cell="eu", ifp_region="EU", ifp_service=service, steward_copy_role=role,
                    record_db_host=os.environ["RECORD_DB_HOST"], record_db_user=role, copy_dir=copy_dir,
                    **{"ifp_pw_" + role: password})
