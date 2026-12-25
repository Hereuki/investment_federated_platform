"""What the steward-mode unit tests share: test keys and tokens, a fake Neo4j driver (guards 2 and
3 are checked on what it is asked), a fake Neo4j process (the load sequence without Java), and
copies written as the steward loader writes them. Nothing here is a real secret.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import secrets
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PACKAGE_PARENT = os.path.dirname(os.path.dirname(HERE))
if PACKAGE_PARENT not in sys.path:
    sys.path.insert(0, PACKAGE_PARENT)

from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402

from ifp_common import _jws  # noqa: E402
from ifp_common.assertion import AssertionSigner  # noqa: E402
from ifp_common.keys import KeySet  # noqa: E402

IDENTITIES = ("steward-query", "query-api", "oversight-service", "agent-risk-m001", "steward-loader-ro")


def _write(path: str, data: bytes, mode: int = 0o644) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "wb") as handle:
        handle.write(data)
    os.chmod(path + ".tmp", mode)
    os.replace(path + ".tmp", path)


class Keys:
    def __init__(self, root: str, cell: str = "eu"):
        self.root, self.cell = root, cell
        self.private = {}
        entries = []
        for identity, use in [(i, "assertion") for i in IDENTITIES] + [("session-service", "session")]:
            key = Ed25519PrivateKey.generate()
            self.private[(identity, use)] = key
            pem = key.public_key().public_bytes(serialization.Encoding.PEM,
                                                serialization.PublicFormat.SubjectPublicKeyInfo)
            _write(os.path.join(root, "public", use, f"{identity}.pub"), pem, 0o444)
            entries.append({"kid": f"{cell}.{identity}.{use}", "use": use, "identity": identity,
                            "file": f"{use}/{identity}.pub"})
        _write(os.path.join(root, "public", "keys.json"), json.dumps({"cell": cell, "keys": entries}).encode(), 0o444)

    def keyset(self) -> KeySet:
        return KeySet.load(self.root, cell=self.cell)

    def assertion(self, caller: str, audience: str, method: str = "POST", path: str = "/v1/cypher") -> str:
        return AssertionSigner(caller, self.cell, self.private[(caller, "assertion")]).make(audience, method, path)

    def session(self, **override) -> str:
        return _jws.encode("ifp-session+jwt", f"{self.cell}.session-service.session", steward_claims(self.cell, **override),
                           self.private[("session-service", "session")])


def steward_claims(cell: str = "eu", **override) -> dict:
    now = int(time.time())
    sid = "ses_" + secrets.token_hex(16)
    base = {
        "iss": "session-service", "cell": cell, "region": cell.upper(),
        "aud": ["steward-query", "neo4j-steward", "catalog-api", "audit-service"],
        "sid": sid, "jti": sid, "kind": "steward",
        "sub": "person:7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10", "sub_type": "person",
        "roles": ["data-steward"], "agent": None, "projection": None, "contract": "steward",
        "holder": None, "wall_scope": f"{cell}-public", "walls": [], "all_walls": False,
        "purpose": "stewardship", "run": "run_" + secrets.token_hex(16),
        "cnv": None, "trn": None, "qh": None, "tp": {"mode": "latest"},
        "flags": {"steward": True, "oversight": False, "aggregate_only": False,
                  "all_walls_basis": None, "approval_id": None, "all_walls_exp": None},
        "pdi": "d5b7c9e1-2f4a-4c6e-8b0d-1f3a5c7e9b2d", "iat": now, "nbf": now, "exp": now + 600,
    }
    flags = override.pop("flags", None)
    base.update(override)
    if flags:
        base["flags"] = dict(base["flags"], **flags)
    return base


def all_walls(cell: str = "eu", **flags) -> dict:
    now = int(time.time())
    return dict(wall_scope=f"{cell}-all", walls=[], all_walls=True,
                aud=["steward-query", "neo4j-steward", "neo4j-steward-allwalls", "catalog-api", "audit-service"],
                flags=dict({"all_walls_basis": "approval", "approval_id": "apr_" + secrets.token_hex(16),
                            "all_walls_exp": now + 600}, **flags))


# ------------------------------------------------------------------ a fake driver


class FakeSummary:
    def __init__(self, query_type):
        self.query_type = query_type


class FakeRecord:
    def __init__(self, values):
        self._values = values

    def values(self):
        return list(self._values)


class FakeResult:
    def __init__(self, columns=(), rows=(), query_type="r", error=None):
        self.columns, self.rows, self.query_type, self.error = list(columns), list(rows), query_type, error

    def keys(self):
        return list(self.columns)

    def __iter__(self):
        if self.error is not None:
            raise self.error
        for row in self.rows:
            yield FakeRecord(row)

    def consume(self):
        if self.error is not None:
            raise self.error
        return FakeSummary(self.query_type)


class Neo4jError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


class FakeTx:
    def __init__(self, driver):
        self.driver = driver

    def run(self, text):
        self.driver.calls.append(("run", text))
        if self.driver.run_error is not None:
            return FakeResult(error=self.driver.run_error)
        return FakeResult(self.driver.columns, self.driver.rows)

    def rollback(self):
        self.driver.calls.append(("rollback",))

    def close(self):
        pass


class FakeSession:
    def __init__(self, driver, kwargs):
        self.driver = driver
        driver.sessions.append(kwargs)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def run(self, text):
        self.driver.calls.append(("session.run", text))
        if text.startswith("EXPLAIN "):
            if self.driver.explain_error is not None:
                return FakeResult(error=self.driver.explain_error)
            return FakeResult(query_type=self.driver.explain_type)
        return FakeResult()

    def begin_transaction(self, timeout=None, metadata=None):
        self.driver.calls.append(("begin", timeout))
        return FakeTx(self.driver)


class FakeDriver:
    def __init__(self, columns=("n",), rows=((1,),), explain_type="r"):
        self.columns, self.rows, self.explain_type = columns, rows, explain_type
        self.explain_error = None
        self.run_error = None
        self.calls: list = []
        self.sessions: list = []
        self.closed = False

    def session(self, **kwargs):
        return FakeSession(self, kwargs)

    def close(self):
        self.closed = True

    def texts(self) -> list[str]:
        return [c[1] for c in self.calls if c[0] in ("run", "session.run")]


# ------------------------------------------------------------------ a fake Neo4j process


class FakeProcess:
    """The Neo4j process without Java: records the steps; can be told to fail at one."""

    def __init__(self, fail_at: str | None = None):
        self.fail_at = fail_at
        self.steps: list = []
        self.running = False
        self.read_only = None

    def _step(self, name):
        from steward.neo4j_process import Neo4jFailed

        self.steps.append(name)
        if self.fail_at == name:
            raise Neo4jFailed(name, "test")

    def wipe(self):
        self.running = False
        self.steps.append("wipe")

    def import_full(self, folder, nodes, rels):
        self._step("import")
        self.imported = (folder, list(nodes), list(rels))

    def set_password(self, password):
        self._step("password")

    def start(self, *, read_only):
        self._step("start_ro" if read_only else "start_rw")
        self.running, self.read_only = True, read_only

    def stop(self):
        if self.running:
            self.steps.append("stop")
        self.running = False

    def alive(self):
        return self.running

    def wait_until(self, ready, timeout):
        self._step("wait")


class StampDriver(FakeDriver):
    """A driver whose graph answers the stamp check (step 5) with the given stamp rows."""

    def __init__(self, stamp_rows, nodes, rels):
        super().__init__()
        self.stamp_rows, self.nodes, self.rels = stamp_rows, nodes, rels

    def session(self, **kwargs):
        driver = self

        class S(FakeSession):
            def run(self, text):
                driver.calls.append(("session.run", text))

                class R:
                    def __init__(self, data=None, single=None):
                        self._data, self._single = data, single

                    def data(self):
                        return self._data

                    def single(self):
                        return self._single

                    def consume(self):
                        return FakeSummary("r")

                if "LoadStamp" in text:
                    return R(data=driver.stamp_rows)
                if "MATCH (n) RETURN count" in text:
                    return R(single={"c": driver.nodes})
                if "MATCH ()-[r]->()" in text:
                    return R(single={"c": driver.rels})
                return R()

        return S(self, kwargs)

    def verify_connectivity(self):
        return None


# ------------------------------------------------------------------ copies


def write_copy(load_dir: str, *, role: str = "steward_ro", cell: str = "eu", target: str = "a",
               load_id: str | None = None, loaded_at: str = "2026-12-25T12:00:00Z", tamper: str | None = None,
               complete: bool = True) -> tuple[str, dict]:
    """A copy as the loader writes it: two node files, one relationship file, the stamp node."""
    load_id = load_id or "ld_20261225T120000Z_" + secrets.token_hex(4)
    folder = os.path.join(load_dir, "loads", load_id)
    os.makedirs(folder, exist_ok=True)
    files = {
        "n_issuer.csv": "id:ID,name,walls:string[]\nISS-1,Acme,\nISS-2,Beta,\n",
        "n_fund.csv": "id:ID,name,walls:string[]\nF-1,Fund One,\n",
        "e_supplies_to.csv": ":START_ID,:END_ID,src,dst\nISS-1,ISS-2,ISS-1,ISS-2\n",
        "n_loadstamp.csv": f"id:ID,role,load_id,loaded_at:datetime\nload-stamp:{load_id},{role},{load_id},{loaded_at}\n",
    }
    sums = {}
    for name, text in files.items():
        with open(os.path.join(folder, name), "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        sums[name] = hashlib.sha256(text.encode()).hexdigest()
    if tamper:
        with open(os.path.join(folder, tamper), "a", encoding="utf-8") as handle:
            handle.write("X-9,Injected,\n")
    stamp = {
        "version": 1, "load_id": load_id, "role": role, "loaded_at": loaded_at, "cell": cell, "target": target,
        "trigger": "test",
        "nodes": {"Issuer": {"file": "n_issuer.csv", "rows": 2}, "Fund": {"file": "n_fund.csv", "rows": 1},
                  "LoadStamp": {"file": "n_loadstamp.csv", "rows": 1}},
        "relationships": {"SUPPLIES_TO": {"file": "e_supplies_to.csv", "rows": 1}},
        "node_count": 4, "relationship_count": 1, "dropped_relationships": 0, "sha256": sums,
    }
    if complete:
        with open(os.path.join(folder, "stamp.json"), "w", encoding="utf-8") as handle:
            json.dump(stamp, handle)
    return folder, stamp


STEWARD_ENV = {"IFP_CELL": "eu", "IFP_REGION": "EU", "IFP_SERVICE": "neo4j-steward-a", "SUPERVISOR_MODE": "steward"}
ALLWALLS_ENV = dict(STEWARD_ENV, IFP_SERVICE="neo4j-steward-allwalls-b", SUPERVISOR_MODE="steward-allwalls")


@contextlib.contextmanager
def environment(values: dict):
    prefixes = ("IFP_", "SUPERVISOR_", "STEWARD_", "NEO4J_")
    names = set(values) | {n for n in os.environ if n.startswith(prefixes)}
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


def policy_data_path() -> str:
    """generated/policy/data.json: in the image at /app/generated, in the repository at the root."""
    for candidate in ("/app/generated/policy/data.json",
                      os.path.join(PACKAGE_PARENT, "..", "..", "generated", "policy", "data.json")):
        if os.path.isfile(candidate):
            return candidate
    raise FileNotFoundError("generated/policy/data.json")


class Supervisor:
    """A steward supervisor built in-process, the instance's thread not started."""

    def __init__(self, env: dict | None = None, *, mode_env: dict = STEWARD_ENV, driver: FakeDriver | None = None,
                 process: FakeProcess | None = None):
        from ifp_common.settings import load
        from ifp_common.walls import WallScopes
        from steward.app import build_app
        from steward.instance import Instance
        from steward.settings import Settings

        self.tmp = tempfile.mkdtemp(prefix="stw-")
        self.load_dir = os.path.join(self.tmp, "load")
        os.makedirs(os.path.join(self.load_dir, "loads"))
        self.keys = Keys(os.path.join(self.tmp, "keys"))
        values = dict(mode_env, STEWARD_LOAD_DIR=self.load_dir, STEWARD_DATA_DIR=os.path.join(self.tmp, "data"),
                      IFP_KEYS_DIR=self.keys.root, STEWARD_DRAIN_SECONDS="2")
        values.update(env or {})
        self._env = environment(values)
        self._env.__enter__()
        self.settings = load(Settings)
        self.driver = driver or FakeDriver()
        self.process = process or FakeProcess()
        self.instance = Instance(self.settings, process=self.process, driver_factory=lambda pw: self.driver)
        self.app = build_app(self.settings, self.instance)
        self.app.state.keyset = self.keys.keyset()
        self.app.state.wall_scopes = WallScopes.load(policy_data_path())
        from fastapi.testclient import TestClient

        self.client = TestClient(self.app, raise_server_exceptions=False)

    def make_ready(self, load_id: str = "ld_20261225T120000Z_0000abcd") -> dict:
        """Serve a copy without running the load sequence (for the HTTP tests)."""
        from steward.instance import READY

        stamp = {"load_id": load_id, "role": self.settings.role, "loaded_at": "2026-12-25T12:00:00Z",
                 "node_count": 4, "relationship_count": 1}
        self.process.running = True
        with self.instance._lock:
            self.instance.state, self.instance.accepting, self.instance.load = READY, True, stamp
            self.instance.driver = self.driver
            self.instance.generation += 1
        return stamp

    def close(self) -> None:
        self.client.close()
        self._env.__exit__(None, None, None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def query(self, body: dict | None = None, *, caller: str = "steward-query", token: str | None = None,
              claims: dict | None = None, raw: bytes | None = None, assertion: str | None = None):
        headers = {}
        if assertion is None and caller is not None:
            assertion = self.keys.assertion(caller, self.settings.ifp_service)
        if assertion:
            headers["X-IFP-Assertion"] = assertion
        if token is None:
            token = self.keys.session(**(claims or {}))
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if raw is None:
            raw = json.dumps(body if body is not None else {"query": "MATCH (n:Issuer) RETURN n.id"}).encode()
        return self.client.post("/v1/cypher", content=raw, headers=headers)

    def status(self, caller: str = "steward-query"):
        headers = {"X-IFP-Assertion": self.keys.assertion(caller, self.settings.ifp_service, "GET", "/v1/status")}
        return self.client.get("/v1/status", headers=headers)


@contextlib.contextmanager
def captured_stdout():
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        yield buffer
