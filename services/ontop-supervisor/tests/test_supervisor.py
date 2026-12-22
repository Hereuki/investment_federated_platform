"""L1 tests of the Ontop supervisor (docs/test-plans/ontop-supervisor.md, ONT-01 to ONT-09 and
ONT-24; api/ontop-supervisor.md, section 9, the cases that need no Java and no database).

    python -m unittest discover -s /opt/ifp/tests -t /opt/ifp -v      (run by the test stage)

The Java child is replaced by fake_ontop.py on a loopback port. Test names start with the case
they prove: ont01_... is ONT-01, c13_... is case 13 of the contract's section 9.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import time
import unittest
import urllib.request

from tests import support  # noqa: E402
from tests.support import BUILD_A, BUILD_B, Supervisor, assignment_doc  # noqa: E402

sys.path.insert(0, "/opt/ifp")


def code(response) -> str:
    return response.json()["error"]["code"]


class SlotCase(unittest.TestCase):
    """A slot serving build A (generation 1) with the fake child."""

    env: dict = {}

    def setUp(self):
        self.sup = Supervisor(self.env)
        self.addCleanup(self.sup.close)

    def serve_a(self):
        self.sup.assign(assignment_doc(1))
        self.assertEqual(self.sup.manager.state, "ready")


# ---------------------------------------------------------------- admission: ONT-01 to ONT-05


class Admission(SlotCase):
    def test_ont01_a_matching_call_is_forwarded_and_the_answer_returned_unchanged(self):
        self.serve_a()
        response = self.sup.query()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["content-type"], "application/sparql-results+json")
        self.assertEqual(response.headers["x-ifp-slot-generation"], "1")
        # The fake answers with the schema it found in its (substituted) mapping: unchanged bytes.
        expected = {"head": {"vars": ["schema"]}, "results": {"bindings": [{"schema": {"type": "literal", "value": BUILD_A}}]}}
        self.assertEqual(json.loads(response.content), expected)
        self.assertEqual(self.sup.forwarded(), 1)

    def test_ont01_every_allowed_caller_of_a_slot_is_admitted(self):
        self.serve_a()
        keys = self.sup.keys
        for caller, token in (
                ("query-api", keys.session()),
                ("xregion-query", keys.session(kind="xregion", holder=None,
                                               aud=["xregion-query", "ontop-slot", "audit-service"],
                                               flags={"aggregate_only": True})),
                ("projection-builder", keys.session(kind="build_test"))):
            response = self.sup.query(caller=caller, token=token)
            self.assertEqual(response.status_code, 200, (caller, response.text))
        # systems-query: a system session has the no-wall scope, so a slot serving that scope
        self.sup.assign(assignment_doc(2, wall_scope="eu-public", projection="ops", contract="sys-sample-dashboard"))
        response = self.sup.query(caller="systems-query", token=keys.session(kind="system"))
        self.assertEqual(response.status_code, 200, response.text)

    def test_ont02_c07_another_wall_scope_another_agent_another_region_are_refused(self):
        self.serve_a()
        cases = {
            "wall_scope": self.sup.keys.session(wall_scope="eu-m002", walls=["M-EU-002"]),
            "agent": self.sup.keys.session(agent="client", projection="client", contract="client",
                                           holder="agent-client-m001"),
        }
        for reason, token in cases.items():
            with support.captured_stdout() as log:
                response = self.sup.query(token=token)
            self.assertEqual((response.status_code, code(response)), (403, "slot_assignment_mismatch"), reason)
            self.assertIn('"admission_refused"', log.getvalue())
        # Another region: a token for region US in this cell is not a valid EU token at all.
        response = self.sup.query(token=self.sup.keys.session(region="US"))
        self.assertEqual((response.status_code, code(response)), (401, "session_invalid"))
        self.assertEqual(self.sup.forwarded(), 0)

    def test_ont02_a_slot_assigned_to_another_region_never_serves(self):
        self.sup.assign(assignment_doc(1, region="US"))
        self.assertEqual(self.sup.manager.state, "assignment_invalid")
        response = self.sup.query()
        self.assertEqual((response.status_code, code(response)), (503, "slot_not_ready"))

    def test_c08_a_steward_session_on_a_slot_is_refused(self):
        self.serve_a()
        token = self.sup.keys.session(kind="steward", aud=["ontop-slot"])
        response = self.sup.query(token=token)
        self.assertEqual((response.status_code, code(response)), (403, "slot_assignment_mismatch"))

    def test_ont03_c04_c05_assertion_refusals(self):
        self.serve_a()
        keys = self.sup.keys
        now = int(time.time())
        claims = {"iss": "query-api", "aud": "ontop-slot-03", "cell": "eu", "iat": now - 120, "exp": now - 60,
                  "jti": "5f0c2a9e7b1d4c3a8e6f0a1b2c3d4e5f", "mth": "POST", "pth": "/v1/sparql"}
        replayed = keys.assertion("query-api")
        self.assertEqual(self.sup.query(assertion=replayed).status_code, 200)
        cases = [
            ("no assertion", None, {"X-IFP-Assertion": ""}, 401, "assertion_missing"),
            ("caller not on the list: an agent", keys.assertion("agent-risk-m001"), {}, 403, "caller_not_allowed"),
            ("caller not on the list: ask-service", keys.assertion("ask-service"), {}, 403, "caller_not_allowed"),
            ("caller not on the list: steward-query", keys.assertion("steward-query"), {}, 403, "caller_not_allowed"),
            ("caller not on the list: tick-ingest", keys.assertion("tick-ingest"), {}, 403, "caller_not_allowed"),
            ("caller not on the list: another slot", keys.assertion("ontop-slot-04"), {}, 403, "caller_not_allowed"),
            ("expired", keys.assertion_claims("query-api", claims), {}, 401, "assertion_expired"),
            ("replayed", replayed, {}, 401, "assertion_replayed"),
            ("wrong audience", keys.assertion("query-api", "ontop-slot-04"), {}, 401, "assertion_wrong_audience"),
            ("other cell", keys.assertion_claims("query-api", dict(claims, iat=now, exp=now + 60, cell="us",
                                                                     jti="6f0c2a9e7b1d4c3a8e6f0a1b2c3d4e5f")),
             {}, 403, "wrong_cell"),
            ("wrong path", keys.assertion("query-api", path="/v1/status"), {}, 401, "assertion_invalid"),
        ]
        for name, assertion, headers, status, expected in cases:
            if assertion is None:
                response = self.sup.client.post("/v1/sparql", content=b"{}",
                                                headers={"Authorization": "Bearer " + keys.session()})
            else:
                response = self.sup.query(assertion=assertion, headers=headers)
            self.assertEqual((response.status_code, code(response)), (status, expected), name)
        self.assertEqual(self.sup.forwarded(), 1)  # only the first, good call

    def test_ont04_c06_session_refusals(self):
        self.serve_a()
        keys = self.sup.keys
        good = keys.session()
        header, payload, signature = good.split(".")
        tampered = ".".join([header, payload, signature[:-4] + ("AAAA" if signature[-4:] != "AAAA" else "BBBB")])
        other_cell = support.Keys(os.path.join(self.sup.tmp, "us-keys"), "us")
        now = int(time.time())
        cases = [
            ("no token", "", 401, "session_missing"),
            ("bad signature", tampered, 401, "session_invalid"),
            ("expired", keys.session(iat=now - 700, nbf=now - 700, exp=now - 100), 401, "session_expired"),
            ("signed by the other cell's key", other_cell.session(), 403, "wrong_cell"),
            ("audience without ontop-slot", keys.session(aud=["query-api"]), 403, "session_wrong_audience"),
        ]
        for name, token, status, expected in cases:
            response = self.sup.query(token=token)
            self.assertEqual((response.status_code, code(response)), (status, expected), name)
        self.assertEqual(self.sup.forwarded(), 0)

    def test_c09_build_test_only_from_the_builder_and_the_builder_only_with_build_test(self):
        self.serve_a()
        keys = self.sup.keys
        build_test = keys.session(kind="build_test")
        response = self.sup.query(caller="query-api", token=build_test)
        self.assertEqual((response.status_code, code(response)), (403, "session_kind_not_allowed"))
        response = self.sup.query(caller="projection-builder", token=keys.session())
        self.assertEqual((response.status_code, code(response)), (403, "session_kind_not_allowed"))
        response = self.sup.query(caller="projection-builder", token=build_test)
        self.assertEqual(response.status_code, 200, response.text)

    def test_c10_a_body_naming_another_build_is_refused(self):
        self.serve_a()
        response = self.sup.query({"query": "SELECT ?x WHERE { ?x ?p ?o }", "build_id": BUILD_B})
        self.assertEqual((response.status_code, code(response)), (409, "build_identity_mismatch"))
        self.assertEqual(self.sup.forwarded(), 0)

    def test_c11_body_shape_and_sizes(self):
        self.serve_a()
        too_long = "SELECT ?x WHERE { ?x ?p ?o } #" + "x" * 70000
        for body in ({"query": "SELECT ?x WHERE {?x ?p ?o}"},                       # no build_id
                     {"query": "", "build_id": BUILD_A},
                     {"query": too_long, "build_id": BUILD_A},
                     {"query": "SELECT ?x {}", "build_id": BUILD_A, "timeout_seconds": 99},
                     {"query": "SELECT ?x {}", "build_id": BUILD_A, "other": 1}):
            response = self.sup.query(body)
            self.assertEqual((response.status_code, code(response)), (422, "validation_failed"), body.keys())
        response = self.sup.query(raw=b"not json")
        self.assertEqual((response.status_code, code(response)), (422, "validation_failed"))

    def test_c20_updates_and_construct_never_reach_ontop(self):
        self.serve_a()
        for query in ("PREFIX ifp: <https://ifp.example/ontology#>\nINSERT DATA { <a> <b> <c> }",
                      "DELETE WHERE { ?s ?p ?o }", "CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o }",
                      "DESCRIBE <https://ifp.example/id/fund/F1>", "# SELECT\nLOAD <http://example.org/x>"):
            response = self.sup.query({"query": query, "build_id": BUILD_A})
            self.assertEqual((response.status_code, code(response)), (422, "sparql_rejected"), query)
        self.assertEqual(self.sup.forwarded(), 0)

    def test_c20_ontop_errors_are_not_passed_on(self):
        self.serve_a()
        for marker, status, expected in (("BADQUERY", 422, "sparql_rejected"), ("ERROR500", 502, "ontop_error"),
                                         ("TURTLE", 422, "sparql_rejected")):
            response = self.sup.query({"query": f"SELECT ?x WHERE {{ ?x ?p ?o }} # {marker}", "build_id": BUILD_A})
            self.assertEqual((response.status_code, code(response)), (status, expected), marker)
            self.assertNotIn("cannot parse", response.text)
            self.assertNotIn("boom", response.text)

    def test_c21_a_query_running_past_its_limit_is_504(self):
        self.serve_a()
        response = self.sup.query({"query": "SELECT ?x WHERE { ?x ?p ?o } # SLOW", "build_id": BUILD_A,
                                   "timeout_seconds": 1})
        self.assertEqual((response.status_code, code(response)), (504, "query_timeout"))

    def test_a_result_above_the_limit_is_413(self):
        self.sup.close()
        self.sup = Supervisor({"ONTOP_MAX_RESULT_BYTES": "10000"})
        self.serve_a()
        response = self.sup.query({"query": "SELECT ?x WHERE { ?x ?p ?o } # BIGRESULT", "build_id": BUILD_A})
        self.assertEqual((response.status_code, code(response)), (413, "result_too_large"))

    def test_c28_logs_hold_no_query_text_no_password_no_token(self):
        token = self.sup.keys.session()
        with support.captured_stdout() as log:
            self.serve_a()
            self.sup.query({"query": "SELECT ?secretvariable WHERE { ?x ?p ?o }", "build_id": BUILD_A}, token=token)
            self.sup.query({"query": "SELECT ?secretvariable WHERE { ?x ?p ?o }", "build_id": BUILD_B}, token=token)
            self.sup.client.get("/v1/status", headers={"X-IFP-Assertion": self.sup.keys.assertion(
                "query-api", method="GET", path="/v1/status")})
        text = log.getvalue()
        self.assertIn('"query_served"', text)
        self.assertIn('"admission_refused"', text)
        for secret in ("secretvariable", support.PASSWORD, token, token.split(".")[2]):
            self.assertNotIn(secret, text)
        for line in text.splitlines():
            json.loads(line)  # one JSON object per line


class Steward(unittest.TestCase):
    def start(self, env):
        sup = Supervisor(mode_env=env)
        self.addCleanup(sup.close)
        sup.manager.step()
        self.assertEqual(sup.manager.state, "ready")
        return sup

    def ask(self, sup, token, caller="steward-query", body=None):
        return sup.client.post("/v1/sparql", content=json.dumps(body or {"query": "SELECT ?s WHERE { ?s ?p ?o }"}).encode(),
                               headers={"X-IFP-Assertion": sup.keys.assertion(caller, sup.settings.ifp_service),
                                        "Authorization": "Bearer " + token})

    def test_c22_ontop_steward_wants_a_steward_session(self):
        sup = self.start(support.STEWARD_ENV)
        keys = sup.keys
        agent = keys.session(aud=["ontop-steward"])
        self.assertEqual(code(self.ask(sup, agent)), "steward_session_required")
        steward = keys.session(kind="steward")
        response = self.ask(sup, steward)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn("x-ifp-slot-generation", response.headers)
        # a build_id is never part of a steward request
        self.assertEqual(code(self.ask(sup, keys.session(kind="steward"),
                                       body={"query": "SELECT ?s WHERE { ?s ?p ?o }", "build_id": BUILD_A})),
                         "validation_failed")

    def test_ont05_c23_all_walls_needs_an_approved_claim_still_in_force(self):
        sup = self.start(support.ALLWALLS_ENV)
        keys = sup.keys
        now = int(time.time())
        refused = (403, "all_walls_not_approved")

        def outcome(token):
            response = self.ask(sup, token)
            return response.status_code, (code(response) if response.status_code != 200 else None)

        # a steward session with no approval claim (all_walls false), the endpoint in its audience
        self.assertEqual(outcome(keys.session(kind="steward", aud=["steward-query", "ontop-steward-allwalls"])), refused)
        # the approval has ended; the token itself is still inside the 5 s leeway
        ended = support.all_walls_claims(all_walls_exp=now - 2)
        ended.update(iat=now - 300, nbf=now - 300, exp=now - 2)
        self.assertEqual(outcome(keys.session(**ended)), refused)
        # basis "approval" without an approval id: refused already by the token checks (check 3)
        self.assertEqual(outcome(keys.session(**support.all_walls_claims(approval_id=None))), (401, "session_invalid"))
        # the audience does not name ontop-steward-allwalls
        self.assertEqual(outcome(keys.session(**dict(support.all_walls_claims(), aud=["steward-query", "ontop-steward"]))),
                         (403, "session_wrong_audience"))
        # a valid approved all-walls session is forwarded; so is one on the compliance-role basis
        self.assertEqual(outcome(keys.session(**support.all_walls_claims())), (200, None))
        self.assertEqual(outcome(keys.session(**support.all_walls_claims(all_walls_basis="compliance_role",
                                                                         approval_id=None))), (200, None))

    def test_steward_endpoints_refuse_every_caller_but_steward_query(self):
        sup = self.start(support.STEWARD_ENV)
        steward = sup.keys.session(kind="steward")
        for caller in ("query-api", "agent-risk-m001", "projection-builder"):
            self.assertEqual(code(self.ask(sup, steward, caller=caller)), "caller_not_allowed", caller)

    def test_steward_child_gets_lenses_and_the_fixed_role(self):
        sup = self.start(support.ALLWALLS_ENV)
        with open(os.path.join(sup.child.folder, "fake-start.json"), encoding="utf-8") as handle:
            started = json.load(handle)
        self.assertTrue(any(a.startswith("--lenses=") for a in started["argv"]))
        self.assertEqual(started["props"]["jdbc.user"], "steward_allwalls")
        self.assertEqual(started["props"]["jdbc.url"],
                         "jdbc:postgresql://record-db-eu:5432/record?ApplicationName=ontop-steward-allwalls")


# ---------------------------------------------------------------- re-pointing: ONT-06, ONT-07; cases 11 to 18


class Repointing(SlotCase):
    def test_ont06_c11_a_renamed_file_stops_and_starts_the_child_once(self):
        self.serve_a()
        first = self.sup.child.process.pid
        old_session = self.sup.keys.session()
        b = assignment_doc(2, BUILD_B, wall_scope="eu-m002")
        support.write_assignment(self.sup.slot_dir, b)
        self.sup.manager.step()
        self.assertEqual(self.sup.child.starts, 2)
        self.assertNotEqual(self.sup.child.process.pid, first)
        with self.assertRaises(ProcessLookupError):
            os.kill(first, 0)
        snap = self.sup.manager.snapshot()
        self.assertEqual((snap["state"], snap["generation"], snap["build_id"], snap["wall_scope"]),
                         ("ready", 2, BUILD_B, "eu-m002"))
        self.sup.manager.step()  # nothing changed: nothing restarts
        self.assertEqual(self.sup.child.starts, 2)
        response = self.sup.query(token=old_session)
        self.assertEqual((response.status_code, code(response)), (403, "slot_assignment_mismatch"))
        new_session = self.sup.keys.session(wall_scope="eu-m002", walls=["M-EU-002"])
        response = self.sup.query({"query": "SELECT ?x WHERE {?x ?p ?o}", "build_id": BUILD_B}, token=new_session)
        self.assertEqual(response.json()["results"]["bindings"][0]["schema"]["value"], BUILD_B)

    def test_c11_no_query_is_admitted_while_the_child_restarts(self):
        self.serve_a()
        self.sup.manager._stop_serving()  # step 1 of re-pointing: the state leaves "ready" first
        response = self.sup.query()
        self.assertEqual((response.status_code, code(response)), (503, "slot_not_ready"))

    def test_ont07_c14_a_half_written_temporary_file_is_ignored(self):
        temporary = os.path.join(self.sup.slot_dir, "assignment.json.tmp")
        with open(temporary, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(assignment_doc(1))[:40])
        self.sup.manager.step()
        self.assertEqual((self.sup.manager.state, self.sup.child.starts), ("idle", 0))
        with open(temporary, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(assignment_doc(1)))
        self.sup.manager.step()
        self.assertEqual((self.sup.manager.state, self.sup.child.starts), ("idle", 0))
        os.replace(temporary, os.path.join(self.sup.slot_dir, "assignment.json"))
        self.sup.manager.step()
        self.assertEqual((self.sup.manager.state, self.sup.child.starts), ("ready", 1))

    def test_c12_a_generation_with_state_idle_stops_the_child(self):
        self.serve_a()
        pid = self.sup.child.process.pid
        self.sup.assign(assignment_doc(2, state="idle"))
        self.assertEqual(self.sup.manager.snapshot()["state"], "idle")
        self.assertIsNone(self.sup.child.process)
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)
        self.assertEqual(code(self.sup.query()), "slot_idle")

    def test_a_removed_file_makes_the_slot_idle(self):
        self.serve_a()
        os.remove(os.path.join(self.sup.slot_dir, "assignment.json"))
        self.sup.manager.step()
        self.assertEqual((self.sup.manager.state, self.sup.child.process), ("idle", None))

    def test_c13_assignments_that_name_anything_else_are_invalid(self):
        bad = {
            "another host": assignment_doc(1, db={"host": "record-db-eu"}),
            "another database": assignment_doc(1, db={"name": "record"}),
            "another port": assignment_doc(1, db={"port": 5433}),
            "a schema that is not the build": assignment_doc(1, db={"schema": BUILD_B}),
            "a user that is not the build's reader": assignment_doc(1, db={"user": "builder"}),
            "another slot number": assignment_doc(1, slot_no=4),
            "another region": assignment_doc(1, region="US"),
            "a mapping that is not baked in": assignment_doc(1, mapping="nosuchcontract"),
            "a mapping that climbs out": assignment_doc(1, mapping="../steward"),
            "a probe value with a quote": assignment_doc(1, wall_scope='eu-m001" . } #'),
            "a bad build id": assignment_doc(1, build_id="b_XYZ"),
            "version 2": assignment_doc(1, version=2),
            "an unknown state": dict(assignment_doc(1), state="busy"),
            "not JSON": "{not json",
            "not an object": "[1, 2]",
        }
        for generation, (name, document) in enumerate(bad.items(), start=1):
            if isinstance(document, dict):
                document = dict(document, generation=generation)
            self.sup.assign(document)
            self.assertEqual(self.sup.manager.state, "assignment_invalid", name)
            self.assertIsNone(self.sup.child.process, name)
            self.assertEqual(self.sup.child.starts, 0, name)
            ready = self.sup.client.get("/readyz")
            self.assertEqual((ready.status_code, ready.json()["checks"]["assignment"]), (503, False), name)
            self.assertEqual(code(self.sup.query()), "slot_not_ready", name)

    def test_c15_a_lower_or_equal_generation_is_ignored(self):
        self.serve_a()
        for generation in (1, 0):
            with support.captured_stdout() as log:
                self.sup.assign(assignment_doc(generation, BUILD_B))
            self.assertEqual(self.sup.manager.snapshot()["build_id"], BUILD_A)
            self.assertIn('"assignment_stale"', log.getvalue())
        self.assertEqual(self.sup.child.starts, 1)

    def test_c16_a_build_that_is_not_what_the_file_says_is_never_ready(self):
        self.sup.assign(assignment_doc(1, password="fake-probefalse-0000000000"))
        snap = self.sup.manager.snapshot()
        self.assertEqual((snap["state"], snap["reason"]), ("failed", "identity_probe_failed"))
        self.assertIsNone(self.sup.child.process)
        self.assertEqual(self.sup.client.get("/readyz").status_code, 503)

    def test_c17_a_role_the_database_refuses_leaves_the_slot_failed(self):
        self.sup.assign(assignment_doc(1, password="fake-probeerror-0000000000"))
        snap = self.sup.manager.snapshot()
        self.assertEqual((snap["state"], snap["reason"]), ("failed", "identity_probe_failed"))
        self.assertEqual(self.sup.client.get("/readyz").status_code, 503)

    def test_a_child_that_never_listens_ends_in_start_timeout(self):
        self.sup.close()
        self.sup = Supervisor({"ONTOP_START_TIMEOUT_SECONDS": "2"})
        self.sup.assign(assignment_doc(1, password="fake-neverlisten-000000000"))
        self.assertEqual(self.sup.manager.snapshot()["reason"], "start_timeout")
        self.assertIsNone(self.sup.child.process)


# ---------------------------------------------------------------- health: ONT-08, ONT-09


class Health(SlotCase):
    def test_ont08_c01_no_assignment_means_idle_and_no_java(self):
        self.sup.manager.step()
        self.assertEqual(self.sup.manager.state, "idle")
        self.assertIsNone(self.sup.child.process)
        self.assertEqual(self.sup.child.starts, 0)
        self.assertEqual(support.java_processes(), [])
        ready = self.sup.client.get("/readyz")
        self.assertEqual((ready.status_code, ready.json()),
                         (200, {"status": "ready", "checks": {"assignment": True, "endpoint": True}}))
        self.assertEqual(code(self.sup.query()), "slot_idle")
        self.assertEqual(self.sup.client.get("/healthz").json(), {"status": "ok", "service": "ontop-slot-03", "cell": "eu"})
        head = self.sup.client.head("/readyz")
        self.assertEqual((head.status_code, head.content), (200, b""))

    def test_c02_a_valid_assignment_starts_the_child_with_the_substituted_mapping(self):
        self.serve_a()
        folder = self.sup.child.folder
        with open(os.path.join(folder, "mapping.obda"), encoding="utf-8") as handle:
            mapping = handle.read()
        self.assertIn(f'"{BUILD_A}"."build_identity"', mapping)
        self.assertNotIn("__BUILD_SCHEMA__", mapping)
        for name in ("mapping.obda", "ontology.ttl", "ontop.properties"):
            self.assertEqual(os.stat(os.path.join(folder, name)).st_mode & 0o777, 0o600, name)
        self.assertEqual(os.stat(folder).st_mode & 0o777, 0o700)
        with open(os.path.join(folder, "fake-start.json"), encoding="utf-8") as handle:
            started = json.load(handle)
        props = started["props"]
        self.assertEqual(props["jdbc.url"], "jdbc:postgresql://serving-db-eu:5432/serving?ApplicationName=ontop-slot-03")
        self.assertEqual(props["jdbc.user"], "r_" + BUILD_A[2:])
        self.assertEqual((props["jdbc.pool.initialSize"], props["jdbc.pool.maxSize"]), ("1", "4"))
        self.assertEqual(props["ontop.query.defaultTimeout"], "2")
        # shape 7: heap 384 MB; loopback only; no development mode; a clean environment
        self.assertEqual(started["env"]["ONTOP_JAVA_ARGS"], "-Xmx384m -Dserver.address=127.0.0.1")
        self.assertNotIn("ONTOP_DEV_MODE", started["env"])
        self.assertFalse(any(k.startswith(("IFP_", "ONTOP_DB")) for k in started["env"]))
        self.assertNotIn("--dev", started["argv"])
        self.assertIn("--disable-portal-page", started["argv"])
        self.assertIn(f"--port={self.sup.child.port}", started["argv"])
        status = self.sup.client.get("/v1/status", headers={"X-IFP-Assertion": self.sup.keys.assertion(
            "projection-builder", method="GET", path="/v1/status")})
        self.assertEqual(status.status_code, 200)
        body = status.json()
        self.assertEqual({k: body[k] for k in ("mode", "state", "reason", "generation", "build_id", "projection",
                                                "wall_scope", "region")},
                         {"mode": "slot", "state": "ready", "reason": None, "generation": 1, "build_id": BUILD_A,
                          "projection": "risk", "wall_scope": "eu-m001", "region": "EU"})
        self.assertIsNotNone(body["last_probe_at"])

    def test_the_files_of_a_stopped_child_are_deleted(self):
        self.serve_a()
        folder = self.sup.child.folder
        self.sup.assign(assignment_doc(2, state="idle"))
        self.assertFalse(os.path.exists(folder))

    def test_ont09_c18_a_child_that_dies_is_reported_and_started_again(self):
        self.serve_a()
        os.killpg(self.sup.child.process.pid, signal.SIGKILL)
        self.sup.child.process.wait()
        self.sup.manager.step()
        snap = self.sup.manager.snapshot()
        self.assertEqual((snap["state"], snap["reason"]), ("failed", "child_exited"))
        self.assertEqual(self.sup.client.get("/readyz").status_code, 503)
        self.assertEqual(code(self.sup.query()), "slot_not_ready")
        time.sleep(1.1)  # the first back-off
        self.sup.manager.step()
        self.assertEqual(self.sup.manager.snapshot()["state"], "ready")
        self.assertEqual(self.sup.child.starts, 2)

    def test_ont09_repeated_failure_stays_unhealthy_with_a_reason_and_backs_off(self):
        self.sup.assign(assignment_doc(1, password="fake-dieafterstart-0000000"))
        self.assertEqual(self.sup.manager.snapshot()["reason"], "child_exited")
        time.sleep(1.1)
        self.sup.manager.step()
        self.assertEqual(self.sup.child.starts, 2)
        self.sup.manager.step()  # inside the doubled back-off (2 s): no new start
        self.assertEqual(self.sup.child.starts, 2)
        snap = self.sup.manager.snapshot()
        self.assertEqual((snap["state"], snap["reason"]), ("failed", "child_exited"))
        self.assertEqual(self.sup.client.get("/readyz").json()["checks"], {"assignment": True, "endpoint": False})

    def test_the_probe_is_repeated_while_ready(self):
        self.sup.close()
        self.sup = Supervisor({"ONTOP_PROBE_SECONDS": "1"})
        self.serve_a()
        first = self.sup.manager.snapshot()["last_probe_at"]
        time.sleep(1.1)
        self.sup.manager.step()
        self.assertEqual(self.sup.manager.state, "ready")
        self.assertGreaterEqual(self.sup.manager.snapshot()["last_probe_at"], first)

    def test_c27_status_needs_the_assertion_only_and_enforces_the_caller_list(self):
        def status(caller):
            return self.sup.client.get("/v1/status", headers={"X-IFP-Assertion": self.sup.keys.assertion(
                caller, method="GET", path="/v1/status")})

        self.serve_a()
        response = status("projection-builder")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(support.PASSWORD, response.text)
        self.assertNotIn("password", response.text)
        self.assertEqual(code(status("agent-risk-m001")), "caller_not_allowed")
        self.assertEqual(code(self.sup.client.get("/v1/status")), "assertion_missing")

    def test_ontop_paths_and_unknown_paths_are_not_served(self):
        self.serve_a()
        for method, path in (("GET", "/sparql"), ("POST", "/sparql"), ("GET", "/ontop/reformulate"),
                             ("POST", "/ontop/reformulate"), ("GET", "/ontop/restart"), ("GET", "/index.html"),
                             ("GET", "/v1/sparql/../../sparql")):
            response = self.sup.client.request(method, path)
            self.assertIn(response.status_code, (404, 405), path)
        self.assertEqual(self.sup.client.get("/v1/sparql").status_code, 405)
        self.assertEqual(self.sup.forwarded(), 0)


class StewardHealth(unittest.TestCase):
    def test_steward_endpoints_report_both_checks_and_start_their_child(self):
        sup = Supervisor(mode_env=support.STEWARD_ENV)
        self.addCleanup(sup.close)
        self.assertEqual(sup.client.get("/readyz").json()["checks"], {"assignment": True, "endpoint": False})
        sup.manager.step()
        self.assertEqual(sup.client.get("/readyz").json(),
                         {"status": "ready", "checks": {"assignment": True, "endpoint": True}})
        status = sup.client.get("/v1/status", headers={"X-IFP-Assertion": sup.keys.assertion(
            "steward-query", "ontop-steward", method="GET", path="/v1/status")}).json()
        self.assertEqual((status["mode"], status["state"], status["generation"], status["build_id"]),
                         ("steward", "ready", None, None))

    def test_no_java_is_started_while_the_record_database_is_not_ready(self):
        sup = Supervisor(mode_env=support.STEWARD_ENV, precheck=lambda: False)
        self.addCleanup(sup.close)
        sup.manager.step()
        self.assertEqual((sup.manager.state, sup.manager.reason, sup.child.starts), ("failed", "probe_failed", 0))
        self.assertEqual(sup.client.get("/readyz").status_code, 503)

    def test_the_record_database_check_fails_softly_without_a_database(self):
        from supervisor.manager import record_views_ready

        with support.environment(dict(support.STEWARD_ENV, RECORD_DB_HOST="localhost", RECORD_DB_PORT="1")):
            from ifp_common.settings import load
            from supervisor.settings import Settings

            self.assertFalse(record_views_ready(load(Settings)))

    def test_a_steward_child_that_cannot_reach_its_database_is_failed(self):
        env = dict(support.STEWARD_ENV, IFP_PW_STEWARD_RO="fake-probeerror-0000000000")
        sup = Supervisor(mode_env=env)
        self.addCleanup(sup.close)
        sup.manager.step()
        self.assertEqual((sup.manager.state, sup.manager.reason), ("failed", "probe_failed"))
        self.assertEqual(sup.client.get("/readyz").status_code, 503)


# ---------------------------------------------------------------- settings, start and stop


class SettingsAndProcess(unittest.TestCase):
    def load(self, env):
        from ifp_common.settings import SettingsError, load
        from supervisor.settings import Settings

        with support.environment(env):
            try:
                return load(Settings)
            except SettingsError as error:
                return error

    def test_slot_settings_and_defaults_of_the_contract(self):
        settings = self.load(support.SLOT_ENV)
        self.assertEqual((settings.slot_number, settings.slot_dir, settings.java_heap_mb, settings.ontop_pool_max,
                          settings.ontop_query_timeout_seconds, settings.ontop_start_timeout_seconds,
                          settings.ontop_probe_seconds, settings.ontop_max_query_bytes, settings.ontop_max_result_bytes,
                          settings.serving_db_port, settings.serving_db_name, settings.slot_poll_seconds),
                         (3, "/run/ifp/slot", 384, 4, 20, 120, 30, 65536, 8388608, 5432, "serving", 1))

    def test_c26_wrong_settings_are_refused(self):
        bad = [
            dict(support.STEWARD_ENV, RECORD_DB_USER="steward_allwalls"),
            dict(support.ALLWALLS_ENV, RECORD_DB_USER="steward_ro"),
            {k: v for k, v in support.STEWARD_ENV.items() if k != "IFP_PW_STEWARD_RO"},
            {k: v for k, v in support.STEWARD_ENV.items() if k != "RECORD_DB_HOST"},
            dict(support.SLOT_ENV, SLOT_NO="11"),
            dict(support.SLOT_ENV, SLOT_NO="04"),               # IFP_SERVICE says slot 03
            {k: v for k, v in support.SLOT_ENV.items() if k != "SERVING_DB_HOST"},
            dict(support.SLOT_ENV, ONTOP_MODE="dev"),
            dict(support.SLOT_ENV, JAVA_HEAP_MB="0"),
            dict(support.SLOT_ENV, IFP_CELL="global", IFP_REGION="GLOBAL"),
        ]
        from ifp_common.settings import SettingsError

        for env in bad:
            self.assertIsInstance(self.load(env), SettingsError, env)
        message = str(self.load(dict(support.STEWARD_ENV, RECORD_DB_USER="steward_allwalls")).message)
        self.assertIn("RECORD_DB_USER", message)
        self.assertNotIn("test-steward-ro-password", message)

    def run_supervisor(self, env):
        full = {"PATH": os.environ["PATH"], "HOME": "/tmp", "PYTHONPATH": "/opt/ifp"}
        full.update(env)
        return subprocess.Popen([sys.executable, "-m", "supervisor"], cwd="/opt/ifp", env=full,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def test_a_wrong_setting_stops_the_start_with_exit_code_64(self):
        process = self.run_supervisor(dict(support.STEWARD_ENV, RECORD_DB_USER="steward_allwalls"))
        out, err = process.communicate(timeout=30)
        self.assertEqual(process.returncode, 64)
        self.assertIn(b"RECORD_DB_USER", err)

    def test_the_process_waits_for_the_keys_serves_and_ends_with_0_on_sigterm(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            port = support.free_port()
            keys_dir = os.path.join(tmp, "keys")
            slot_dir = os.path.join(tmp, "slot")
            os.makedirs(slot_dir)
            process = self.run_supervisor(dict(support.SLOT_ENV, IFP_KEYS_DIR=keys_dir, SLOT_DIR=slot_dir,
                                               ONTOP_SUPERVISOR_PORT=str(port)))
            lines: list[str] = []
            import threading

            reader = threading.Thread(target=lambda: lines.extend(l.decode() for l in process.stdout), daemon=True)
            reader.start()
            try:
                deadline = time.time() + 30
                while not any('"keys_not_ready"' in line for line in list(lines)):
                    self.assertLess(time.time(), deadline, "the supervisor never said it waits for the keys")
                    time.sleep(0.2)
                with self.assertRaises(OSError):  # no keys.json yet: /healthz does not answer
                    urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=2)
                support.Keys(keys_dir)
                deadline = time.time() + 30
                while True:
                    try:
                        with urllib.request.urlopen(f"http://127.0.0.1:{port}/readyz", timeout=2) as answer:
                            self.assertEqual(json.loads(answer.read())["checks"], {"assignment": True, "endpoint": True})
                        break
                    except OSError:
                        if time.time() > deadline:
                            raise
                        time.sleep(0.3)
                self.assertEqual(support.java_processes(), [])
                started = time.time()
                process.send_signal(signal.SIGTERM)
                process.wait(timeout=30)
                reader.join(5)
                self.assertEqual(process.returncode, 0)
                self.assertLess(time.time() - started, 5)
                events = [json.loads(line)["event"] for line in lines if line.startswith("{")]
                self.assertIn("supervisor_stopped", events)
            finally:
                if process.poll() is None:
                    process.kill()

    def test_shutdown_stops_the_java_child(self):
        sup = Supervisor()
        self.addCleanup(sup.close)
        sup.assign(assignment_doc(1))
        pid = sup.child.process.pid
        sup.manager.shutdown()
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)


# ---------------------------------------------------------------- the image: ONT-24 and shape


class Image(unittest.TestCase):
    def test_ont24_the_base_image_is_referenced_by_fingerprint(self):
        with open("/opt/ifp/tests/image/Dockerfile", encoding="utf-8") as handle:
            lines = [line for line in handle if line.startswith("FROM ontop/")]
        self.assertEqual(len(lines), 3)
        for line in lines:
            self.assertRegex(line, r"^FROM ontop/ontop:5\.5\.0@sha256:[0-9a-f]{64} AS ")

    def test_ont24_the_accepted_alerts_are_listed(self):
        with open("/opt/ifp/tests/image/ontop.md", encoding="utf-8") as handle:
            text = handle.read()
        with open("/opt/ifp/tests/image/Dockerfile", encoding="utf-8") as handle:
            digest = re.search(r"ontop/ontop:5\.5\.0@(sha256:[0-9a-f]{64})", handle.read()).group(1)
        self.assertIn(digest, text)
        for alert in ("No release since 5.5.0", "new corporate owner", "Java 11", "scanner"):
            self.assertIn(alert, text)

    def test_the_postgresql_driver_is_where_ontop_looks(self):
        self.assertTrue(os.path.isfile("/opt/ontop/jdbc/postgresql-42.7.15.jar"))
        with open("/opt/ontop/ontop", encoding="utf-8") as handle:
            self.assertIn("$ONTOP_HOME/jdbc/*", handle.read())

    def test_runs_as_10001_and_ontop_runs_as_that_user(self):
        self.assertEqual((os.getuid(), os.getgid()), (10001, 10001))
        self.assertTrue(os.access("/opt/ontop/ontop", os.X_OK))
        self.assertTrue(os.access("/opt/ontop/lib", os.R_OK | os.X_OK))

    def test_the_generated_folder_and_the_policy_data_are_baked_in(self):
        for contract in ("research", "risk", "client", "trading", "ops", "sys-sample-dashboard"):
            for name in ("mapping.obda", "ontology.ttl"):
                self.assertTrue(os.path.isfile(f"/opt/ifp/generated/ontop/{contract}/{name}"), (contract, name))
        for name in ("mapping.obda", "ontology.ttl", "lenses.json"):
            self.assertTrue(os.path.isfile(f"/opt/ifp/generated/ontop/steward/{name}"))
        self.assertTrue(os.path.isfile("/app/generated/policy/data.json"))

    def test_python_is_the_pinned_one_and_has_ifp_common(self):
        self.assertEqual(sys.version_info[:3], (3, 13, 18))
        import ifp_common.deps  # noqa: F401

        self.assertFalse(os.path.exists("/opt/python/bin/pip"))

    def test_no_health_check_script_is_left(self):
        self.assertFalse(os.path.exists("/opt/ifp/supervisor/healthcheck.py"))


if __name__ == "__main__":
    unittest.main()
