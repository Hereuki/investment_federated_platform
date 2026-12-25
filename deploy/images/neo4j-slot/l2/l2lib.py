"""What the L2 jobs of ifp/neo4j-slot share (compose.l2.yaml): the test keys, the signed
credentials, and the hand-made fixture builds as the builder (branch 44) will write them: the
CSV files of the export plan in export/ of the slot's sub-path, export/_manifest.json, then
assignment.json by rename (tokens.md 6.1).

    python /opt/ifp/l2/l2lib.py keys /keys /slots      the keys job: keys and the slot's sub-path

Every key and password here is a TEST value of the throw-away project ifp-t42.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import secrets
import shutil
import sys
import time

sys.path.insert(0, "/opt/ifp")

from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402

CELL = "eu"
IDENTITIES = ("query-api", "systems-query", "xregion-query", "projection-builder", "agent-risk-m001", "tick-ingest")
SLOT = "neo4j-slot-03"
SLOT_HOST = "neo4j-slot-03-eu"
BUILD_A = "b_" + "a1" * 16
BUILD_B = "b_" + "b2" * 16
PASSWORD_A = "l2-neo4j-password-aaaaaaaaaaaaaaaaaaaaaaaaaa"
PASSWORD_B = "l2-neo4j-password-bbbbbbbbbbbbbbbbbbbbbbbbbb"
AS_OF, KNOWN_AT = "2026-12-18", "2026-12-21T08:40:11Z"


def _write(path: str, data: bytes, mode: int) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "wb") as handle:
        handle.write(data)
    os.chmod(path + ".tmp", mode)
    os.replace(path + ".tmp", path)


def make_keys(root: str) -> None:
    entries = []
    for identity, use in [(i, "assertion") for i in IDENTITIES] + [("session-service", "session")]:
        key = Ed25519PrivateKey.generate()
        pem = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        _write(os.path.join(root, "public", use, f"{identity}.pub"), pem, 0o444)
        private = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption())
        _write(os.path.join(root, "private", f"{identity}.{use}.pem"), private, 0o400)
        entries.append({"kid": f"{CELL}.{identity}.{use}", "use": use, "identity": identity, "file": f"{use}/{identity}.pub"})
    _write(os.path.join(root, "public", "keys.json"), json.dumps({"cell": CELL, "keys": entries}).encode(), 0o444)


class Credentials:
    def __init__(self, root: str = "/keys"):
        self.root = root

    def _key(self, identity: str, use: str):
        with open(os.path.join(self.root, "private", f"{identity}.{use}.pem"), "rb") as handle:
            return serialization.load_pem_private_key(handle.read(), password=None)

    def assertion(self, caller: str = "query-api", audience: str = SLOT, method: str = "POST", path: str = "/v1/run") -> str:
        from ifp_common.assertion import AssertionSigner

        return AssertionSigner(caller, CELL, self._key(caller, "assertion")).make(audience, method, path)

    def session(self, kind: str = "agent", **override) -> str:
        from ifp_common import _jws

        now = int(time.time())
        sid = "ses_" + secrets.token_hex(16)
        claims = {
            "iss": "session-service", "cell": CELL, "region": "EU",
            "aud": ["query-api", "llm-gateway", "ontop-slot", "catalog-api", "audit-service"],
            "sid": sid, "jti": sid, "kind": kind,
            "sub": "person:7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10", "sub_type": "person",
            "roles": ["risk-analyst"], "agent": "risk", "projection": "risk", "contract": "risk",
            "holder": "agent-risk-m001", "wall_scope": "eu-m001", "walls": ["M-EU-001"],
            "all_walls": False, "purpose": "risk_oversight", "run": "run_" + secrets.token_hex(16),
            "cnv": None, "trn": None, "qh": None, "tp": {"mode": "latest"},
            "flags": {"steward": False, "oversight": False, "aggregate_only": False,
                      "all_walls_basis": None, "approval_id": None, "all_walls_exp": None},
            "pdi": "d5b7c9e1-2f4a-4c6e-8b0d-1f3a5c7e9b2d", "iat": now, "nbf": now, "exp": now + 600,
        }
        if kind == "build_test":
            claims.update(sub="service:projection-builder", sub_type="service", roles=[], agent=None, holder=None,
                          run=None, aud=["ontop-slot"], exp=now + 900)
        claims.update(override)
        return _jws.encode("ifp-session+jwt", f"{CELL}.session-service.session", claims,
                           self._key("session-service", "session"))


# ------------------------------------------------------------------ the fixture builds

def fixture(build: str) -> dict:
    """A small graph shaped like Risk: funds, portfolios, holdings, instruments, issuers and a
    supply chain ISS-01 -> ... -> ISS-06, with ISS-07 -> ISS-08 apart. Every node and
    relationship has `walls` and `residency`. Build B has other ids, another wall scope, one more
    fund, and is doctored for ONT-43: one node with a wall outside its walls, one with another
    residency."""
    tag = "A" if build == BUILD_A else "B"
    scope, wall = ("eu-m001", "M-EU-001") if tag == "A" else ("eu-m002", "M-EU-002")
    funds = [f"FND-{tag}-{i}" for i in range(1, 3 if tag == "A" else 4)]
    issuers = [f"ISS-{tag}-{i:02d}" for i in range(1, 9)]
    instruments = [f"INS-{tag}-{i:02d}" for i in range(1, 9)]
    tags = lambda: [wall, "EU"]  # noqa: E731
    nodes = {
        "Fund": [[f, f"Fund {f}", *tags()] for f in funds],
        "Portfolio": [[f"PRT-{f}", f"Portfolio of {f}", *tags()] for f in funds],
        "Issuer": [[i, f"Issuer {i}", *tags()] for i in issuers],
        "Instrument": [[s, f"Share of {issuers[n]}", *tags()] for n, s in enumerate(instruments)],
        "Holding": [],
    }
    rels = {"HAS_PORTFOLIO": [[f, f"PRT-{f}", 1.0, *tags()] for f in funds], "HELD_IN": [], "HOLDS": [],
            "ISSUED_BY": [[s, issuers[n], 1.0, *tags()] for n, s in enumerate(instruments)], "SUPPLIES": []}
    expected = {}
    for fn, f in enumerate(funds):
        rows = []
        for k in range(3):
            ins = instruments[(fn * 3 + k) % len(instruments)]
            hid = f"HLD-{f}-{ins}"
            weight = 1000 + 100 * k + fn          # a scaled integer (scale 2)
            nodes["Holding"].append([hid, weight, *tags()])
            rels["HELD_IN"].append([hid, f"PRT-{f}", 1.0, *tags()])
            rels["HOLDS"].append([hid, ins, 1.0, *tags()])
            rows.append([hid, f"Share of {issuers[instruments.index(ins)]}", weight])
        expected[f] = sorted(rows)
    for a, b in zip(issuers[:6], issuers[1:6]):
        rels["SUPPLIES"].append([a, b, 2.0, *tags()])
    rels["SUPPLIES"].append([issuers[6], issuers[7], 2.0, *tags()])
    if tag == "B":
        nodes["Issuer"][7][2] = "M-EU-999"        # a wall outside the build's walls
        nodes["Issuer"][6][3] = "US"              # another residency
    return {"nodes": nodes, "rels": rels, "funds": funds, "issuers": issuers, "scope": scope, "wall": wall,
            "expected_holdings": expected}


HEADERS = {"Fund": ["id:ID", "name"], "Portfolio": ["id:ID", "name"], "Issuer": ["id:ID", "name"],
           "Instrument": ["id:ID", "name"], "Holding": ["id:ID", "weightPct:long"]}


def _csv(header: list[str], rows: list[list]) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(sorted(rows))
    return buffer.getvalue().encode()


def write_build(slots_dir: str, build: str, generation: int, password: str, *, slot: str = SLOT) -> dict:
    """export/ (the files of the fixture export plan, sorted by id; then _manifest.json), then
    assignment.json by rename."""
    data = fixture(build)
    folder = os.path.join(slots_dir, slot, "export")
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    files = {"nodes_Build.csv": _csv(["buildId", "projection", "wallScope", "region", "asOf:date", "knownAt:datetime"],
                                     [[build, "risk", data["scope"], "EU", AS_OF, KNOWN_AT]])}
    for label, rows in data["nodes"].items():
        files[f"nodes_{label}.csv"] = _csv(HEADERS[label] + ["walls:string[]", "residency"], rows)
    for typ, rows in data["rels"].items():
        files[f"rels_{typ}.csv"] = _csv([":START_ID", ":END_ID", "weight:double", "walls:string[]", "residency"], rows)
    listed = []
    for name, raw in files.items():
        with open(os.path.join(folder, name), "wb") as handle:
            handle.write(raw)
        kind = "nodes" if name.startswith("nodes_") else "relationships"
        listed.append({"name": name, "sha256": hashlib.sha256(raw).hexdigest(), "kind": kind,
                       "rows": raw.count(b"\n") - 1, ("label" if kind == "nodes" else "type"): name.split("_", 1)[1][:-4]})
    # The builder's form (projection-builder app/graph.py, write_export): the supervisor reads
    # each entry's `name` and `sha256`; the other members are allowed and not read.
    manifest = json.dumps({"version": 1, "build_id": build, "projection": "risk", "export_plan_version": "1.0.0",
                           "derived_plan": False, "files": listed, "unscaled": []}, sort_keys=True).encode()
    with open(os.path.join(folder, "_manifest.json"), "wb") as handle:
        handle.write(manifest)
    document = {
        "version": 2, "engine": "neo4j", "generation": generation, "slot_no": int(slot[-2:]), "state": "assigned",
        "build_id": build, "projection": "risk", "contract": "risk", "wall_scope": data["scope"], "region": "EU",
        "time_pair": {"as_of": AS_OF, "known_at": KNOWN_AT},
        "export": {"folder": "export", "manifest_sha256": hashlib.sha256(manifest).hexdigest()},
        "neo4j": {"password": password}, "assigned_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    write_assignment(os.path.join(slots_dir, slot), document)
    return data


def write_assignment(slot_dir: str, document: dict) -> None:
    temporary = os.path.join(slot_dir, "assignment.json.tmp")
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(document, handle)
    os.replace(temporary, os.path.join(slot_dir, "assignment.json"))


if __name__ == "__main__":
    if sys.argv[1:2] == ["keys"]:
        make_keys(sys.argv[2])
        os.makedirs(os.path.join(sys.argv[3], SLOT), exist_ok=True)
        print("keys and the slot's sub-path written")
