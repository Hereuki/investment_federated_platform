"""Unit tests of the supervisor (api/ontop-supervisor.md, section 9). No Java: the child is a
small HTTP server on a loopback port. Run in the test stage of deploy/images/ontop/Dockerfile.
Case numbers are those of section 9."""

from __future__ import annotations

import http.server
import json
import os
import secrets
import socket
import tempfile
import threading
import time
import unittest

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

TMP = tempfile.mkdtemp(prefix="ontop-test-")
KEYS = os.path.join(TMP, "keys")
os.environ.update({
    "IFP_CELL": "eu", "IFP_REGION": "EU", "IFP_SERVICE": "ontop-slot-03", "IFP_KEYS_DIR": KEYS,
    "ONTOP_MODE": "slot", "SLOT_NO": "03", "SERVING_DB_HOST": "serving-db-eu",
})

from fastapi.testclient import TestClient  # noqa: E402

from ifp_common.assertion import HEADER, AssertionSigner  # noqa: E402
from ifp_common.keys import KeySet  # noqa: E402
from ifp_common.session import sign_session_token  # noqa: E402
from supervisor import child as child_module  # noqa: E402
from supervisor.app import build_app  # noqa: E402
from supervisor.manager import Manager  # noqa: E402
from supervisor.settings import Settings  # noqa: E402

BUILD = "b_" + "2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e"
OTHER_BUILD = "b_" + "0" * 32
IDENTITIES = ("query-api", "agent-risk-m001", "projection-builder", "steward-query")
SIGNERS: dict[str, AssertionSigner] = {}


def _write(path: str, data: bytes, mode: int) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(data)
    os.chmod(path, mode)


def _make_keys() -> None:
    entries = []
    pem = serialization.PublicFormat.SubjectPublicKeyInfo
    for identity in IDENTITIES:
        key = Ed25519PrivateKey.generate()
        SIGNERS[identity] = AssertionSigner(identity, "eu", key)
        _write(f"{KEYS}/public/assertion/{identity}.pub", key.public_key().public_bytes(serialization.Encoding.PEM, pem), 0o444)
        entries.append({"kid": f"eu.{identity}.assertion", "use": "assertion", "identity": identity,
                        "file": f"assertion/{identity}.pub"})
    session_key = Ed25519PrivateKey.generate()
    _write(f"{KEYS}/own/session.key", session_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()), 0o400)
    _write(f"{KEYS}/public/session/session-service.pub",
           session_key.public_key().public_bytes(serialization.Encoding.PEM, pem), 0o444)
    entries.append({"kid": "eu.session-service.session", "use": "session", "identity": "session-service",
                    "file": "session/session-service.pub"})
    _write(f"{KEYS}/public/keys.json", json.dumps({"cell": "eu", "keys": entries}).encode(), 0o444)


_make_keys()


def session(**changes) -> str:
    now = int(time.time())
    claims = {
        "aud": ["query-api", "ontop-slot"], "sid": "ses_" + secrets.token_hex(16), "kind": "agent",
        "sub": "person:p-0001", "sub_type": "person", "roles": ["risk_analyst"], "agent": "risk",
        "projection": "risk", "contract": "risk", "holder": "agent-risk-m001", "wall_scope": "eu-m001",
        "region": "EU", "purpose": "risk_review", "run": None, "cnv": None, "trn": None, "qh": None,
        "tp": {"mode": "latest"}, "pdi": "pdi-test",
        "flags": {"steward": False, "oversight": False, "aggregate_only": False,
                  "all_walls_basis": None, "approval_id": None, "all_walls_exp": None},
        "iat": now, "nbf": now, "exp": now + 600,
    }
    claims.update(changes)
    return sign_session_token(claims)


def build_test_session() -> str:
    return session(kind="build_test", sub="service:projection-builder", sub_type="service", roles=[],
                   agent=None, holder=None, aud=["ontop-slot"], purpose="build_test")


# ------------------------------------------------------------------ the fake child


class FakeOntop(http.server.BaseHTTPRequestHandler):
    ask_answer = True
    queries: list[str] = []
    RESULT = {"head": {"vars": ["x"]}, "results": {"bindings": [{"x": {"type": "literal", "value": "1"}}]}}

    def do_POST(self):  # noqa: N802
        text = self.rfile.read(int(self.headers["Content-Length"])).decode()
        if "\nASK" in text:
            body = {"head": {}, "boolean": FakeOntop.ask_answer}
        else:
            FakeOntop.queries.append(text)
            body = FakeOntop.RESULT
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/sparql-results+json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class FakeChild:
    def __init__(self):
        self.server = None
        self.started = []

    def start(self, a):
        self.stop()
        self.started.append(a.generation)
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", child_module.CHILD_PORT), FakeOntop)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def alive(self):
        return self.server is not None

    def stop(self):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.server = None


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ------------------------------------------------------------------ tests


class SlotTest(unittest.TestCase):
    def setUp(self):
        child_module.CHILD_PORT = _free_port()
        self.slot_dir = tempfile.mkdtemp(dir=TMP)
        self.generated = tempfile.mkdtemp(dir=TMP)
        os.makedirs(os.path.join(self.generated, "risk"))
        self.settings = Settings(ifp_cell="eu", ifp_region="EU", ifp_service="ontop-slot-03", ifp_keys_dir=KEYS,
                                 ontop_mode="slot", slot_no="03", slot_dir=self.slot_dir,
                                 serving_db_host="serving-db-eu", ontop_start_timeout_seconds=5)
        self.child = FakeChild()
        self.manager = Manager(self.settings, child=self.child, generated_dir=self.generated)
        app = build_app(self.settings, self.manager)
        app.state.keyset = KeySet.load(KEYS)
        self.client = TestClient(app)
        FakeOntop.ask_answer = True
        FakeOntop.queries = []

    def tearDown(self):
        self.child.stop()

    def assign(self, generation=1, **changes):
        document = {
            "version": 1, "generation": generation, "slot_no": 3, "state": "assigned", "build_id": BUILD,
            "projection": "risk", "contract": "risk", "wall_scope": "eu-m001", "region": "EU", "mapping": "risk",
            "db": {"host": "serving-db-eu", "port": 5432, "name": "serving", "schema": BUILD,
                   "user": "r_" + BUILD[2:], "password": "u2Jx0aQ7mC4pV9rT1yE6wZ3bN8sK5dG0hL2fX7jR4oI"},
            "assigned_at": "2026-12-21T08:41:30Z",
        }
        document.update(changes)
        path = os.path.join(self.slot_dir, "assignment.json")
        with open(path + ".tmp", "w") as handle:
            json.dump(document, handle)
        os.replace(path + ".tmp", path)
        self.manager.step()

    def post(self, caller="query-api", token="default", body=None, path="/v1/sparql"):
        headers = {}
        if caller:
            headers[HEADER] = SIGNERS[caller].make("ontop-slot-03", "POST", path)
        if token == "default":
            token = session()
        if token:
            headers["Authorization"] = "Bearer " + token
        if body is None:
            body = {"query": "PREFIX ifp: <https://ifp.example/ontology#>\nSELECT ?x WHERE { ?x a ifp:Build }",
                    "build_id": BUILD}
        return self.client.post(path, json=body, headers=headers)

    def code(self, response):
        return response.status_code, response.json()["error"]["code"]

    def test_01_no_assignment_is_idle_and_healthy(self):
        ready = self.client.get("/readyz")
        self.assertEqual(ready.status_code, 200)
        self.assertEqual(ready.json()["checks"], {"assignment": True, "endpoint": True})
        self.assertEqual(self.code(self.post()), (503, "slot_idle"))
        self.assertEqual(self.child.started, [])

    def test_02_03_assignment_then_happy_path(self):
        self.assign(generation=17)
        status = self.client.get("/v1/status", headers={HEADER: SIGNERS["query-api"].make("ontop-slot-03", "GET", "/v1/status")})
        self.assertEqual(status.status_code, 200)
        self.assertEqual((status.json()["state"], status.json()["generation"], status.json()["build_id"]), ("ready", 17, BUILD))
        self.assertNotIn("password", status.text)
        response = self.post()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["x-ifp-slot-generation"], "17")
        self.assertEqual(response.json(), FakeOntop.RESULT)
        self.assertEqual(len(FakeOntop.queries), 1)

    def test_04_05_barrier_assertion_and_caller(self):
        self.assign()
        self.assertEqual(self.code(self.post(caller=None)), (401, "assertion_missing"))
        self.assertEqual(self.code(self.post(caller="agent-risk-m001")), (403, "caller_not_allowed"))
        self.assertEqual(self.code(self.post(caller="steward-query")), (403, "caller_not_allowed"))
        wrong_aud = self.client.post("/v1/sparql", json={}, headers={
            HEADER: SIGNERS["query-api"].make("ontop-slot-04", "POST", "/v1/sparql"), "Authorization": "Bearer " + session()})
        self.assertEqual(self.code(wrong_aud), (401, "assertion_wrong_audience"))
        self.assertEqual(self.code(self.client.get("/v1/status")), (401, "assertion_missing"))
        self.assertEqual(FakeOntop.queries, [])

    def test_06_barrier_session(self):
        self.assign()
        self.assertEqual(self.code(self.post(token=None)), (401, "session_missing"))
        self.assertEqual(self.code(self.post(token=session()[:-4] + "AAAA")), (401, "session_invalid"))
        self.assertEqual(self.code(self.post(token=session(aud=["query-api"]))), (403, "session_wrong_audience"))
        self.assertEqual(FakeOntop.queries, [])

    def test_07_09_10_barrier_assignment_match(self):
        self.assign()
        self.assertEqual(self.code(self.post(token=session(wall_scope="eu-m002"))), (403, "slot_assignment_mismatch"))
        self.assertEqual(self.code(self.post(token=session(projection="research"))), (403, "slot_assignment_mismatch"))
        self.assertEqual(self.code(self.post(token=build_test_session())), (403, "session_kind_not_allowed"))
        self.assertEqual(self.code(self.post(caller="projection-builder")), (403, "session_kind_not_allowed"))
        self.assertEqual(self.code(self.post(body={"query": "ASK {}", "build_id": OTHER_BUILD})), (409, "build_identity_mismatch"))
        self.assertEqual(self.code(self.post(body={"query": "", "build_id": BUILD})), (422, "validation_failed"))
        for text in ("CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o }", "PREFIX ifp: <https://ifp.example/ontology#>\nINSERT DATA { ifp:a ifp:b ifp:c }",
                     "DESCRIBE ?s WHERE { ?s ?p ?o }"):
            self.assertEqual(self.code(self.post(body={"query": text, "build_id": BUILD})), (422, "sparql_rejected"), text)
        self.assertEqual(FakeOntop.queries, [])
        commented = "# a comment\nPREFIX ifp: <https://ifp.example/ontology#>\nPREFIX xsd: <http://www.w3.org/2001/XMLSchema#>\nselect ?x WHERE { ?x a ifp:Build }"
        self.assertEqual(self.post(body={"query": commented, "build_id": BUILD}).status_code, 200)
        FakeOntop.queries = []
        ok = self.post(caller="projection-builder", token=build_test_session())
        self.assertEqual(ok.status_code, 200, ok.text)

    def test_11_12_repoint_and_idle(self):
        self.assign(generation=1)
        self.assign(generation=2, wall_scope="eu-m002")
        self.assertEqual(self.child.started, [1, 2])
        self.assertEqual(self.code(self.post()), (403, "slot_assignment_mismatch"))
        self.assertEqual(self.post(token=session(wall_scope="eu-m002")).status_code, 200)
        self.assign(generation=2, wall_scope="eu-m001")  # not newer: ignored
        self.assertEqual(self.manager.snapshot()["wall_scope"], "eu-m002")
        self.assign(generation=3, state="idle")
        self.assertEqual((self.manager.snapshot()["state"], self.child.server), ("idle", None))
        self.assertEqual(self.client.get("/readyz").status_code, 200)

    def test_13_invalid_assignment(self):
        for changes in ({"db": {"host": "other-db", "port": 5432, "name": "serving", "schema": BUILD,
                                "user": "r_" + BUILD[2:], "password": "x" * 43}},
                        {"slot_no": 4}, {"region": "US"}, {"mapping": "missing"}):
            self.setUp()
            self.assign(**changes)
            self.assertEqual(self.manager.snapshot()["state"], "assignment_invalid", changes)
            self.assertEqual(self.client.get("/readyz").status_code, 503)
            self.assertEqual(self.child.started, [])
            self.assertEqual(self.code(self.post()), (503, "slot_not_ready"))

    def test_16_identity_probe_false(self):
        FakeOntop.ask_answer = False
        self.assign()
        snap = self.manager.snapshot()
        self.assertEqual((snap["state"], snap["reason"]), ("failed", "identity_probe_failed"))
        self.assertEqual(self.client.get("/readyz").status_code, 503)


class SettingsTest(unittest.TestCase):
    def test_26_steward_mode_needs_its_role(self):
        with self.assertRaises(Exception):
            Settings(ifp_cell="eu", ifp_region="EU", ifp_service="ontop-steward", ontop_mode="steward",
                     record_db_user="steward_allwalls")

    def test_slot_mode_needs_slot_and_host(self):
        with self.assertRaises(Exception):
            Settings(ifp_cell="eu", ifp_region="EU", ifp_service="ontop-slot-03", ontop_mode="slot", slot_no="03")


if __name__ == "__main__":
    unittest.main()
