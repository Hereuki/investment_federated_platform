"""What the unit tests share: a key volume as keys-init writes it, assertions and session tokens
signed with test keys, a release (hand-written compiled templates, export plans, caps), a slot
volume with an export folder and an assignment as the builder writes them, the fake Neo4j
programs (fake_neo4j.py), a fake Bolt client (FakeGraph), and a supervisor built in-process.

All keys are made fresh per test run in a temporary folder; nothing here is a real secret.
"""

from __future__ import annotations

import contextlib
import hashlib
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
AS_OF, KNOWN_AT = "2026-12-18", "2026-12-21T08:40:11Z"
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
        _write(os.path.join(root, "public", "keys.json"), json.dumps({"cell": cell, "keys": entries}).encode(), 0o444)

    def keyset(self) -> KeySet:
        return KeySet.load(self.root, cell=self.cell)

    def assertion(self, caller: str, audience: str = SLOT, method: str = "POST", path: str = "/v1/run", *,
                  cell: str | None = None) -> str:
        return AssertionSigner(caller, self.cell, self.private[(caller, "assertion")]).make(audience, method, path, cell=cell)

    def assertion_claims(self, caller: str, claims: dict) -> str:
        return _jws.encode("ifp-sa+jwt", f"{self.cell}.{caller}.assertion", claims, self.private[(caller, "assertion")])

    def session(self, **override) -> str:
        claims = session_claims(self.cell, **override)
        return _jws.encode("ifp-session+jwt", f"{self.cell}.session-service.session", claims,
                           self.private[("session-service", "session")])


def session_claims(cell: str = "eu", *, kind: str = "agent", **override) -> dict:
    now = int(time.time())
    sid = "ses_" + secrets.token_hex(16)
    base = {
        "iss": "session-service", "cell": cell, "region": cell.upper(),
        "aud": ["query-api", "llm-gateway", "graph-slot", "catalog-api", "audit-service"],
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
                    holder=None, run=None, aud=["graph-slot"], exp=now + 900)
    elif kind == "system":
        base.update(sub="system:sys-sample-dashboard", sub_type="system", roles=[], agent=None,
                    projection="ops", contract="sys-sample-dashboard", holder="sys-sample-dashboard",
                    wall_scope=f"{cell}-public", walls=[],
                    aud=["systems-query", "graph-slot", "catalog-api", "audit-service"])
    elif kind == "steward":
        base.update(agent=None, projection=None, contract="steward", holder=None, roles=["data-steward"],
                    wall_scope=f"{cell}-public", walls=[], purpose="stewardship",
                    aud=["steward-query", "neo4j-steward", "catalog-api", "audit-service"])
        base["flags"] = dict(base["flags"], steward=True)
    flags = override.pop("flags", None)
    base.update(override)
    if flags:
        base["flags"] = dict(base["flags"], **flags)
    return base


# ------------------------------------------------------------------ the release (hand-written)

B = ("MATCH (_b:Build {buildId: $_build_id, projection: $_projection, wallScope: $_wall_scope, "
     "region: $_region})\n")
ENTITY = [{"name": "fund", "encoder": "entity", "scale": None}]


def _t(kind="graph", cypher=None, params=(), **more):
    doc = {"kind": kind, "engines": ["neo4j"], "cypher": cypher, "cypher_parameters": list(params),
           "deny": kind != "graph", "node_cap": None, "size_rule": None, "traversal": None, "algorithm": None}
    doc.update(more)
    return doc


ALGO = {"name": "wcc", "subgraph": "supply", "parameters": {}, "max_iterations": None, "max_levels": None,
        "random_seed": 42, "concurrency": 1, "count": B + "RETURN 5 AS nodes, 4 AS relationships // COUNT",
        "project": B + "WITH gds.graph.project($_graph, _b, null) AS g RETURN g.nodeCount // PROJECT",
        "estimate": "CALL gds.wcc.stream.estimate($_graph, {}) YIELD bytesMax RETURN bytesMax // ESTIMATE",
        "stream": "CALL gds.wcc.stream($_graph) YIELD nodeId RETURN 'n1' AS id, 1 AS component // STREAM"}
# A stream-only similarity (generated-layout.md 4.4): the size-rule count, then the stream alone;
# no projection, no estimate, no $_graph.
SIMILAR = {"name": "jaccard", "subgraph": "supply", "parameters": {"k": 10}, "max_iterations": None, "max_levels": None,
           "random_seed": 42, "concurrency": 1, "project": None, "estimate": None,
           "count": B + "MATCH (c:Issuer) WHERE NOT c.id IN $deny WITH count(c) AS nodes RETURN nodes, 4 AS relationships // COUNT",
           "stream": B + "MATCH (a:Issuer {id: $node}) WHERE NOT a.id IN $deny RETURN 'n1' AS id, 1 AS score // STREAM"}
NODE = [{"name": "node", "encoder": "entity", "scale": None}]
TEMPLATES = {
    "risk/fund_holdings": _t(cypher=B + "MATCH (f:Fund {id: $fund}) RETURN f.id AS fund ORDER BY fund LIMIT 101", params=ENTITY),
    "risk/counts": _t(cypher=B + "RETURN $n AS n, $flag AS flag, $ratio AS ratio",
                      params=[{"name": "n", "encoder": "integer"}, {"name": "flag", "encoder": "boolean"},
                              {"name": "ratio", "encoder": "decimal", "scale": 2}]),
    "risk/reach": _t("traversal", params=[{"name": "issuer", "encoder": "entity"}], node_cap=10,
                     traversal={"form": "stepwise", "seed": "issuer", "frontier_column": "node",
                                "step": B + "MATCH (a)-[:SUPPLIES]->(x) WHERE a.id IN $_frontier AND NOT x.id IN $_visited "
                                            "AND NOT x.id IN $deny RETURN x.id AS node // STEP"}),
    "risk/reach_capped": _t("traversal", params=[{"name": "issuer", "encoder": "entity"}], node_cap=3,
                            traversal={"form": "stepwise", "seed": "issuer", "frontier_column": "node",
                                       "step": B + "RETURN 1 // STEP"}),
    "risk/reach_slow": _t("traversal", params=[{"name": "issuer", "encoder": "entity"}], node_cap=100,
                          traversal={"form": "stepwise", "seed": "issuer", "frontier_column": "node",
                                     "step": B + "RETURN 1 // STEP SLOWSTEP"}),
    "risk/bounded_slow": _t("traversal", cypher=B + "RETURN 1 // SLOW", params=[{"name": "issuer", "encoder": "entity"}],
                            node_cap=100, traversal={"form": "bounded", "seed": "issuer", "frontier_column": None, "step": None}),
    "risk/communities": _t("algorithm", node_cap=1000, size_rule={"max_nodes": 100, "max_relationships": 100}, algorithm=ALGO),
    "risk/communities_small_rule": _t("algorithm", node_cap=1000, size_rule={"max_nodes": 3, "max_relationships": 100},
                                      algorithm=ALGO),
    "risk/communities_oom": _t("algorithm", node_cap=1000, size_rule={"max_nodes": 100, "max_relationships": 100},
                               algorithm=dict(ALGO, estimate="CALL x // OOM")),
    "risk/communities_slow": _t("algorithm", node_cap=1000, size_rule={"max_nodes": 100, "max_relationships": 100},
                                algorithm=dict(ALGO, stream="CALL x // HANG")),
    "risk/similar_neighbours": _t("algorithm", params=NODE, node_cap=1000,
                                  size_rule={"max_nodes": 100, "max_relationships": 100}, algorithm=SIMILAR),
    "risk/similar_embedding": _t("algorithm", params=NODE, node_cap=1000,
                                 size_rule={"max_nodes": 100, "max_relationships": 100},
                                 algorithm=dict(SIMILAR, name="cosine", parameters={"k": 10})),
    "risk/similar_small_rule": _t("algorithm", params=NODE, node_cap=1000,
                                  size_rule={"max_nodes": 3, "max_relationships": 100}, algorithm=SIMILAR),
    "risk/similar_over_cap": _t("algorithm", params=NODE, node_cap=4,
                                size_rule={"max_nodes": 100, "max_relationships": 100}, algorithm=SIMILAR),
    "risk/similar_slow": _t("algorithm", params=NODE, node_cap=1000, size_rule={"max_nodes": 100, "max_relationships": 100},
                            algorithm=dict(SIMILAR, stream=B + "RETURN 1 // HANG")),
    "risk/slow": _t(cypher=B + "RETURN 1 AS one // SLOW"),
    "risk/hang": _t(cypher=B + "RETURN 1 AS one // HANG"),
    "risk/neverends": _t(cypher=B + "RETURN 1 AS one // NEVERENDS"),
    "risk/write": _t(cypher=B + "CREATE (:X) // WRITE"),
    "risk/big": _t(cypher=B + "RETURN 1 AS one // BIG"),
    "risk/node": _t(cypher=B + "RETURN _b // NODE"),
    "risk/broken": _t(cypher=B + "RETURN 1 AS one // BROKEN"),
    "risk/repoint": _t(cypher=B + "RETURN 1 AS one // REPOINT"),
    "risk/no_neo4j_form": {"kind": "graph", "engines": [], "cypher": None},
    "client/mandate_profile": _t(cypher=B + "RETURN 1 AS one"),
    "sys-sample-dashboard/funds_by_domicile": _t(cypher=B + "RETURN 1 AS one"),
    "_platform/build_node": _t(cypher=B + "RETURN _b.buildId, _b.projection, _b.wallScope, _b.region, _b.asOf, _b.knownAt // BUILDNODE"),
    "_platform/publish_counts": _t(cypher=B + "MATCH (n) RETURN count(n) AS nodes"),
    "_platform/write_probe": _t(cypher=B + "CREATE (:IfpWriteProbe) // WRITEPROBE"),
}

EXPORT_FILES = {"nodes_Build.csv": "buildId,projection,wallScope,region,asOf:date,knownAt:datetime\n",
                "nodes_Fund.csv": "id:ID,name\nFND-1,Fund one\n", "nodes_Holding.csv": "id:ID\nHLD-1\n",
                "rels_HELD_IN.csv": ":START_ID,:END_ID\nHLD-1,FND-1\n"}


def export_plan(projection: str) -> dict:
    return {"projection": projection, "version": "1.0.0",
            "nodes": [{"build_table": "n_fund", "label": "Fund", "file": "nodes_Fund.csv"},
                      {"build_table": "n_holding", "label": "Holding", "file": "nodes_Holding.csv"}],
            "relationships": [{"build_table": "e_held_in", "type": "HELD_IN", "file": "rels_HELD_IN.csv"}],
            "build_node": {"build_table": "build_identity", "label": "Build", "file": "nodes_Build.csv"},
            "import": {"threads": 1}, "constraints": [{"label": "Fund", "property": "id", "kind": "unique"},
                                                      {"label": "Holding", "property": "id", "kind": "unique"}],
            "fastrp": {"property": "_fastrp", "embedding_dimension": 256, "random_seed": 42, "concurrency": 1,
                       "node_labels": "all", "relationship_types": "all"}}


PLAN_LABEL_MAP = {
    "classes": {
        "ifp:Fund": {"label": "Fund", "properties": {"ifp:name": {"property": "name", "type": "string"}}},
        "ifp:Holding": {"label": "Holding", "properties": {
            "ifp:weight": {"property": "weight", "type": "decimal", "scale": 4}}},
    },
    "relations": {"ifp:holds": {"type": "HOLDS", "from": "ifp:Fund", "to": "ifp:Holding"}},
}


def release_folder(root: str, budget: int = 2) -> tuple[str, str]:
    """(generated folder, policy file)."""
    folder = os.path.join(root, "generated")
    for template_id, document in TEMPLATES.items():
        contract, operation = template_id.split("/")
        os.makedirs(os.path.join(folder, "templates", contract), exist_ok=True)
        with open(os.path.join(folder, "templates", contract, operation + ".json"), "w", encoding="utf-8") as handle:
            json.dump(dict(document, contract=contract, operation=operation), handle)
    os.makedirs(os.path.join(folder, "builder"))
    for projection in ("risk", "ops"):
        with open(os.path.join(folder, "builder", f"{projection}.export.json"), "w", encoding="utf-8") as handle:
            json.dump(export_plan(projection), handle)
    # Query plans (branch 56b): a small label map and the vocabulary of the contract "risk".
    os.makedirs(os.path.join(folder, "graph"), exist_ok=True)
    with open(os.path.join(folder, "graph", "label_map.json"), "w", encoding="utf-8") as handle:
        json.dump(PLAN_LABEL_MAP, handle)
    os.makedirs(os.path.join(folder, "plans"), exist_ok=True)
    from ifp_common import query_plan

    vocab = query_plan.vocabulary(PLAN_LABEL_MAP, ["ifp:Fund", "ifp:Holding"], ["ifp:holds"],
                                  ["ifp:Fund", "ifp:Holding"], contract="risk")
    with open(os.path.join(folder, "plans", "risk.json"), "w", encoding="utf-8") as handle:
        json.dump(vocab, handle)
    with open(os.path.join(folder, "plans", "ops.json"), "w", encoding="utf-8") as handle:
        json.dump(dict(vocab, contract="risk"), handle)          # names another contract: left out
    policy = os.path.join(root, "data.json")
    with open(policy, "w", encoding="utf-8") as handle:
        json.dump({"caps": {"graph_budget_seconds": budget, "build_row_cap": 50000}}, handle)
    return folder, policy


# ------------------------------------------------------------------ the slot volume

def write_export(slot_dir: str, build_id: str = BUILD_A, *, extra: str | None = None, tamper: str | None = None,
                 wall_scope: str = "eu-m001", projection: str = "risk", manifest_name: str = "_manifest.json",
                 entry_key: str = "name") -> str:
    """export/ as the builder writes it (projection-builder's app/graph.py, write_export): the
    plan's files, then _manifest.json with the builder's members around the two the supervisor
    reads (each entry's `name` and `sha256`). Returns the manifest's SHA-256. `manifest_name` and
    `entry_key` write another form, for the refusals."""
    folder = os.path.join(slot_dir, "export")
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    files = []
    for name, text in EXPORT_FILES.items():
        if name == "nodes_Build.csv":
            text += f"{build_id},{projection},{wall_scope},EU,{AS_OF},{KNOWN_AT}\n"
        data = text.encode()
        with open(os.path.join(folder, name), "wb") as handle:
            handle.write(data)
        kind = "nodes" if name.startswith("nodes_") else "relationships"
        files.append({entry_key: name, "sha256": hashlib.sha256(data).hexdigest(), "kind": kind,
                      "rows": data.count(b"\n") - 1,
                      ("label" if kind == "nodes" else "type"): name.split("_", 1)[1][:-4]})
    if extra:
        with open(os.path.join(folder, extra), "w") as handle:
            handle.write("x\n")
    raw = json.dumps({"version": 1, "build_id": build_id, "projection": projection, "export_plan_version": "1.0.0",
                      "derived_plan": False, "files": files, "unscaled": []}, sort_keys=True).encode()
    with open(os.path.join(folder, manifest_name), "wb") as handle:
        handle.write(raw)
    if tamper:
        with open(os.path.join(folder, tamper), "a") as handle:
            handle.write("tampered\n")
    return hashlib.sha256(raw).hexdigest()


def assignment_doc(generation: int, build_id: str = BUILD_A, *, slot_no: int = 3, state: str = "assigned",
                   password: str = PASSWORD, manifest_sha256: str = "0" * 64, **override) -> dict:
    if state == "idle":
        return {"version": 2, "engine": "neo4j", "generation": generation, "slot_no": slot_no, "state": "idle"}
    document = {
        "version": 2, "engine": "neo4j", "generation": generation, "slot_no": slot_no, "state": "assigned",
        "build_id": build_id, "projection": "risk", "contract": "risk", "wall_scope": "eu-m001", "region": "EU",
        "time_pair": {"as_of": AS_OF, "known_at": KNOWN_AT},
        "export": {"folder": "export", "manifest_sha256": manifest_sha256},
        "neo4j": {"password": password}, "assigned_at": "2026-12-21T08:41:30Z",
    }
    document.update(override)
    return document


def write_assignment(slot_dir: str, document: dict | str) -> None:
    text = document if isinstance(document, str) else json.dumps(document)
    temporary = os.path.join(slot_dir, "assignment.json.tmp")
    with open(temporary, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(temporary, os.path.join(slot_dir, "assignment.json"))


# ------------------------------------------------------------------ the fake Bolt client

class FakeServer:
    """What the fake Bolt clients of one test share."""

    def __init__(self):
        self.identity = [[BUILD_A, "risk", "eu-m001", "EU", AS_OF, "2026-12-21T08:40:11.000000000Z"]]
        self.events: list[tuple] = []
        self.runs: list[dict] = []
        self.dropped: list[str] = []
        self.catalog: set[str] = set()
        self.terminated: list[str] = []
        self.read_only = True
        self.check_error = False
        self.block: dict[str, threading.Event] = {}
        self.fail: set[str] = set()
        self.repoint_hook = None
        self.killed = False
        self.chain = {"ISS-1": ["ISS-2"], "ISS-2": ["ISS-3", "ISS-4"], "ISS-3": ["ISS-5"], "ISS-4": [], "ISS-5": []}
        self.up = lambda: True
        self.explain_type = "r"            # what EXPLAIN reports for a compiled plan (branch 56b)

    def wait_block(self, name: str) -> None:
        event = self.block.get(name)
        if event is not None:
            event.wait(30)


class FakeTx:
    def __init__(self, server: FakeServer, run_id: str, timeout: float):
        self.server, self.run_id, self.timeout = server, run_id, timeout

    def query(self, text, parameters):
        from supervisor import graph as g

        server = self.server
        server.runs.append({"text": text, "parameters": dict(parameters), "timeout": self.timeout, "run_id": self.run_id})
        if "BUILDNODE" in text or text.startswith("MATCH (b:Build) RETURN"):
            if server.check_error:
                raise g.RunFailed("Neo.TransientError.General.Unknown")
            return ["buildId", "projection", "wallScope", "region", "asOf", "knownAt"], [list(r) for r in server.identity]
        if "SLOWSTEP" in text:
            if self.timeout < 0.7:
                time.sleep(self.timeout)
                raise g.RunTimeout()
            time.sleep(0.6)
            return ["node"], [["N-" + secrets.token_hex(3)]]
        if "STEP" in text:
            if "$_frontier" not in text:   # reach_capped: every step reaches two new nodes
                return ["node"], [["N-" + secrets.token_hex(3)], ["N-" + secrets.token_hex(3)]]
            nodes = [x for f in parameters["_frontier"] for x in server.chain.get(f, [])
                     if x not in parameters["_visited"] and x not in parameters["deny"]]
            return ["node"], [[x] for x in nodes]
        if "SLOW" in text:
            time.sleep(min(self.timeout, 1.0))
            raise g.RunTimeout()
        if "HANG" in text or "NEVERENDS" in text:
            end = time.time() + 30
            while time.time() < end:
                if "HANG" in text and self.run_id in server.terminated:
                    raise g.RunTimeout()
                if "NEVERENDS" in text and server.killed:
                    raise g.RunFailed("ServiceUnavailable")
                time.sleep(0.05)
            raise g.RunFailed("never")
        if "OOM" in text:
            raise g.TooLarge()
        if "WRITE" in text:
            raise g.WriteRefused("Neo.ClientError.General.WriteOnReadOnlyAccessDatabase")
        if "BIG" in text:
            raise g.ResultTooLarge()
        if "NODE" in text:
            raise g.ResultNotScalar("Node")
        if "BROKEN" in text:
            raise g.RunFailed("Neo.DatabaseError.General.UnknownError")
        if "REPOINT" in text and server.repoint_hook:
            server.repoint_hook()
        if "COUNT" in text:
            return ["nodes", "relationships"], [[5, 4]]
        if "PROJECT" in text:
            server.catalog.add(parameters["_graph"])
            return ["nodeCount"], [[5]]
        if "ESTIMATE" in text:
            return ["bytesMax"], [[1000]]
        if "STREAM" in text:
            return ["id", "component"], [["n1", 1]]
        return ["build_id", "names"], [[parameters["_build_id"], sorted(parameters)]]


class FakeGraph:
    def __init__(self, server: FakeServer, password: str):
        self.server, self.password = server, password
        server.events.append(("connect",))

    def close(self):
        self.server.events.append(("close",))

    def ping(self):
        return self.server.up()

    def create_constraints(self, constraints, timeout):
        self.server.events.append(("constraints", tuple(constraints)))
        self.server.wait_block("constraints")
        if "constraints" in self.server.fail:
            raise RuntimeError("constraints")

    def fastrp(self, labels, settings):
        self.server.events.append(("fastrp", tuple(labels), settings["property"], settings["random_seed"]))
        if "fastrp" in self.server.fail:
            raise RuntimeError("fastrp")
        return len(labels)

    def read(self, text, parameters, timeout=10.0):
        self.server.events.append(("check",))
        if "check" in self.server.fail:
            raise RuntimeError("check")
        return FakeTx(self.server, "ifp_check", timeout).query(text, parameters)

    def write_refused(self, text="CREATE (:IfpWriteProbe)", parameters=None):
        self.server.events.append(("write_probe",))
        return self.server.read_only

    @contextlib.contextmanager
    def transaction(self, run_id, timeout, max_bytes):
        yield FakeTx(self.server, run_id, timeout)

    def explain_read_only(self, text, parameters, timeout=5.0):
        from supervisor import graph as g

        self.server.events.append(("explain", text))
        if self.server.explain_type != "r":
            raise g.NotReadOnly()

    def terminate(self, run_id):
        self.server.terminated.append(run_id)
        return 1

    def drop_graph(self, name):
        self.server.dropped.append(name)
        self.server.catalog.discard(name)

    def graph_exists(self, name):
        return name in self.server.catalog


# ------------------------------------------------------------------ the environment

SLOT_ENV = {"IFP_CELL": "eu", "IFP_REGION": "EU", "IFP_SERVICE": SLOT, "NEO4J_MODE": "slot", "SLOT_NO": "03"}


@contextlib.contextmanager
def environment(values: dict):
    prefixes = ("IFP_", "NEO4J_", "SLOT_", "RUN_", "QUERY_", "SWEEP_")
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


def conf_template() -> str:
    for candidate in ("/opt/ifp/neo4j-slot/neo4j.conf",
                      os.path.join(HERE, "..", "..", "..", "deploy", "images", "neo4j-slot", "neo4j.conf")):
        if os.path.isfile(candidate):
            return candidate
    raise FileNotFoundError("neo4j.conf")


class Supervisor:
    """A supervisor built in-process around the fake programs and the fake Bolt client. The
    manager's threads are not started: a test calls step() to make one round happen."""

    def __init__(self, env: dict | None = None, *, budget: int = 2, processors: int = 4):
        from supervisor.app import build_app
        from supervisor.manager import Manager
        from supervisor.neo4j_process import Neo4jProcess
        from supervisor.release import Release
        from supervisor.settings import Settings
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
                       "NEO4J_START_TIMEOUT_SECONDS": "5", "QUERY_TIMEOUT_SECONDS": "2",
                       "RUN_CONFIRM_SECONDS": "1"})
        values.update(env or {})
        self._env = environment(values)
        self._env.__enter__()
        self.settings = load(Settings)
        for program in ("neo4j", "neo4j-admin"):
            wrapper = os.path.join(self.bin_dir, program)
            with open(wrapper, "w", encoding="utf-8") as handle:
                handle.write(f'#!/bin/sh\nexec {sys.executable} {os.path.join(HERE, "fake_neo4j.py")} "$0" "$@"\n')
            os.chmod(wrapper, 0o755)
        self.process = Neo4jProcess(data_dir=self.data_dir, conf_template=conf_template(),
                                    heap_mb=self.settings.neo4j_heap_mb, pagecache_mb=self.settings.neo4j_pagecache_mb,
                                    neo4j_home=self.tmp, bin_dir=self.bin_dir,
                                    run_dir=os.path.join(self.tmp, "neo4j-run"), processors=processors)
        self.server = FakeServer()
        self.server.up = lambda: sum(r["program"] == "neo4j" for r in self.runs()) >= self.process.starts \
            and self.process.alive()
        real_kill = self.process.kill

        def kill():
            self.server.killed = True
            self.server.events.append(("killed",))
            real_kill()

        self.process.kill = kill
        generated, policy = release_folder(self.tmp, budget)
        self.release = Release(generated, policy)
        self.manager = Manager(self.settings, self.release, process=self.process,
                               graph_factory=lambda password: FakeGraph(self.server, password))
        self.started_at = time.time()
        self.app = build_app(self.settings, self.manager, self.release, started_at=self.started_at)
        self.app.state.keyset = self.keys.keyset()
        from fastapi.testclient import TestClient

        self.client = TestClient(self.app, raise_server_exceptions=False)

    def restart_http(self, started_at: float) -> None:
        """The HTTP side built again with a chosen start time (the window of the former slot
        audience, tokens.md 3.2), over the same manager, release and keys."""
        from fastapi.testclient import TestClient
        from supervisor.app import build_app

        self.client.close()
        self.app.state.executor.shutdown(wait=False, cancel_futures=True)
        self.started_at = started_at
        self.app = build_app(self.settings, self.manager, self.release, started_at=started_at)
        self.app.state.keyset = self.keys.keyset()
        self.client = TestClient(self.app, raise_server_exceptions=False)

    def restart_container(self) -> None:
        """The container stopped and started again (docker restart, compose down then up): the
        supervisor ends (Neo4j stopped), a new process and manager start over the same SLOT_DIR and
        data volume, with nothing in memory; the HTTP side is built again over them."""
        from fastapi.testclient import TestClient
        from supervisor.app import build_app
        from supervisor.manager import Manager
        from supervisor.neo4j_process import Neo4jProcess

        self.manager.shutdown()
        self.client.close()
        self.app.state.executor.shutdown(wait=False, cancel_futures=True)
        old = self.process
        self.process = Neo4jProcess(data_dir=self.data_dir, conf_template=old.conf_template,
                                    heap_mb=old.heap_mb, pagecache_mb=old.pagecache_mb, neo4j_home=self.tmp,
                                    bin_dir=self.bin_dir, run_dir=old.run_dir, processors=4)
        self.server.events.clear()
        self.manager = Manager(self.settings, self.release, process=self.process,
                               graph_factory=lambda password: FakeGraph(self.server, password))
        self.app = build_app(self.settings, self.manager, self.release, started_at=time.time())
        self.app.state.keyset = self.keys.keyset()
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

    def control(self, **values) -> None:
        with open(os.path.join(self.bin_dir, "control.json"), "w", encoding="utf-8") as handle:
            json.dump(values, handle)

    def runs(self) -> list[dict]:
        try:
            with open(os.path.join(self.bin_dir, "runs.jsonl"), encoding="utf-8") as handle:
                return [json.loads(line) for line in handle]
        except OSError:
            return []

    def assign(self, document: dict | str, *, export: bool = True) -> None:
        if export and isinstance(document, dict) and document.get("state") == "assigned":
            sha = write_export(self.slot_dir, document.get("build_id", BUILD_A),
                               wall_scope=document.get("wall_scope", "eu-m001"),
                               projection=document.get("projection", "risk"))
            if document["export"]["manifest_sha256"] == "0" * 64:
                document = dict(document, export=dict(document["export"], manifest_sha256=sha))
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

    def plan(self, body: dict | None = None, *, caller: str = "query-api", token: str | None = None,
             raw: bytes | None = None):
        """POST /v1/plan (branch 56b)."""
        sent = {"X-IFP-Assertion": self.keys.assertion(caller, path="/v1/plan")}
        sent["Authorization"] = f"Bearer {token or self.keys.session()}"
        if raw is None:
            if body is None:
                body = {"plan": {"start": {"class": "Fund"}}, "build_id": BUILD_A, "deny": []}
            raw = json.dumps(body).encode()
        return self.client.post("/v1/plan", content=raw, headers=sent)

    def status(self, caller: str = "projection-builder"):
        return self.client.get("/v1/status", headers={"X-IFP-Assertion": self.keys.assertion(
            caller, method="GET", path="/v1/status")})


@contextlib.contextmanager
def captured_stdout():
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        yield buffer


def java_processes() -> list[str]:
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
