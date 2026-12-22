"""What the unit tests share: a key volume as keys-init writes it, assertions and session tokens
signed with test keys, a generated/ontop folder, a supervisor built in-process around the fake
Ontop child (fake_ontop.py), and helpers to write assignment files as the builder does.

All keys are made fresh per test run in a temporary folder; nothing here is a real secret.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import secrets
import shutil
import socket
import sys
import tempfile
import time

sys.path.insert(0, "/opt/ifp")

from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402

from ifp_common import _jws  # noqa: E402
from ifp_common.assertion import AssertionSigner  # noqa: E402
from ifp_common.keys import KeySet  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
BUILD_A = "b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e"
BUILD_B = "b_0123456789abcdef0123456789abcdef"
PASSWORD = "u2Jx0aQ7mC4pV9rT1yE6wZ3bN8sK5dG0hL2fX7jR4oI"
IDENTITIES = ("query-api", "systems-query", "xregion-query", "projection-builder", "steward-query",
              "agent-risk-m001", "ask-service", "tick-ingest", "ontop-slot-04", "wall-tests")


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _write(path: str, data: bytes, mode: int) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "wb") as handle:
        handle.write(data)
    os.chmod(path + ".tmp", mode)
    os.replace(path + ".tmp", path)


class Keys:
    """The volume <cell>-keys of one cell: an assertion key per identity, the session key."""

    def __init__(self, root: str, cell: str = "eu"):
        self.root, self.cell = root, cell
        self.private: dict[tuple[str, str], Ed25519PrivateKey] = {}
        entries = []
        for identity, use in [(i, "assertion") for i in IDENTITIES] + [("session-service", "session")]:
            key = Ed25519PrivateKey.generate()
            self.private[(identity, use)] = key
            pem = key.public_key().public_bytes(serialization.Encoding.PEM,
                                                serialization.PublicFormat.SubjectPublicKeyInfo)
            _write(os.path.join(root, "public", use, f"{identity}.pub"), pem, 0o444)
            entries.append({"kid": f"{cell}.{identity}.{use}", "use": use, "identity": identity,
                            "file": f"{use}/{identity}.pub"})
        _write(os.path.join(root, "public", "keys.json"),
               json.dumps({"cell": cell, "keys": entries}).encode(), 0o444)

    def keyset(self) -> KeySet:
        return KeySet.load(self.root, cell=self.cell)

    def assertion(self, caller: str, audience: str = "ontop-slot-03", method: str = "POST",
                  path: str = "/v1/sparql", *, cell: str | None = None) -> str:
        signer = AssertionSigner(caller, self.cell, self.private[(caller, "assertion")])
        return signer.make(audience, method, path, cell=cell)

    def assertion_claims(self, caller: str, claims: dict) -> str:
        """An assertion with hand-made claims (expired, replayed...)."""
        return _jws.encode("ifp-sa+jwt", f"{self.cell}.{caller}.assertion", claims, self.private[(caller, "assertion")])

    def session(self, **override) -> str:
        claims = session_claims(self.cell, **override)
        return _jws.encode("ifp-session+jwt", f"{self.cell}.session-service.session", claims,
                           self.private[("session-service", "session")])


def session_claims(cell: str = "eu", *, kind: str = "agent", **override) -> dict:
    """A valid session token's claims (tokens.md, 3.1) of the given kind; `override` changes any."""
    now = int(time.time())
    sid = "ses_" + secrets.token_hex(16)
    base = {
        "iss": "session-service", "cell": cell, "region": cell.upper(),
        "aud": ["query-api", "llm-gateway", "ontop-slot", "catalog-api", "audit-service"],
        "sid": sid, "jti": sid, "kind": kind,
        "sub": "person:7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10", "sub_type": "person",
        "roles": ["risk-analyst"], "agent": "risk", "projection": "risk", "contract": "risk",
        "holder": "agent-risk-m001", "wall_scope": f"{cell}-m001", "walls": [f"M-{cell.upper()}-001"],
        "all_walls": False, "purpose": "risk_oversight", "run": "run_" + secrets.token_hex(16),
        "cnv": None, "trn": None, "qh": None, "tp": {"mode": "latest"},
        "flags": {"steward": False, "oversight": False, "aggregate_only": False,
                  "all_walls_basis": None, "approval_id": None, "all_walls_exp": None},
        "pdi": "d5b7c9e1-2f4a-4c6e-8b0d-1f3a5c7e9b2d", "iat": now, "nbf": now, "exp": now + 600,
    }
    if kind == "build_test":
        base.update(sub="service:projection-builder", sub_type="service", roles=[], agent=None,
                    holder=None, run=None, aud=["ontop-slot"], exp=now + 900)
    elif kind == "system":
        base.update(sub="system:sys-sample-dashboard", sub_type="system", roles=[], agent=None,
                    projection="ops", contract="sys-sample-dashboard", holder="sys-sample-dashboard",
                    wall_scope=f"{cell}-public", walls=[],
                    aud=["systems-query", "ontop-slot", "catalog-api", "audit-service"])
    elif kind == "steward":
        base.update(agent=None, projection=None, contract="steward", holder=None, roles=["data-steward"],
                    wall_scope=f"{cell}-public", walls=[], purpose="stewardship",
                    aud=["steward-query", "ontop-steward", "catalog-api", "audit-service"])
        base["flags"] = dict(base["flags"], steward=True)
    flags = override.pop("flags", None)
    base.update(override)
    if flags:
        base["flags"] = dict(base["flags"], **flags)
    return base


def all_walls_claims(cell: str = "eu", **flags) -> dict:
    """An approved all-walls steward session (tokens.md, 3.1 and 5)."""
    now = int(time.time())
    return dict(kind="steward", wall_scope=f"{cell}-all", walls=[], all_walls=True,
                aud=["steward-query", "ontop-steward", "ontop-steward-allwalls", "catalog-api", "audit-service"],
                flags=dict({"all_walls_basis": "approval", "approval_id": "apr_" + secrets.token_hex(16),
                            "all_walls_exp": now + 600}, **flags))


def generated(root: str) -> str:
    """A generated/ontop folder with one fixture mapping and the steward files."""
    folder = os.path.join(root, "generated")
    for name in ("risk", "client", "steward"):
        os.makedirs(os.path.join(folder, name))
        with open(os.path.join(folder, name, "mapping.obda"), "w", encoding="utf-8") as handle:
            handle.write('[MappingDeclaration] @collection [[\nmappingId x\ntarget <a> <b> <c> .\n'
                         'source SELECT 1 FROM "__BUILD_SCHEMA__"."build_identity"\n]]\n')
        with open(os.path.join(folder, name, "ontology.ttl"), "w", encoding="utf-8") as handle:
            handle.write("# ontology\n")
    with open(os.path.join(folder, "steward", "lenses.json"), "w", encoding="utf-8") as handle:
        handle.write('{"relations": []}')
    return folder


def assignment_doc(generation: int, build_id: str = BUILD_A, *, slot_no: int = 3, state: str = "assigned",
                   password: str = PASSWORD, **override) -> dict:
    if state == "idle":
        return {"version": 1, "generation": generation, "slot_no": slot_no, "state": "idle"}
    hexpart = build_id[2:]
    document = {
        "version": 1, "generation": generation, "slot_no": slot_no, "state": "assigned",
        "build_id": build_id, "projection": "risk", "contract": "risk", "wall_scope": "eu-m001",
        "region": "EU", "mapping": "risk",
        "db": {"host": "serving-db-eu", "port": 5432, "name": "serving", "schema": build_id,
               "user": "r_" + hexpart, "password": password},
        "assigned_at": "2026-12-21T08:41:30Z",
    }
    db = override.pop("db", None)
    document.update(override)
    if db:
        document["db"] = dict(document["db"], **db)
    return document


def write_assignment(slot_dir: str, document: dict | str) -> None:
    """As the builder writes it: a temporary name, then a rename."""
    text = document if isinstance(document, str) else json.dumps(document)
    temporary = os.path.join(slot_dir, "assignment.json.tmp")
    with open(temporary, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(temporary, os.path.join(slot_dir, "assignment.json"))


SLOT_ENV = {"IFP_CELL": "eu", "IFP_REGION": "EU", "IFP_SERVICE": "ontop-slot-03", "ONTOP_MODE": "slot",
            "SLOT_NO": "03", "SERVING_DB_HOST": "serving-db-eu", "SERVING_DB_NAME": "serving"}
STEWARD_ENV = {"IFP_CELL": "eu", "IFP_REGION": "EU", "IFP_SERVICE": "ontop-steward", "ONTOP_MODE": "steward",
               "RECORD_DB_HOST": "record-db-eu", "RECORD_DB_USER": "steward_ro",
               "IFP_PW_STEWARD_RO": "test-steward-ro-password-0001"}
ALLWALLS_ENV = dict(STEWARD_ENV, IFP_SERVICE="ontop-steward-allwalls", ONTOP_MODE="steward-allwalls",
                    RECORD_DB_USER="steward_allwalls", IFP_PW_STEWARD_ALLWALLS="test-steward-all-password-01")
del ALLWALLS_ENV["IFP_PW_STEWARD_RO"]


@contextlib.contextmanager
def environment(values: dict):
    """Set the IFP_/ONTOP_/SLOT_/... variables of one test, and put back what was there."""
    names = set(values) | {n for n in os.environ if n.startswith(("IFP_", "ONTOP_", "SLOT_", "SERVING_", "RECORD_", "JAVA_"))}
    saved = {n: os.environ.get(n) for n in names}
    for name in names:
        os.environ.pop(name, None)
    os.environ.update(values)
    try:
        yield
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


class Supervisor:
    """A supervisor built in-process: its settings, its manager with the fake child, its app.

    The manager's thread is not started: a test calls step() to make one round happen, so every
    test is deterministic.
    """

    def __init__(self, env: dict | None = None, *, mode_env: dict = SLOT_ENV, precheck=lambda: True):
        from supervisor import child as child_module
        from supervisor.app import build_app
        from supervisor.manager import Manager
        from supervisor.settings import Settings
        from ifp_common.settings import load

        self.tmp = tempfile.mkdtemp(prefix="sup-")
        self.slot_dir = os.path.join(self.tmp, "slot")
        os.makedirs(self.slot_dir)
        self.keys = Keys(os.path.join(self.tmp, "keys"))
        self.generated = generated(self.tmp)
        values = dict(mode_env)
        values.update({"SLOT_DIR": self.slot_dir, "IFP_KEYS_DIR": self.keys.root,
                       "ONTOP_START_TIMEOUT_SECONDS": "15", "ONTOP_QUERY_TIMEOUT_SECONDS": "2"})
        values.update(env or {})
        self._env = environment(values)
        self._env.__enter__()
        self.settings = load(Settings)
        wrapper = os.path.join(self.tmp, "ontop")
        with open(wrapper, "w", encoding="utf-8") as handle:
            handle.write(f'#!/bin/sh\nexec {sys.executable} {os.path.join(HERE, "fake_ontop.py")} "$@"\n')
        os.chmod(wrapper, 0o755)
        self.child = child_module.Child(heap_mb=self.settings.java_heap_mb, pool_max=self.settings.ontop_pool_max,
                                        query_timeout=self.settings.ontop_query_timeout_seconds, ontop_bin=wrapper,
                                        work_dir=os.path.join(self.tmp, "work"), port=free_port())
        self.manager = Manager(self.settings, child=self.child, generated_dir=self.generated, precheck=precheck)
        self.app = build_app(self.settings, self.manager)
        self.app.state.keyset = self.keys.keyset()
        from fastapi.testclient import TestClient

        self.client = TestClient(self.app, raise_server_exceptions=False)

    def close(self) -> None:
        self.manager.shutdown()
        self.client.close()
        self._env.__exit__(None, None, None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    # -------------------------------------------------------------- driving it

    def assign(self, document: dict | str) -> None:
        write_assignment(self.slot_dir, document)
        self.manager.step()

    def query(self, body: dict | None = None, *, caller: str = "query-api", token: str | None = None,
              assertion: str | None = None, headers: dict | None = None, raw: bytes | None = None):
        audience = self.settings.ifp_service
        sent = dict(headers or {})
        if assertion is None and caller is not None:
            assertion = self.keys.assertion(caller, audience)
        if assertion is not None:
            sent["X-IFP-Assertion"] = assertion
        if token is None and caller is not None:
            token = self.keys.session()
        if token:
            sent["Authorization"] = f"Bearer {token}"
        if raw is None:
            if body is None:
                body = {"query": "PREFIX ifp: <https://ifp.example/ontology#>\nSELECT ?x WHERE { ?x a ifp:Fund }",
                        "build_id": BUILD_A}
            raw = json.dumps(body).encode()
        return self.client.post("/v1/sparql", content=raw, headers=sent)

    def forwarded(self) -> int:
        """How many queries (not probes) reached the child."""
        import urllib.request

        if not self.child.alive():
            return 0
        with urllib.request.urlopen(f"http://127.0.0.1:{self.child.port}/requests", timeout=5) as answer:
            return json.loads(answer.read())["queries"]


@contextlib.contextmanager
def captured_stdout():
    """The JSON log lines written while the block runs."""
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        yield buffer


def java_processes() -> list[str]:
    """Command lines of the running processes that are a Java program."""
    found = []
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as handle:
                argv = handle.read().split(b"\0")
        except OSError:
            continue
        if argv and os.path.basename(argv[0].decode(errors="replace")) == "java":
            found.append(" ".join(a.decode(errors="replace") for a in argv))
    return found
