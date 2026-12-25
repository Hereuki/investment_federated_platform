"""What the unit tests share: a key volume as keys-init writes it, assertions and session tokens
signed with test keys, a release of hand-written compiled templates, a slot volume with an
assignment file and CSV files as the builder writes them, the fake Neo4j programs
(fake_neo4j.py) and a fake Bolt client (FakeGraph), and a supervisor built in-process around
them.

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
import threading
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
              "agent-risk-m001", "ask-service", "tick-ingest", "neo4j-slot-04", "wall-tests")
SLOT = "neo4j-slot-03"
DENY_MARKER = "ENT-DENY-MARKER-0001"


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

    def assertion(self, caller: str, audience: str = SLOT, method: str = "POST", path: str = "/v1/run", *,
                  cell: str | None = None) -> str:
        signer = AssertionSigner(caller, self.cell, self.private[(caller, "assertion")])
        return signer.make(audience, method, path, cell=cell)

    def assertion_claims(self, caller: str, claims: dict) -> str:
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


# ------------------------------------------------------------------ the release (hand-written)

BUILD_MATCH = ("MATCH (b:Build {buildId: $_build_id, projection: $_projection, wallScope: $_wall_scope, "
               "region: $_region})\n")
TEMPLATES = {
    # a look-up: one statement, one declared parameter
    "risk/fund_holdings": {"cypher": BUILD_MATCH + "MATCH (f:Fund {id: $fund})-[:HAS_PORTFOLIO]->(p)<-[:HELD_IN]-(h:Holding)\n"
                                   "RETURN h.id AS holding ORDER BY holding LIMIT 101",
                           "parameters": [{"name": "fund", "encoder": "entity", "required": True}]},
    # a traversal: $deny
    "risk/reach": {"cypher": BUILD_MATCH + "MATCH p = (i:Issuer {id: $issuer})-[:SUPPLIES*1..4]->(x)\n"
                             "WHERE all(n IN nodes(p) WHERE NOT n.id IN $deny) RETURN x.id AS id LIMIT 101",
                   "parameters": [{"name": "issuer", "encoder": "entity", "required": True}],
                   "kind": "traversal"},
    # an algorithm: the projection, then the stream call with the mapping back
    "risk/communities": {"cypher": [BUILD_MATCH + "MATCH (s) WHERE NOT s:Build AND NOT s.id IN $deny\n"
                                    "OPTIONAL MATCH (s)-[r]->(t) WHERE NOT t.id IN $deny\n"
                                    "WITH gds.graph.project($_graph, s, t) AS g RETURN g.nodeCount AS nodes",
                                    "CALL gds.wcc.stream($_graph, {concurrency: 1}) YIELD nodeId, componentId\n"
                                    "WITH gds.util.asNode(nodeId) AS n, componentId WHERE NOT n.id IN $deny\n"
                                    "RETURN n.id AS id, componentId ORDER BY id LIMIT 101"],
                         "parameters": [], "kind": "algorithm"},
    "risk/optional_param": {"cypher": BUILD_MATCH + "RETURN $limit_hint AS hint",
                            "parameters": [{"name": "limit_hint", "required": False}]},
    # markers the fake Bolt client acts on
    "risk/slow": {"cypher": BUILD_MATCH + "RETURN 1 AS one // SLOW", "parameters": []},
    "risk/hang": {"cypher": BUILD_MATCH + "RETURN 1 AS one // HANG", "parameters": []},
    "risk/hang_algorithm": {"cypher": [BUILD_MATCH + "WITH gds.graph.project($_graph, b, null) AS g RETURN 1",
                                       "RETURN $deny AS d // HANG"], "parameters": []},
    "risk/neverends": {"cypher": BUILD_MATCH + "RETURN 1 AS one // NEVERENDS", "parameters": []},
    "risk/write": {"cypher": BUILD_MATCH + "CREATE (:X) // WRITE", "parameters": []},
    "risk/big": {"cypher": BUILD_MATCH + "RETURN 1 AS one // BIG", "parameters": []},
    "risk/node": {"cypher": BUILD_MATCH + "RETURN b // NODE", "parameters": []},
    "risk/broken": {"cypher": BUILD_MATCH + "RETURN 1 AS one // BROKEN", "parameters": []},
    "risk/repoint": {"cypher": BUILD_MATCH + "RETURN 1 AS one // REPOINT", "parameters": []},
    # not runnable on this engine
    "risk/sparql_only": {"sparql": "SELECT ?x WHERE { ?x ?p ?o }", "parameters": []},
    "risk/ontop_engine": {"cypher": "RETURN 1", "engines": ["ontop"], "parameters": []},
    # other contracts
    "client/mandate_profile": {"cypher": BUILD_MATCH + "RETURN 1 AS one", "parameters": []},
    "sys-sample-dashboard/funds_by_domicile": {"cypher": BUILD_MATCH + "RETURN 1 AS one", "parameters": []},
    "_platform/count_nodes": {"cypher": BUILD_MATCH + "MATCH (n) RETURN count(n) AS nodes", "parameters": []},
}


def release_folder(root: str) -> str:
    folder = os.path.join(root, "templates")
    for template_id, document in TEMPLATES.items():
        contract, operation = template_id.split("/")
        os.makedirs(os.path.join(folder, contract), exist_ok=True)
        with open(os.path.join(folder, contract, operation + ".json"), "w", encoding="utf-8") as handle:
            json.dump(dict(document, contract=contract, operation=operation), handle)
    return folder


# ------------------------------------------------------------------ the slot volume

CSV_FILES = {"build.csv": "id:ID,buildId,projection,wallScope,region\n",
             "n_fund.csv": "id:ID,name\nFND-1,Fund one\n",
             "n_holding.csv": "id:ID\nHLD-1\n",
             "e_held_in.csv": ":START_ID,:END_ID\nHLD-1,FND-1\n"}


def write_csv(slot_dir: str, folder: str = "csv-1", build_id: str = BUILD_A) -> None:
    os.makedirs(os.path.join(slot_dir, folder), exist_ok=True)
    for name, text in CSV_FILES.items():
        if name == "build.csv":
            text += f"BUILD,{build_id},risk,eu-m001,EU\n"
        with open(os.path.join(slot_dir, folder, name), "w", encoding="utf-8") as handle:
            handle.write(text)


def assignment_doc(generation: int, build_id: str = BUILD_A, *, slot_no: int = 3, state: str = "assigned",
                   password: str = PASSWORD, folder: str = "csv-1", **override) -> dict:
    if state == "idle":
        return {"version": 1, "engine": "neo4j", "generation": generation, "slot_no": slot_no, "state": "idle"}
    document = {
        "version": 1, "engine": "neo4j", "generation": generation, "slot_no": slot_no, "state": "assigned",
        "build_id": build_id, "projection": "risk", "contract": "risk", "wall_scope": "eu-m001",
        "region": "EU", "assigned_at": "2026-12-21T08:41:30Z",
        "neo4j": {"password": password},
        "import": {"dir": folder,
                   "nodes": [{"label": "Build", "files": ["build.csv"]}, {"label": "Fund", "files": ["n_fund.csv"]},
                             {"label": "Holding", "files": ["n_holding.csv"]}],
                   "relationships": [{"type": "HELD_IN", "files": ["e_held_in.csv"]}]},
    }
    imp = override.pop("import", None)
    document.update(override)
    if imp:
        document["import"] = dict(document["import"], **imp)
    return document


def write_assignment(slot_dir: str, document: dict | str) -> None:
    """As the builder writes it: a temporary name, then a rename."""
    text = document if isinstance(document, str) else json.dumps(document)
    temporary = os.path.join(slot_dir, "assignment.json.tmp")
    with open(temporary, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(temporary, os.path.join(slot_dir, "assignment.json"))


# ------------------------------------------------------------------ the fake Bolt client

class FakeServer:
    """What the fake Bolt clients of one test share: the build the "store" holds, the calls
    made, and the switches a test turns."""

    def __init__(self):
        self.identity = [{"build_id": BUILD_A, "projection": "risk", "wall_scope": "eu-m001", "region": "EU"}]
        self.events: list[tuple] = []
        self.runs: list[dict] = []
        self.dropped: list[str] = []
        self.terminated: list[str] = []
        self.password_ok = True
        self.read_only = True
        self.identity_error = False
        self.block: dict[str, threading.Event] = {}   # step name -> released when set
        self.fail: set[str] = set()                     # step names that raise
        self.repoint_hook = None
        self.killed = False
        self.up = lambda: True     # the Supervisor sets it: has the started server come up?

    def wait_block(self, name: str) -> None:
        event = self.block.get(name)
        if event is not None:
            event.wait(30)


class FakeGraph:
    def __init__(self, server: FakeServer, password: str):
        self.server, self.password = server, password
        server.events.append(("connect",))

    def close(self):
        self.server.events.append(("close",))

    def ping(self):
        return self.server.password_ok and self.server.up()

    def set_password(self):
        if not self.server.up():
            return False
        self.server.events.append(("set_password",))
        return self.server.password_ok

    def create_indexes(self, labels, timeout):
        self.server.events.append(("indexes", tuple(labels)))
        self.server.wait_block("indexes")
        if "indexes" in self.server.fail:
            raise RuntimeError("indexes")

    def fastrp(self, labels, *, dimension, seed):
        self.server.events.append(("fastrp", tuple(labels), dimension, seed))
        if "fastrp" in self.server.fail:
            raise RuntimeError("fastrp")
        return len(labels)

    def build_identity(self):
        self.server.events.append(("identity",))
        if self.server.identity_error:
            raise RuntimeError("no answer")
        return [dict(r) for r in self.server.identity]

    def write_refused(self):
        self.server.events.append(("write_probe",))
        return self.server.read_only

    def run(self, statements, parameters, *, timeout, run_id, max_bytes):
        from supervisor import graph as g

        server = self.server
        server.runs.append({"statements": statements, "parameters": dict(parameters), "timeout": timeout,
                            "run_id": run_id})
        text = "\n".join(statements)
        if "SLOW" in text:
            time.sleep(min(timeout, 1.0))
            raise g.RunTimeout()
        if "HANG" in text or "NEVERENDS" in text:
            end = time.time() + 30
            while time.time() < end:
                if "HANG" in text and run_id in server.terminated:
                    raise g.RunTimeout()
                if "NEVERENDS" in text and server.killed:
                    raise g.RunFailed("ServiceUnavailable")
                time.sleep(0.05)
            raise g.RunFailed("never")
        if "WRITE" in text:
            raise g.RunRejected("Neo.ClientError.General.WriteOnReadOnlyAccessDatabase")
        if "BIG" in text:
            raise g.ResultTooLarge()
        if "NODE" in text:
            raise g.ResultNotScalar("Node")
        if "BROKEN" in text:
            raise g.RunFailed("Neo.DatabaseError.General.UnknownError")
        if "REPOINT" in text and server.repoint_hook:
            server.repoint_hook()
        return ["build_id", "names"], [[parameters["_build_id"], sorted(parameters)]]

    def terminate(self, run_id):
        self.server.terminated.append(run_id)
        return 1

    def drop_graph(self, name):
        self.server.dropped.append(name)

    def graph_exists(self, name):
        return name not in self.server.dropped


# ------------------------------------------------------------------ the environment

SLOT_ENV = {"IFP_CELL": "eu", "IFP_REGION": "EU", "IFP_SERVICE": SLOT, "NEO4J_MODE": "slot", "SLOT_NO": "03"}


@contextlib.contextmanager
def environment(values: dict):
    """Set the variables of one test, and put back what was there."""
    names = set(values) | {n for n in os.environ if n.startswith(("IFP_", "NEO4J_", "SLOT_", "TEMPLATES_"))}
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


def conf_template(root: str) -> str:
    """The image's neo4j.conf when the tests run in the image; a copy of the repository's
    otherwise."""
    for candidate in ("/opt/ifp/neo4j-slot/neo4j.conf",
                      os.path.join(HERE, "..", "..", "..", "deploy", "images", "neo4j-slot", "neo4j.conf")):
        if os.path.isfile(candidate):
            return candidate
    raise FileNotFoundError("neo4j.conf")


class Supervisor:
    """A supervisor built in-process: its settings, its manager with the fake programs and the
    fake Bolt client, its app. The manager's threads are not started: a test calls step() to
    make one round happen, so every test is deterministic."""

    def __init__(self, env: dict | None = None):
        from supervisor.app import build_app
        from supervisor.manager import Manager
        from supervisor.neo4j_process import Neo4jProcess
        from supervisor.settings import Settings
        from supervisor.templates import Release
        from ifp_common.settings import load

        self.tmp = tempfile.mkdtemp(prefix="sup-")
        self.slot_dir = os.path.join(self.tmp, "slot")
        self.data_dir = os.path.join(self.tmp, "data")
        self.bin_dir = os.path.join(self.tmp, "bin")
        for folder in (self.slot_dir, self.data_dir, self.bin_dir):
            os.makedirs(folder)
        self.keys = Keys(os.path.join(self.tmp, "keys"))
        values = dict(SLOT_ENV)
        values.update({"SLOT_DIR": self.slot_dir, "SLOT_DATA_DIR": self.data_dir, "IFP_KEYS_DIR": self.keys.root,
                       "NEO4J_START_TIMEOUT_SECONDS": "5", "NEO4J_QUERY_TIMEOUT_SECONDS": "2",
                       "NEO4J_TIMEOUT_MARGIN_SECONDS": "1", "NEO4J_GDS_LAG_SECONDS": "0",
                       "NEO4J_CONFIRM_SECONDS": "1", "NEO4J_CPUSET": "off"})
        values.update(env or {})
        self._env = environment(values)
        self._env.__enter__()
        self.settings = load(Settings)
        for program in ("neo4j", "neo4j-admin"):
            wrapper = os.path.join(self.bin_dir, program)
            with open(wrapper, "w", encoding="utf-8") as handle:
                handle.write(f'#!/bin/sh\nexec {sys.executable} {os.path.join(HERE, "fake_neo4j.py")} "$0" "$@"\n')
            os.chmod(wrapper, 0o755)
        self.process = Neo4jProcess(
            data_dir=self.data_dir, neo4j_home=self.tmp, bin_dir=self.bin_dir,
            conf_template=conf_template(self.tmp), heap_mb=self.settings.neo4j_heap_mb,
            pagecache_mb=self.settings.neo4j_pagecache_mb, import_heap_mb=self.settings.neo4j_import_heap_mb,
            import_off_heap_mb=self.settings.neo4j_import_off_heap_mb, cpuset=self.settings.neo4j_cpuset,
            import_timeout=30, run_dir=os.path.join(self.tmp, "neo4j-run"))
        self.server = FakeServer()
        # The fake server is "up" once the last started console has written its record.
        self.server.up = lambda: sum(r["program"] == "neo4j" for r in self.runs()) >= self.process.starts \
            and self.process.alive()
        real_kill = self.process.kill

        def kill():
            self.server.killed = True
            self.server.events.append(("killed",))
            real_kill()

        self.process.kill = kill
        self.manager = Manager(self.settings, process=self.process,
                               graph_factory=lambda password: FakeGraph(self.server, password))
        self.release = Release(release_folder(self.tmp))
        self.app = build_app(self.settings, self.manager, self.release)
        self.app.state.keyset = self.keys.keyset()
        from fastapi.testclient import TestClient

        self.client = TestClient(self.app, raise_server_exceptions=False)

    def close(self) -> None:
        self.manager.shutdown()
        self.client.close()
        self.app.state.executor.shutdown(wait=False, cancel_futures=True)
        self._env.__exit__(None, None, None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    # -------------------------------------------------------------- driving it

    def control(self, **values) -> None:
        with open(os.path.join(self.bin_dir, "control.json"), "w", encoding="utf-8") as handle:
            json.dump(values, handle)

    def runs(self) -> list[dict]:
        """The fake programs' runs: program, argv, env (and conf for the server)."""
        try:
            with open(os.path.join(self.bin_dir, "runs.jsonl"), encoding="utf-8") as handle:
                return [json.loads(line) for line in handle]
        except OSError:
            return []

    def assign(self, document: dict | str, *, csv: bool = True) -> None:
        if csv and isinstance(document, dict) and document.get("state") == "assigned":
            write_csv(self.slot_dir, document.get("import", {}).get("dir", "csv-1"), document.get("build_id", BUILD_A))
        write_assignment(self.slot_dir, document)
        self.manager.step()

    def query(self, body: dict | None = None, *, caller: str = "query-api", token: str | None = None,
              assertion: str | None = None, headers: dict | None = None, raw: bytes | None = None):
        sent = dict(headers or {})
        if assertion is None and caller is not None:
            assertion = self.keys.assertion(caller)
        if assertion is not None:
            sent["X-IFP-Assertion"] = assertion
        if token is None and caller is not None:
            token = self.keys.session()
        if token:
            sent["Authorization"] = f"Bearer {token}"
        if raw is None:
            if body is None:
                body = {"template_id": "risk/fund_holdings", "parameters": {"fund": "FND-1"}, "build_id": BUILD_A}
            raw = json.dumps(body).encode()
        return self.client.post("/v1/run", content=raw, headers=sent)

    def status(self, caller: str = "projection-builder"):
        return self.client.get("/v1/status", headers={"X-IFP-Assertion": self.keys.assertion(
            caller, method="GET", path="/v1/status")})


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
