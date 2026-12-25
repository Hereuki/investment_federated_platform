"""L1 tests of the Neo4j supervisor, slot mode (deploy/images/neo4j-slot/TESTPLAN.md, cases
NSS-*; the ONT ids of docs/test-plans/ontop-supervisor.md where a case carries over).

    python -m unittest discover -s /opt/ifp/tests -t /opt/ifp -v      (run by the test stage)

Neo4j's programs are replaced by fake_neo4j.py and the Bolt client by support.FakeGraph: no
Java. Test names start with the case they prove: ont01_... is ONT-01, nss12_... is NSS-12.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
import unittest
import urllib.request

from tests import support
from tests.support import BUILD_A, BUILD_B, DENY_MARKER, PASSWORD, Supervisor, assignment_doc

sys.path.insert(0, "/opt/ifp")


def code(response) -> str:
    return response.json()["error"]["code"]


class SlotCase(unittest.TestCase):
    """A slot serving build A (generation 1) through the whole load sequence."""

    env: dict = {}

    def setUp(self):
        self.sup = Supervisor(self.env)
        self.addCleanup(self.sup.close)

    def serve_a(self):
        self.sup.assign(assignment_doc(1))
        self.assertEqual(self.sup.manager.state, "ready", self.sup.manager.snapshot())


# ---------------------------------------------------------------- admission: ONT-01 to ONT-04


class Admission(SlotCase):
    def test_ont01_a_matching_call_runs_the_baked_template_and_returns_rows(self):
        self.serve_a()
        response = self.sup.query()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["x-ifp-slot-generation"], "1")
        self.assertEqual(response.headers["x-ifp-transaction"], "ended")
        body = response.json()
        self.assertEqual((body["columns"], body["build_id"], body["generation"], body["row_count"]),
                         (["build_id", "names"], BUILD_A, 1, 1))
        run = self.sup.server.runs[-1]
        baked = self.sup.release.get("risk/fund_holdings").statements
        self.assertEqual(run["statements"], baked)
        # the platform parameters come from the assignment, never from the request
        self.assertEqual({k: run["parameters"][k] for k in ("_build_id", "_projection", "_wall_scope", "_region")},
                         {"_build_id": BUILD_A, "_projection": "risk", "_wall_scope": "eu-m001", "_region": "EU"})
        self.assertIsNone(run["parameters"]["_graph"])
        self.assertEqual(run["parameters"]["fund"], "FND-1")
        self.assertEqual(run["timeout"], 2.0)

    def test_ont01_every_allowed_caller_of_a_slot_is_admitted(self):
        self.serve_a()
        keys = self.sup.keys
        for caller, token, template in (
                ("query-api", keys.session(), "risk/fund_holdings"),
                ("xregion-query", keys.session(kind="xregion", holder=None,
                                               aud=["xregion-query", "ontop-slot", "audit-service"],
                                               flags={"aggregate_only": True}), "risk/fund_holdings"),
                ("projection-builder", keys.session(kind="build_test"), "_platform/count_nodes")):
            params = {"fund": "FND-1"} if template == "risk/fund_holdings" else {}
            response = self.sup.query({"template_id": template, "parameters": params, "build_id": BUILD_A},
                                      caller=caller, token=token)
            self.assertEqual(response.status_code, 200, (caller, response.text))
        # systems-query: a system session has the no-wall scope, so a slot serving that scope
        self.sup.server.identity = [{"build_id": BUILD_B, "projection": "ops", "wall_scope": "eu-public", "region": "EU"}]
        self.sup.assign(dict(assignment_doc(2, BUILD_B, folder="csv-2"), wall_scope="eu-public", projection="ops",
                             contract="ops"))
        self.assertEqual(self.sup.manager.state, "ready")
        response = self.sup.query({"template_id": "sys-sample-dashboard/funds_by_domicile", "parameters": {},
                                   "build_id": BUILD_B}, caller="systems-query", token=keys.session(kind="system"))
        self.assertEqual(response.status_code, 200, response.text)

    def test_ont02_another_wall_scope_another_agent_another_region_are_refused(self):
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
        response = self.sup.query(token=self.sup.keys.session(region="US"))
        self.assertEqual((response.status_code, code(response)), (401, "session_invalid"))
        self.assertEqual(self.sup.server.runs, [])

    def test_ont02_a_slot_assigned_to_another_region_never_loads(self):
        self.sup.assign(assignment_doc(1, region="US"))
        self.assertEqual(self.sup.manager.state, "assignment_invalid")
        self.assertEqual(self.sup.process.imports, 0)
        self.assertEqual(code(self.sup.query()), "slot_not_ready")

    def test_c08_a_steward_session_on_a_slot_is_refused(self):
        self.serve_a()
        token = self.sup.keys.session(kind="steward", aud=["ontop-slot"])
        self.assertEqual((lambda r: (r.status_code, code(r)))(self.sup.query(token=token)),
                         (403, "slot_assignment_mismatch"))

    def test_ont03_assertion_refusals(self):
        self.serve_a()
        keys = self.sup.keys
        now = int(time.time())
        claims = {"iss": "query-api", "aud": support.SLOT, "cell": "eu", "iat": now - 120, "exp": now - 60,
                  "jti": "5f0c2a9e7b1d4c3a8e6f0a1b2c3d4e5f", "mth": "POST", "pth": "/v1/run"}
        replayed = keys.assertion("query-api")
        self.assertEqual(self.sup.query(assertion=replayed).status_code, 200)
        cases = [
            ("no assertion", None, 401, "assertion_missing"),
            ("an agent", keys.assertion("agent-risk-m001"), 403, "caller_not_allowed"),
            ("ask-service", keys.assertion("ask-service"), 403, "caller_not_allowed"),
            ("steward-query", keys.assertion("steward-query"), 403, "caller_not_allowed"),
            ("tick-ingest", keys.assertion("tick-ingest"), 403, "caller_not_allowed"),
            ("another slot", keys.assertion("neo4j-slot-04"), 403, "caller_not_allowed"),
            ("expired", keys.assertion_claims("query-api", claims), 401, "assertion_expired"),
            ("replayed", replayed, 401, "assertion_replayed"),
            ("wrong audience (another slot)", keys.assertion("query-api", "neo4j-slot-04"), 401, "assertion_wrong_audience"),
            ("the Ontop slot's audience", keys.assertion("query-api", "ontop-slot-03"), 401, "assertion_wrong_audience"),
            ("other cell", keys.assertion_claims("query-api", dict(claims, iat=now, exp=now + 60, cell="us",
                                                                     jti="6f0c2a9e7b1d4c3a8e6f0a1b2c3d4e5f")),
             403, "wrong_cell"),
            ("wrong path", keys.assertion("query-api", path="/v1/sparql"), 401, "assertion_invalid"),
        ]
        for name, assertion, status, expected in cases:
            if assertion is None:
                response = self.sup.client.post("/v1/run", content=b"{}",
                                                headers={"Authorization": "Bearer " + keys.session()})
            else:
                response = self.sup.query(assertion=assertion)
            self.assertEqual((response.status_code, code(response)), (status, expected), name)
        self.assertEqual(len(self.sup.server.runs), 1)  # only the first, good call

    def test_ont04_session_refusals(self):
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
            ("the other cell's key", other_cell.session(), 403, "wrong_cell"),
            ("audience without a slot", keys.session(aud=["query-api"]), 403, "session_wrong_audience"),
            ("graph-slot before the cut-over", keys.session(aud=["query-api", "graph-slot"]), 403, "session_wrong_audience"),
        ]
        for name, token, status, expected in cases:
            response = self.sup.query(token=token)
            self.assertEqual((response.status_code, code(response)), (status, expected), name)
        self.assertEqual(self.sup.server.runs, [])

    def test_c09_build_test_only_from_the_builder_and_the_builder_only_with_build_test(self):
        self.serve_a()
        keys = self.sup.keys
        platform = {"template_id": "_platform/count_nodes", "parameters": {}, "build_id": BUILD_A}
        build_test = keys.session(kind="build_test")
        response = self.sup.query(platform, caller="query-api", token=build_test)
        self.assertEqual((response.status_code, code(response)), (403, "session_kind_not_allowed"))
        response = self.sup.query(platform, caller="projection-builder", token=keys.session())
        self.assertEqual((response.status_code, code(response)), (403, "session_kind_not_allowed"))
        self.assertEqual(self.sup.query(platform, caller="projection-builder", token=build_test).status_code, 200)

    def test_c10_a_body_naming_another_build_is_refused(self):
        self.serve_a()
        response = self.sup.query({"template_id": "risk/fund_holdings", "parameters": {"fund": "F"}, "build_id": BUILD_B})
        self.assertEqual((response.status_code, code(response)), (409, "build_identity_mismatch"))
        self.assertEqual(self.sup.server.runs, [])


class BothAudiences(SlotCase):
    env = {"NEO4J_SESSION_AUDIENCES": "ontop-slot,graph-slot"}

    def test_nss30_at_the_cut_over_both_session_audiences_are_accepted(self):
        self.serve_a()
        for aud in (["query-api", "ontop-slot"], ["query-api", "graph-slot"]):
            self.assertEqual(self.sup.query(token=self.sup.keys.session(aud=aud)).status_code, 200, aud)
        response = self.sup.query(token=self.sup.keys.session(aud=["query-api"]))
        self.assertEqual((response.status_code, code(response)), (403, "session_wrong_audience"))


# ---------------------------------------------------------------- the template, its body and its parameters


class Templates(SlotCase):
    def setUp(self):
        super().setUp()
        self.serve_a()

    def run_template(self, template, parameters=None, **extra):
        body = {"template_id": template, "parameters": parameters if parameters is not None else {}, "build_id": BUILD_A}
        body.update(extra)
        return self.sup.query(body)

    def test_nss10_an_unknown_template_id_is_404(self):
        for template in ("risk/no_such", "risk/sparql_only", "risk/ontop_engine", "../etc/passwd", "risk",
                         "risk/fund_holdings/x", "RISK/fund_holdings", 7):
            response = self.run_template(template)
            expected = (404, "template_not_found") if isinstance(template, str) else (422, "validation_failed")
            self.assertEqual((response.status_code, code(response)), expected, template)
        self.assertEqual(self.sup.server.runs, [])

    def test_nss10_a_template_of_another_contract_is_404(self):
        for template in ("client/mandate_profile", "_platform/count_nodes"):
            response = self.run_template(template)
            self.assertEqual((response.status_code, code(response)), (404, "template_not_found"), template)
        token = self.sup.keys.session(kind="build_test")
        response = self.sup.query({"template_id": "risk/fund_holdings", "parameters": {"fund": "F"}, "build_id": BUILD_A},
                                  caller="projection-builder", token=token)
        self.assertEqual((response.status_code, code(response)), (404, "template_not_found"))
        self.assertEqual(self.sup.server.runs, [])

    def test_nss11_a_body_carrying_cypher_text_is_refused(self):
        for field in ("query", "cypher", "statement", "statements", "text"):
            response = self.run_template("risk/fund_holdings", {"fund": "F"}, **{field: "MATCH (n) DETACH DELETE n"})
            self.assertEqual((response.status_code, code(response)), (422, "validation_failed"), field)
        response = self.sup.query({"cypher": "MATCH (n) RETURN n", "build_id": BUILD_A})
        self.assertEqual((response.status_code, code(response)), (422, "validation_failed"))
        self.assertEqual(self.sup.server.runs, [])

    def test_nss11_body_shape_and_sizes(self):
        bodies = [
            {"template_id": "risk/fund_holdings", "parameters": {"fund": "F"}},                    # no build_id
            {"template_id": "risk/fund_holdings", "parameters": {"fund": "F"}, "build_id": "b_XYZ"},
            {"template_id": "risk/fund_holdings", "parameters": {"fund": "F"}, "build_id": BUILD_A, "timeout_seconds": 99},
            {"template_id": "risk/fund_holdings", "parameters": {"fund": "F"}, "build_id": BUILD_A, "timeout_seconds": 0},
            {"template_id": "risk/fund_holdings", "parameters": {"fund": "F"}, "build_id": BUILD_A, "timeout_seconds": True},
            {"template_id": "risk/fund_holdings", "parameters": ["F"], "build_id": BUILD_A},
            {"template_id": "risk/fund_holdings", "parameters": {"fund": "F"}, "build_id": BUILD_A, "other": 1},
        ]
        for body in bodies:
            response = self.sup.query(body)
            self.assertEqual((response.status_code, code(response)), (422, "validation_failed"), body)
        for raw in (b"not json", b"[1, 2]", b"{" + b" " * 5_000_000 + b"}"):
            response = self.sup.query(raw=raw)
            self.assertEqual((response.status_code, code(response)), (422, "validation_failed"))
        self.assertEqual(self.sup.server.runs, [])

    def test_nss12_parameters_must_fit_the_template(self):
        deny = {"deny": []}
        cases = [
            ("risk/fund_holdings", {}, "missing"),
            ("risk/fund_holdings", {"fund": "F", "other": 1}, "undeclared"),
            ("risk/fund_holdings", {"fund": "F", "_build_id": BUILD_B}, "platform parameter"),
            ("risk/fund_holdings", {"fund": "F", "_graph": "g_x"}, "platform parameter"),
            ("risk/fund_holdings", {"fund": {"nested": 1}}, "a map value"),
            ("risk/fund_holdings", {"fund": [[1]]}, "a nested list"),
            ("risk/fund_holdings", {"fund": "F", "deny": []}, "deny on a look-up"),
            ("risk/reach", {"issuer": "I"}, "a traversal without deny"),
            ("risk/reach", {"issuer": "I", "deny": "ENT-1"}, "deny not a list"),
            ("risk/reach", {"issuer": "I", "deny": [1, 2]}, "deny not strings"),
            ("risk/communities", {}, "an algorithm without deny"),
        ]
        for template, parameters, name in cases:
            response = self.run_template(template, parameters)
            self.assertEqual((response.status_code, code(response)), (422, "parameter_mismatch"), name)
        self.assertEqual(self.sup.server.runs, [])
        for template, parameters in (("risk/reach", dict(deny, issuer="I")), ("risk/communities", deny),
                                     ("risk/optional_param", {}), ("risk/optional_param", {"limit_hint": 5})):
            self.assertEqual(self.run_template(template, parameters).status_code, 200, template)

    def test_nss12_the_deny_list_is_bounded(self):
        self.sup.close()
        self.sup = Supervisor({"NEO4J_MAX_DENY": "3"})
        self.serve_a()
        response = self.run_template("risk/reach", {"issuer": "I", "deny": ["a", "b", "c", "d"]})
        self.assertEqual((response.status_code, code(response)), (422, "parameter_mismatch"))
        self.assertEqual(self.run_template("risk/reach", {"issuer": "I", "deny": ["a", "b", "c"]}).status_code, 200)

    def test_ont25_a_value_with_quotes_and_braces_stays_a_parameter(self):
        hostile = "F' }) MATCH (n) DETACH DELETE n // \" {x: $fund} `"
        response = self.run_template("risk/fund_holdings", {"fund": hostile})
        self.assertEqual(response.status_code, 200, response.text)
        run = self.sup.server.runs[-1]
        self.assertEqual(run["parameters"]["fund"], hostile)
        self.assertEqual(run["statements"], self.sup.release.get("risk/fund_holdings").statements)
        self.assertNotIn("DETACH", "".join(run["statements"]))

    def test_nss13_deny_lives_only_inside_the_call(self):
        with support.captured_stdout() as log:
            response = self.run_template("risk/reach", {"issuer": "I", "deny": [DENY_MARKER]})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(self.sup.server.runs[-1]["parameters"]["deny"], [DENY_MARKER])
            refused = self.run_template("risk/reach", {"issuer": "I", "deny": [DENY_MARKER, 7]})
            self.assertEqual(refused.status_code, 422)
            status = self.sup.status()
        self.assertNotIn(DENY_MARKER, log.getvalue())
        self.assertNotIn(DENY_MARKER, status.text)
        self.assertNotIn(DENY_MARKER, refused.text)
        self.assertNotIn(DENY_MARKER, json.dumps(self.sup.manager.snapshot()))

    def test_nss14_a_write_is_refused(self):
        response = self.run_template("risk/write")
        self.assertEqual((response.status_code, code(response)), (422, "cypher_rejected"))
        self.assertEqual(response.headers["x-ifp-transaction"], "ended")

    def test_nss15_engine_errors_are_not_passed_on(self):
        for template, status, expected in (("risk/broken", 502, "neo4j_error"), ("risk/node", 502, "neo4j_error"),
                                           ("risk/big", 413, "result_too_large")):
            response = self.run_template(template)
            self.assertEqual((response.status_code, code(response)), (status, expected), template)
            self.assertNotIn("Neo.", response.text)


# ---------------------------------------------------------------- the budget, the end, the projections


class Budget(SlotCase):
    def setUp(self):
        super().setUp()
        self.serve_a()

    def run_template(self, template, parameters=None, timeout=1):
        return self.sup.query({"template_id": template, "parameters": parameters or {}, "build_id": BUILD_A,
                               "timeout_seconds": timeout})

    def test_nss16_the_server_ends_the_transaction_at_the_budget(self):
        response = self.run_template("risk/slow")
        self.assertEqual((response.status_code, code(response)), (504, "query_timeout"))
        self.assertEqual(response.headers["x-ifp-transaction"], "ended")
        self.assertEqual(self.sup.server.runs[-1]["timeout"], 1.0)
        self.assertEqual(self.sup.server.terminated, [])

    def test_nss16_no_answer_the_supervisor_terminates_and_confirms_the_end(self):
        started = time.time()
        response = self.run_template("risk/hang")
        self.assertEqual((response.status_code, code(response)), (504, "query_timeout"))
        self.assertEqual(response.headers["x-ifp-transaction"], "ended")
        self.assertEqual(self.sup.server.terminated, [self.sup.server.runs[-1]["run_id"]])
        self.assertLess(time.time() - started, 10)
        self.assertEqual(self.sup.manager.state, "ready")

    def test_nss16_an_end_that_cannot_be_confirmed_kills_the_jvm(self):
        pid = self.sup.process.process.pid
        response = self.run_template("risk/neverends")
        self.assertEqual((response.status_code, code(response)), (504, "query_timeout"))
        self.assertEqual(response.headers["x-ifp-transaction"], "ended")
        self.assertIn(("killed",), self.sup.server.events)
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)
        snap = self.sup.manager.snapshot()
        self.assertEqual((snap["state"], snap["reason"]), ("failed", "transaction_not_ended"))
        # started again from its store after the back-off, without a new import
        time.sleep(1.1)
        self.sup.manager.step()
        self.assertEqual(self.sup.manager.state, "ready")
        self.assertEqual(self.sup.process.imports, 1)

    def test_nss17_projections_are_dropped_in_finally(self):
        response = self.run_template("risk/communities", {"deny": []}, timeout=2)
        self.assertEqual(response.status_code, 200, response.text)
        name = self.sup.server.runs[-1]["parameters"]["_graph"]
        self.assertRegex(name, r"^g_[0-9a-f]{32}$")
        self.assertEqual(self.sup.server.dropped, [name])
        # the graph name is new per request
        self.run_template("risk/communities", {"deny": []}, timeout=2)
        self.assertNotEqual(self.sup.server.runs[-1]["parameters"]["_graph"], name)
        # also when the call ends at the budget
        response = self.run_template("risk/hang_algorithm", {"deny": []})
        self.assertEqual(response.status_code, 504)
        self.assertIn(self.sup.server.runs[-1]["parameters"]["_graph"], self.sup.server.dropped)
        self.assertEqual(self.sup.status().json()["open_projections"], 0)

    def test_nss17_the_sweeper_drops_any_projection_older_than_the_budget(self):
        self.sup.manager.track("g_" + "a" * 32)
        self.assertEqual(self.sup.manager.sweep(), 0)        # young: kept
        self.assertEqual(self.sup.status().json()["open_projections"], 1)
        self.sup.manager.projections["g_" + "a" * 32] -= 3600
        self.assertEqual(self.sup.manager.sweep(), 1)
        self.assertEqual(self.sup.server.dropped, ["g_" + "a" * 32])
        self.assertEqual(self.sup.status().json()["open_projections"], 0)

    def test_nss18_a_call_running_while_the_slot_is_re_pointed_returns_no_rows(self):
        def repoint():
            self.sup.manager.generation += 1
        self.sup.server.repoint_hook = repoint
        response = self.run_template("risk/repoint")
        self.assertEqual((response.status_code, code(response)), (503, "slot_not_ready"))
        self.assertNotIn("rows", response.text)

    def test_ont16_parallel_calls_use_at_most_the_pool(self):
        results = []
        threads = [threading.Thread(target=lambda: results.append(self.sup.query().status_code)) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        self.assertEqual(results, [200] * 8)
        self.assertEqual(self.sup.app.state.executor._max_workers, 4)


# ---------------------------------------------------------------- the load sequence: NSS-01 to NSS-09


class LoadSequence(SlotCase):
    def test_nss01_the_load_runs_the_seven_steps_in_order(self):
        with support.captured_stdout() as log:
            self.serve_a()
        steps = [json.loads(line)["detail"]["step"] for line in log.getvalue().splitlines() if '"load_step"' in line]
        self.assertEqual(steps, [1, 2, 3, 4, 5, 6, 7])
        events = [e[0] for e in self.sup.server.events]
        self.assertEqual(events, ["connect", "set_password", "indexes", "fastrp", "close", "connect", "identity",
                                  "write_probe"])
        self.assertEqual(self.sup.server.events[2], ("indexes", ("Fund", "Holding")))
        self.assertEqual(self.sup.server.events[3], ("fastrp", ("Fund", "Holding"), 256, 42))
        runs = self.sup.runs()
        self.assertEqual([r["program"] for r in runs], ["neo4j-admin", "neo4j", "neo4j"])
        snap = self.sup.manager.snapshot()
        self.assertEqual((snap["state"], snap["load_step"], snap["generation"], snap["build_id"]), ("ready", 7, 1, BUILD_A))

    def test_nss02_the_import_command(self):
        self.serve_a()
        argv = self.sup.runs()[0]["argv"]
        self.assertEqual(argv[:5], ["database", "import", "full", "neo4j", "--overwrite-destination=true"])
        self.assertIn("--threads=1", argv)
        self.assertIn("--id-type=string", argv)
        self.assertIn("--array-delimiter=;", argv)
        self.assertIn("--ignore-empty-strings=true", argv)
        folder = os.path.join(self.sup.slot_dir, "csv-1")
        self.assertIn(f"--nodes=Build={folder}/build.csv", argv)
        self.assertIn(f"--relationships=HELD_IN={folder}/e_held_in.csv", argv)
        env = self.sup.runs()[0]["env"]
        self.assertEqual(env["HEAP_SIZE"], "512m")
        # the import's output and report (they may hold row values) are deleted
        self.assertFalse(os.path.exists(os.path.join(self.sup.data_dir, "run", "import.out")))
        self.assertFalse(os.path.exists(os.path.join(self.sup.data_dir, "run", "import.report")))

    def test_nss03_writable_first_then_read_only_with_the_settings_of_branch_40(self):
        self.serve_a()
        first, second = self.sup.runs()[1], self.sup.runs()[2]
        self.assertEqual(first["argv"], ["console"])
        self.assertNotIn("\nserver.databases.read_only=", first["conf"])
        self.assertIn("\nserver.databases.read_only=neo4j", second["conf"])
        for conf in (first["conf"], second["conf"]):
            for line in ("server.memory.heap.max_size=768m", "server.memory.heap.initial_size=768m",
                         "server.memory.pagecache.size=64m", "server.default_listen_address=127.0.0.1",
                         "server.bolt.listen_address=127.0.0.1:7687", "server.http.enabled=false",
                         "db.logs.query.enabled=OFF", "db.logs.query.parameter_logging_enabled=false",
                         "dbms.security.allow_csv_import_from_file_urls=false", "db.transaction.timeout=25s",
                         f"server.directories.data={self.sup.data_dir}/data",
                         f"server.directories.logs={self.sup.data_dir}/logs"):
                self.assertIn(line, conf)
        conf_file = os.path.join(self.sup.data_dir, "conf", "neo4j.conf")
        self.assertEqual(os.stat(conf_file).st_mode & 0o777, 0o600)

    def test_nss04_the_password_never_leaves_the_supervisor(self):
        with support.captured_stdout() as log:
            self.serve_a()
            status = self.sup.status()
        for run in self.sup.runs():
            self.assertNotIn(PASSWORD, json.dumps(run))  # not in argv, env or conf of any child
        self.assertNotIn(PASSWORD, log.getvalue())
        self.assertNotIn(PASSWORD, status.text)
        self.assertNotIn(PASSWORD, repr(self.sup.manager.current))
        for root, _, files in os.walk(self.sup.data_dir):
            for name in files:
                with open(os.path.join(root, name), "rb") as handle:
                    self.assertNotIn(PASSWORD.encode(), handle.read(), name)

    def test_nss05_nothing_is_admitted_before_step_7(self):
        import threading as t

        self.sup.server.block["indexes"] = t.Event()
        write = support.write_csv
        write(self.sup.slot_dir)
        support.write_assignment(self.sup.slot_dir, assignment_doc(1))
        runner = t.Thread(target=self.sup.manager.step)
        runner.start()
        deadline = time.time() + 10
        while self.sup.manager.snapshot()["load_step"] != 3 and time.time() < deadline:
            time.sleep(0.05)
        snap = self.sup.manager.snapshot()
        self.assertEqual((snap["state"], snap["load_step"]), ("starting", 3))
        self.assertEqual(code(self.sup.query()), "slot_not_ready")
        self.assertEqual(self.sup.client.get("/readyz").status_code, 503)
        self.sup.server.block["indexes"].set()
        runner.join(20)
        self.assertEqual(self.sup.query().status_code, 200)

    def test_nss06_a_build_that_is_not_what_the_file_says_is_never_ready(self):
        self.sup.server.identity = [{"build_id": BUILD_A, "projection": "risk", "wall_scope": "eu-m002", "region": "EU"}]
        self.sup.assign(assignment_doc(1))
        snap = self.sup.manager.snapshot()
        self.assertEqual((snap["state"], snap["reason"], snap["load_step"]), ("failed", "identity_probe_failed", 6))
        self.assertIsNone(self.sup.process.process)
        self.assertEqual(code(self.sup.query()), "slot_not_ready")
        # two :Build nodes are not one
        self.sup.server.identity = [dict(self.sup.server.identity[0], wall_scope="eu-m001")] * 2
        time.sleep(1.1)
        self.sup.manager.step()
        self.assertEqual(self.sup.manager.snapshot()["reason"], "identity_probe_failed")

    def test_nss06_a_server_that_accepts_a_write_is_never_ready(self):
        self.sup.server.read_only = False
        self.sup.assign(assignment_doc(1))
        snap = self.sup.manager.snapshot()
        self.assertEqual((snap["state"], snap["reason"]), ("failed", "load_failed"))

    def test_nss07_a_failed_import_leaves_the_slot_failed_and_is_retried(self):
        self.sup.control(import_exit=1)
        self.sup.assign(assignment_doc(1))
        snap = self.sup.manager.snapshot()
        self.assertEqual((snap["state"], snap["reason"], snap["load_step"]), ("failed", "load_failed", 1))
        self.assertIsNone(self.sup.process.process)
        self.assertEqual(self.sup.client.get("/readyz").status_code, 503)
        self.sup.control(import_exit=0)
        time.sleep(1.1)
        self.sup.manager.step()
        self.assertEqual(self.sup.manager.state, "ready")
        self.assertEqual(self.sup.process.imports, 2)

    def test_nss07_a_failed_step_3_or_4_leaves_the_slot_failed(self):
        for step, name in ((3, "indexes"), (4, "fastrp")):
            sup = Supervisor()
            self.addCleanup(sup.close)
            sup.server.fail.add(name)
            sup.assign(assignment_doc(1))
            snap = sup.manager.snapshot()
            self.assertEqual((snap["state"], snap["reason"], snap["load_step"]), ("failed", "load_failed", step))

    def test_nss08_a_newer_assignment_during_the_load_ends_it(self):
        import threading as t

        self.sup.server.block["indexes"] = t.Event()
        support.write_csv(self.sup.slot_dir)
        support.write_assignment(self.sup.slot_dir, assignment_doc(1))
        runner = t.Thread(target=self.sup.manager.step)
        runner.start()
        deadline = time.time() + 10
        while self.sup.manager.snapshot()["load_step"] != 3 and time.time() < deadline:
            time.sleep(0.05)
        support.write_csv(self.sup.slot_dir, "csv-2", BUILD_B)
        support.write_assignment(self.sup.slot_dir, assignment_doc(2, BUILD_B, folder="csv-2"))
        self.sup.server.block["indexes"].set()
        runner.join(20)
        self.assertNotEqual(self.sup.manager.state, "ready")
        self.sup.server.identity = [{"build_id": BUILD_B, "projection": "risk", "wall_scope": "eu-m001", "region": "EU"}]
        self.sup.manager.step()
        snap = self.sup.manager.snapshot()
        self.assertEqual((snap["state"], snap["generation"], snap["build_id"]), ("ready", 2, BUILD_B))

    def test_nss09_the_password_is_set_at_the_first_start_only(self):
        self.serve_a()
        self.assertEqual([e for e in self.sup.server.events if e[0] == "set_password"], [("set_password",)])


# ---------------------------------------------------------------- the assignment and re-pointing: ONT-06, ONT-07


class Repointing(SlotCase):
    def test_ont06_a_renamed_file_stops_the_server_wipes_and_loads_the_new_build(self):
        self.serve_a()
        first = self.sup.process.process.pid
        old_session = self.sup.keys.session()
        self.sup.server.identity = [{"build_id": BUILD_B, "projection": "risk", "wall_scope": "eu-m002", "region": "EU"}]
        self.sup.assign(dict(assignment_doc(2, BUILD_B, folder="csv-2"), wall_scope="eu-m002"))
        with self.assertRaises(ProcessLookupError):
            os.kill(first, 0)
        snap = self.sup.manager.snapshot()
        self.assertEqual((snap["state"], snap["generation"], snap["build_id"], snap["wall_scope"]),
                         ("ready", 2, BUILD_B, "eu-m002"))
        self.assertEqual(self.sup.process.imports, 2)
        self.sup.manager.step()  # nothing changed: nothing restarts
        self.assertEqual(self.sup.process.imports, 2)
        response = self.sup.query(token=old_session)
        self.assertEqual((response.status_code, code(response)), (403, "slot_assignment_mismatch"))
        new = self.sup.keys.session(wall_scope="eu-m002", walls=["M-EU-002"])
        response = self.sup.query({"template_id": "risk/fund_holdings", "parameters": {"fund": "F"}, "build_id": BUILD_B},
                                  token=new)
        self.assertEqual(response.json()["rows"][0][0], BUILD_B)

    def test_ont07_a_half_written_temporary_file_is_ignored(self):
        support.write_csv(self.sup.slot_dir)
        temporary = os.path.join(self.sup.slot_dir, "assignment.json.tmp")
        with open(temporary, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(assignment_doc(1))[:40])
        self.sup.manager.step()
        self.assertEqual((self.sup.manager.state, self.sup.process.imports), ("idle", 0))
        with open(temporary, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(assignment_doc(1)))
        self.sup.manager.step()
        self.assertEqual((self.sup.manager.state, self.sup.process.imports), ("idle", 0))
        os.replace(temporary, os.path.join(self.sup.slot_dir, "assignment.json"))
        self.sup.manager.step()
        self.assertEqual((self.sup.manager.state, self.sup.process.imports), ("ready", 1))

    def test_nss20_a_freed_slot_stops_the_jvm_and_deletes_its_data_logs_and_transaction_logs(self):
        self.serve_a()
        pid = self.sup.process.process.pid
        self.assertTrue(os.path.isdir(os.path.join(self.sup.data_dir, "data", "transactions")))
        self.sup.assign(assignment_doc(2, state="idle"))
        self.assertEqual(self.sup.manager.snapshot()["state"], "idle")
        self.assertIsNone(self.sup.process.process)
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)
        self.assertEqual(os.listdir(self.sup.data_dir), [])
        self.assertEqual(code(self.sup.query()), "slot_idle")

    def test_nss20_a_removed_file_frees_the_slot(self):
        self.serve_a()
        os.remove(os.path.join(self.sup.slot_dir, "assignment.json"))
        self.sup.manager.step()
        self.assertEqual((self.sup.manager.state, self.sup.process.process), ("idle", None))
        self.assertEqual(os.listdir(self.sup.data_dir), [])

    def test_c13_assignments_that_name_anything_else_are_invalid(self):
        bad = {
            "an Ontop assignment": dict(assignment_doc(1), engine="ontop"),
            "no engine": {k: v for k, v in assignment_doc(1).items() if k != "engine"},
            "another slot number": assignment_doc(1, slot_no=4),
            "another region": assignment_doc(1, region="US"),
            "no password": dict(assignment_doc(1), neo4j={}),
            "a short password": assignment_doc(1, password="short"),
            "a password with a quote": assignment_doc(1, password="a" * 30 + "'"),
            "a label with a backtick": assignment_doc(1, **{"import": {"nodes": [
                {"label": "Build", "files": ["build.csv"]}, {"label": "Fund` RETURN 1 //", "files": ["n_fund.csv"]}]}}),
            "a type in lower case": assignment_doc(1, **{"import": {"relationships": [
                {"type": "held_in", "files": ["e_held_in.csv"]}]}}),
            "a file that climbs out": assignment_doc(1, **{"import": {"nodes": [
                {"label": "Build", "files": ["../../etc/passwd.csv"]}]}}),
            "a missing file": assignment_doc(1, **{"import": {"nodes": [
                {"label": "Build", "files": ["build.csv"]}, {"label": "Fund", "files": ["nope.csv"]}]}}),
            "no Build node": assignment_doc(1, **{"import": {"nodes": [{"label": "Fund", "files": ["n_fund.csv"]}]}}),
            "a folder that climbs out": assignment_doc(1, **{"import": {"dir": "../x"}}),
            "a folder that is not there": assignment_doc(1, **{"import": {"dir": "csv-99"}}),
            "a probe value with a quote": assignment_doc(1, wall_scope='eu-m001" }) //'),
            "a bad build id": assignment_doc(1, build_id="b_XYZ"),
            "version 2": assignment_doc(1, version=2),
            "an unknown state": dict(assignment_doc(1), state="busy"),
            "not JSON": "{not json",
            "not an object": "[1, 2]",
        }
        support.write_csv(self.sup.slot_dir)
        for generation, (name, document) in enumerate(bad.items(), start=1):
            if isinstance(document, dict):
                document = dict(document, generation=generation)
            self.sup.assign(document, csv=False)
            self.assertEqual(self.sup.manager.state, "assignment_invalid", name)
            self.assertIsNone(self.sup.process.process, name)
            self.assertEqual(self.sup.process.imports, 0, name)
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
        self.assertEqual(self.sup.process.imports, 1)


# ---------------------------------------------------------------- health: ONT-08, ONT-09, the :Build re-check


class Health(SlotCase):
    def test_ont08_no_assignment_means_idle_and_no_java(self):
        self.sup.manager.step()
        self.assertEqual(self.sup.manager.state, "idle")
        self.assertIsNone(self.sup.process.process)
        self.assertEqual(self.sup.process.starts, 0)
        self.assertEqual(support.java_processes(), [])
        ready = self.sup.client.get("/readyz")
        self.assertEqual((ready.status_code, ready.json()),
                         (200, {"status": "ready", "checks": {"assignment": True, "endpoint": True}}))
        self.assertEqual(code(self.sup.query()), "slot_idle")
        self.assertEqual(self.sup.client.get("/healthz").json(), {"status": "ok", "service": support.SLOT, "cell": "eu"})

    def test_ont09_a_server_that_dies_is_reported_and_started_again_from_its_store(self):
        self.serve_a()
        os.killpg(self.sup.process.process.pid, signal.SIGKILL)
        self.sup.process.process.wait()
        self.sup.manager.step()
        snap = self.sup.manager.snapshot()
        self.assertEqual((snap["state"], snap["reason"]), ("failed", "child_exited"))
        self.assertEqual(self.sup.client.get("/readyz").status_code, 503)
        self.assertEqual(code(self.sup.query()), "slot_not_ready")
        time.sleep(1.1)
        self.sup.manager.step()
        self.assertEqual(self.sup.manager.snapshot()["state"], "ready")
        self.assertEqual((self.sup.process.imports, self.sup.process.starts), (1, 3))
        self.assertIn("server.databases.read_only=neo4j", self.sup.runs()[-1]["conf"])

    def test_ont09_repeated_failure_stays_unhealthy_with_a_reason_and_backs_off(self):
        self.serve_a()
        self.sup.control(die_after=0.2)
        os.killpg(self.sup.process.process.pid, signal.SIGKILL)
        self.sup.process.process.wait()
        self.sup.manager.step()
        time.sleep(1.1)
        self.sup.manager.step()              # restarted; the server dies again 0.2 s later
        time.sleep(0.5)
        self.sup.manager.step()
        snap = self.sup.manager.snapshot()
        self.assertEqual((snap["state"], snap["reason"]), ("failed", "child_exited"))
        starts = self.sup.process.starts
        self.sup.manager.step()              # inside the doubled back-off: no new start
        self.assertEqual(self.sup.process.starts, starts)
        self.assertEqual(self.sup.client.get("/readyz").json()["checks"], {"assignment": True, "endpoint": False})

    def test_nss21_build_is_re_checked_while_ready_and_a_mismatch_fails_the_slot(self):
        self.sup.close()
        self.sup = Supervisor({"NEO4J_PROBE_SECONDS": "1"})
        self.serve_a()
        first = self.sup.manager.snapshot()["last_probe_at"]
        time.sleep(1.1)
        self.sup.manager.step()
        self.assertEqual(self.sup.manager.state, "ready")
        self.assertGreaterEqual(self.sup.manager.snapshot()["last_probe_at"], first)
        self.sup.server.identity = [{"build_id": BUILD_B, "projection": "risk", "wall_scope": "eu-m001", "region": "EU"}]
        time.sleep(1.1)
        self.sup.manager.step()
        snap = self.sup.manager.snapshot()
        self.assertEqual((snap["state"], snap["reason"]), ("failed", "identity_probe_failed"))
        self.assertEqual(code(self.sup.query()), "slot_not_ready")

    def test_nss21_three_unanswered_re_checks_fail_the_slot(self):
        self.sup.close()
        self.sup = Supervisor({"NEO4J_PROBE_SECONDS": "1"})
        self.serve_a()
        self.sup.server.identity_error = True
        time.sleep(1.1)
        for _ in range(3):
            self.sup.manager.step()
            if self.sup.manager.state != "ready":
                break
            time.sleep(1.05)
        self.assertEqual(self.sup.manager.snapshot()["reason"], "probe_failed")

    def test_c27_status_needs_the_assertion_only_and_enforces_the_caller_list(self):
        self.serve_a()
        response = self.sup.status("projection-builder")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual({k: body[k] for k in ("mode", "engine", "state", "reason", "load_step", "generation", "build_id",
                                                "projection", "wall_scope", "region", "open_projections")},
                         {"mode": "slot", "engine": "neo4j", "state": "ready", "reason": None, "load_step": 7,
                          "generation": 1, "build_id": BUILD_A, "projection": "risk", "wall_scope": "eu-m001",
                          "region": "EU", "open_projections": 0})
        self.assertNotIn("password", response.text)
        self.assertEqual(code(self.sup.status("agent-risk-m001")), "caller_not_allowed")
        self.assertEqual(code(self.sup.client.get("/v1/status")), "assertion_missing")

    def test_nss22_only_the_supervisor_paths_are_served(self):
        self.serve_a()
        for method, path in (("POST", "/v1/sparql"), ("GET", "/db/neo4j/tx"), ("POST", "/db/neo4j/tx/commit"),
                             ("GET", "/browser/"), ("GET", "/"), ("GET", "/v1/run/../../db")):
            response = self.sup.client.request(method, path)
            self.assertIn(response.status_code, (404, 405), path)
        self.assertEqual(self.sup.client.get("/v1/run").status_code, 405)
        self.assertEqual(self.sup.server.runs, [])

    def test_c28_logs_hold_no_parameter_no_deny_id_no_password_no_token(self):
        token = self.sup.keys.session()
        with support.captured_stdout() as log:
            self.serve_a()
            self.sup.query({"template_id": "risk/fund_holdings", "parameters": {"fund": "SECRET-FUND-VALUE"},
                            "build_id": BUILD_A}, token=token)
            self.sup.query({"template_id": "risk/reach", "parameters": {"issuer": "SECRET-ISSUER", "deny": [DENY_MARKER]},
                            "build_id": BUILD_A}, token=token)
            self.sup.query({"template_id": "risk/fund_holdings", "parameters": {"fund": "SECRET-FUND-VALUE"},
                            "build_id": BUILD_B}, token=token)
            self.sup.query({"cypher": "MATCH (n) RETURN n SECRETTEXT", "build_id": BUILD_A}, token=token)
            self.sup.status()
        text = log.getvalue()
        self.assertIn('"run_served"', text)
        self.assertIn('"admission_refused"', text)
        for secret in ("SECRET-FUND-VALUE", "SECRET-ISSUER", DENY_MARKER, "SECRETTEXT", "MATCH", PASSWORD, token,
                       token.split(".")[2], "a value of a row"):
            self.assertNotIn(secret, text)
        for line in text.splitlines():
            json.loads(line)  # one JSON object per line


# ---------------------------------------------------------------- settings, CPU, start and stop


class SettingsAndProcess(unittest.TestCase):
    def load(self, env):
        from ifp_common.settings import SettingsError, load
        from supervisor.settings import Settings

        with support.environment(env):
            try:
                return load(Settings)
            except SettingsError as error:
                return error

    def test_nss23_slot_settings_and_their_defaults(self):
        s = self.load(support.SLOT_ENV)
        self.assertEqual((s.slot_number, s.slot_dir, s.slot_data_dir, s.neo4j_heap_mb, s.neo4j_pagecache_mb,
                          s.neo4j_query_timeout_seconds, s.neo4j_timeout_margin_seconds, s.neo4j_probe_seconds,
                          s.neo4j_pool_max, s.neo4j_cpuset, s.session_audiences, s.allowed_callers),
                         (3, "/run/ifp/slot", "/slot", 768, 64, 20, 5, 30, 4, "auto", ("ontop-slot",),
                          ("query-api", "systems-query", "xregion-query", "projection-builder")))
        self.assertEqual(s.wait_limit_seconds, 30)

    def test_nss23_wrong_settings_are_refused(self):
        from ifp_common.settings import SettingsError

        bad = [
            dict(support.SLOT_ENV, NEO4J_MODE="steward"),
            dict(support.SLOT_ENV, NEO4J_MODE="dev"),
            dict(support.SLOT_ENV, SLOT_NO="15"),
            dict(support.SLOT_ENV, SLOT_NO="04"),                    # IFP_SERVICE says slot 03
            dict(support.SLOT_ENV, IFP_SERVICE="ontop-slot-03"),
            dict(support.SLOT_ENV, IFP_CELL="global", IFP_REGION="GLOBAL"),
            dict(support.SLOT_ENV, NEO4J_QUERY_TIMEOUT_SECONDS="22"),  # 22 + 5 > db.transaction.timeout
            dict(support.SLOT_ENV, NEO4J_CPUSET="0-3; rm -rf /"),
            dict(support.SLOT_ENV, NEO4J_SESSION_AUDIENCES="ontop-steward"),
            dict(support.SLOT_ENV, NEO4J_HEAP_MB="0"),
        ]
        for env in bad:
            self.assertIsInstance(self.load(env), SettingsError, env)

    def test_nss24_cpu_pinning(self):
        from supervisor.neo4j_process import cpu_list

        self.assertEqual(cpu_list("auto", 12), "4-11")
        self.assertEqual(cpu_list("auto", 5), "4-4")
        self.assertIsNone(cpu_list("auto", 4))
        self.assertIsNone(cpu_list("off", 12))
        self.assertEqual(cpu_list("6-9", 12), "6-9")

    def test_nss24_the_jvm_and_the_import_run_under_taskset_when_pinned(self):
        from supervisor.neo4j_process import Neo4jProcess

        process = Neo4jProcess(data_dir="/tmp/x", neo4j_home="/var/lib/neo4j", conf_template="/dev/null", heap_mb=768,
                               pagecache_mb=64, import_heap_mb=512, import_off_heap_mb=256, cpuset="4-11",
                               import_timeout=1)
        a = type("A", (), {"nodes": (("Build", ("/s/b.csv",)),), "relationships": ()})()
        self.assertEqual(process.import_command(a)[:3], ["taskset", "-c", "4-11"])

    def run_supervisor(self, env):
        full = {"PATH": os.environ["PATH"], "HOME": "/tmp", "PYTHONPATH": "/opt/ifp"}
        full.update(env)
        return subprocess.Popen([sys.executable, "-m", "supervisor"], cwd="/opt/ifp", env=full,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def test_a_wrong_setting_stops_the_start_with_exit_code_64(self):
        process = self.run_supervisor(dict(support.SLOT_ENV, NEO4J_MODE="steward"))
        out, err = process.communicate(timeout=30)
        self.assertEqual(process.returncode, 64)
        self.assertIn(b"NEO4J_MODE", err)

    def test_the_process_waits_for_the_keys_serves_idle_and_ends_with_0_on_sigterm(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            port = support.free_port()
            keys_dir, slot_dir, data_dir = (os.path.join(tmp, n) for n in ("keys", "slot", "data"))
            os.makedirs(slot_dir)
            os.makedirs(data_dir)
            process = self.run_supervisor(dict(support.SLOT_ENV, IFP_KEYS_DIR=keys_dir, SLOT_DIR=slot_dir,
                                               SLOT_DATA_DIR=data_dir, NEO4J_SUPERVISOR_PORT=str(port)))
            lines: list[str] = []
            reader = threading.Thread(target=lambda: lines.extend(l.decode() for l in process.stdout), daemon=True)
            reader.start()
            try:
                deadline = time.time() + 30
                while not any('"keys_not_ready"' in line for line in list(lines)):
                    self.assertLess(time.time(), deadline, "the supervisor never said it waits for the keys")
                    time.sleep(0.2)
                with self.assertRaises(OSError):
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
                self.assertLess(time.time() - started, 10)
                events = [json.loads(line)["event"] for line in lines if line.startswith("{")]
                self.assertIn("supervisor_stopped", events)
                self.assertIn("templates_loaded", events)
            finally:
                if process.poll() is None:
                    process.kill()

    def test_shutdown_stops_the_jvm(self):
        sup = Supervisor()
        self.addCleanup(sup.close)
        sup.assign(assignment_doc(1))
        pid = sup.process.process.pid
        sup.manager.shutdown()
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)


class GraphValues(unittest.TestCase):
    """The value conversion of graph.py, without a server."""

    def test_nss15_values_are_json_and_graph_objects_are_refused(self):
        import datetime

        from supervisor.graph import ResultNotScalar, to_json_value

        self.assertEqual(to_json_value([1, "a", None, True, 2.5, {"k": [1]}]), [1, "a", None, True, 2.5, {"k": [1]}])
        self.assertEqual(to_json_value(datetime.date(2026, 6, 30)), "2026-06-30")
        self.assertIsNone(to_json_value(float("nan")))
        try:
            from neo4j.time import Date, DateTime
            import pytz

            self.assertEqual(to_json_value(Date(2026, 6, 30)), "2026-06-30")
            self.assertEqual(to_json_value(DateTime(2026, 7, 15, 23, 59, 59, tzinfo=pytz.UTC)), "2026-07-15T23:59:59.000000000Z")
        except ImportError:
            pass

        class Node:
            pass
        with self.assertRaises(ResultNotScalar):
            to_json_value(Node())

    def test_nss16_error_classes(self):
        from supervisor.graph import RunFailed, RunRejected, RunTimeout, classify

        def err(code):
            return type("E", (Exception,), {"code": code})()
        self.assertIsInstance(classify(err("Neo.ClientError.Transaction.TransactionTimedOutClientConfiguration")), RunTimeout)
        self.assertIsInstance(classify(err("Neo.TransientError.Transaction.Terminated")), RunTimeout)
        self.assertIsInstance(classify(err("Neo.ClientError.General.WriteOnReadOnlyAccessDatabase")), RunRejected)
        self.assertIsInstance(classify(err("Neo.ClientError.Procedure.ProcedureNotFound")), RunRejected)
        self.assertIsInstance(classify(err("Neo.TransientError.General.OutOfMemoryError")), RunFailed)


# ---------------------------------------------------------------- the image: ONT-24 and its shape


@unittest.skipUnless(os.path.isdir("/opt/ifp/tests/image"), "runs in the image's test stage")
class Image(unittest.TestCase):
    def test_ont24_the_base_image_is_referenced_by_fingerprint_and_gds_by_checksum(self):
        with open("/opt/ifp/tests/image/Dockerfile", encoding="utf-8") as handle:
            text = handle.read()
        froms = [line for line in text.splitlines() if line.startswith("FROM neo4j:")]
        self.assertTrue(froms)
        for line in froms:
            self.assertRegex(line, r"^FROM neo4j:5\.26\.\d+-community@sha256:[0-9a-f]{64} AS ")
        self.assertRegex(text, r"ADD --checksum=sha256:[0-9a-f]{64} --chmod=0644 \\\n\s+https://graphdatascience\.ninja/")

    def test_ont24_the_accepted_alerts_and_licences_are_listed(self):
        with open("/opt/ifp/tests/image/neo4j.md", encoding="utf-8") as handle:
            text = handle.read()
        with open("/opt/ifp/tests/image/Dockerfile", encoding="utf-8") as handle:
            recipe = handle.read()
        import re

        self.assertIn(re.search(r"neo4j:5\.26\.\d+-community@(sha256:[0-9a-f]{64})", recipe).group(1), text)
        for needle in ("GPLv3", "pre-release agreement", "debug.log", "dbms.*", "scanner", "item 23"):
            self.assertIn(needle, text)

    def test_the_supervisor_is_the_entry_point_and_runs_as_10001(self):
        self.assertEqual((os.getuid(), os.getgid()), (10001, 10001))
        self.assertTrue(os.path.isfile("/opt/ifp/supervisor/__main__.py"))
        self.assertTrue(os.access("/var/lib/neo4j/bin/neo4j-admin", os.X_OK))
        self.assertTrue(os.access("/usr/bin/taskset", os.X_OK))

    def test_the_release_and_the_policy_data_are_baked_in(self):
        for contract in ("research", "risk", "client", "trading", "ops", "sys-sample-dashboard", "_platform"):
            self.assertTrue(os.path.isdir(f"/opt/ifp/generated/templates/{contract}"), contract)
        self.assertTrue(os.path.isfile("/app/generated/policy/data.json"))
        self.assertTrue(os.path.isfile("/opt/ifp/neo4j-slot/neo4j.conf"))

    def test_python_is_the_pinned_one_with_ifp_common_and_the_driver(self):
        self.assertEqual(sys.version_info[:3], (3, 13, 18))
        import ifp_common.deps  # noqa: F401
        import neo4j

        self.assertEqual(neo4j.__version__, "5.28.8")
        self.assertFalse(os.path.exists("/opt/python/bin/pip"))


if __name__ == "__main__":
    unittest.main()
