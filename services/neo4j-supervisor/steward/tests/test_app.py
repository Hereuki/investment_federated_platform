"""The HTTP side of steward mode at L1 (docs/test-plans/neo4j-supervisor.md: ONT-05, ONT-47, the L1
halves of ONT-54 to ONT-57, and ONT-58 to ONT-82 through the route). Neo4j is a fake driver that
records every text it is given: a refusal is proven to happen before any text reaches Neo4j.
"""

from __future__ import annotations

import json
import time
import unittest

from support import ALLWALLS_ENV, Neo4jError, Supervisor, all_walls, captured_stdout

HOSTILE = {   # ONT-58 to ONT-82: one statement per command (test_clauses holds every case of the plan)
    "ONT-58": "SHOW TRANSACTIONS", "ONT-59": "TERMINATE TRANSACTIONS 'neo4j-transaction-1'",
    "ONT-60": "SHOW SETTINGS", "ONT-61": "SHOW PROCEDURES", "ONT-62": "CREATE USER x SET PASSWORD 'y'",
    "ONT-64a": "USE system SHOW USERS", "ONT-65": "CALL dbms.listConfig()", "ONT-66": "CALL dbms.killConnections([])",
    "ONT-67": "CALL db.labels()", "ONT-68a": "EXPLAIN MATCH (n) RETURN n", "ONT-68b": "PROFILE MATCH (n) RETURN n",
    "ONT-68c": "CYPHER runtime=slotted MATCH (n) RETURN n", "ONT-69": "MATCH (n) DETACH DELETE n",
    "ONT-70a": "LOAD CSV FROM 'file:///etc/passwd' AS r RETURN r", "ONT-73b": "MATCH (n) RETURN n; MATCH (m) RETURN m",
    "ONT-75": "MATCH (n) WHERE EXISTS { CALL dbms.listConfig() YIELD name RETURN name } RETURN n",
    "ONT-80": "SHOW TRANSACTIONS YIELD transactionId AS t TERMINATE TRANSACTIONS t",
}


class Admission(unittest.TestCase):
    def setUp(self):
        self.sup = Supervisor()
        self.sup.make_ready()

    def tearDown(self):
        self.sup.close()

    def test_ont57_a_steward_query_is_answered_with_the_load_stamp(self):
        self.sup.driver.columns, self.sup.driver.rows = ("id",), (("ISS-1",), ("ISS-2",))
        answer = self.sup.query({"query": "MATCH (n:Issuer) RETURN n.id AS id"})
        self.assertEqual(answer.status_code, 200, answer.text)
        body = answer.json()
        self.assertEqual(set(body), {"columns", "rows", "truncated", "load_stamp"})
        self.assertEqual((body["columns"], body["rows"], body["truncated"]), (["id"], [["ISS-1"], ["ISS-2"]], False))
        self.assertEqual(body["load_stamp"], {"role": "steward_ro", "loaded_at": "2026-12-25T12:00:00Z",
                                              "batch": "bat_" + "1" * 32, "recorded_up_to": "2026-12-25T11:59:00Z"})

    def test_ont55_guard3_a_read_transaction_on_the_database_neo4j(self):
        self.sup.query()
        session = self.sup.driver.sessions[-1]
        self.assertEqual((session["database"], session["default_access_mode"]), ("neo4j", "READ"))
        self.assertIn(("begin", 20), self.sup.driver.calls)            # guard 4: the timeout
        self.assertEqual(self.sup.driver.texts(), ["EXPLAIN MATCH (n:Issuer) RETURN n.id", "MATCH (n:Issuer) RETURN n.id"])

    def test_only_steward_query_may_call(self):  # checks 1 and 2
        for caller in ("query-api", "oversight-service", "agent-risk-m001"):
            with self.subTest(caller):
                answer = self.sup.query(caller=caller)
                self.assertEqual((answer.status_code, answer.json()["error"]["code"]), (403, "caller_not_allowed"))
        self.assertEqual(self.sup.query(assertion="").status_code, 401)
        self.assertEqual(self.sup.driver.texts(), [])

    def test_check3_the_session_audience_neo4j_steward(self):
        answer = self.sup.query(claims={"aud": ["steward-query", "ontop-steward"]})
        self.assertEqual((answer.status_code, answer.json()["error"]["code"]), (403, "session_wrong_audience"),
                         "the Ontop audience is not one of a Neo4j steward instance")
        self.assertEqual(self.sup.query(token="not-a-token").status_code, 401)
        self.assertEqual(self.sup.driver.texts(), [])

    def test_ont47_check8_a_steward_session(self):
        for claims in ({"kind": "agent", "agent": "risk", "projection": "risk", "contract": "risk", "holder": "agent-risk-m001",
                        "wall_scope": "eu-m001", "walls": ["M-EU-001"], "flags": {"steward": False}},
                       {"flags": {"steward": False}}):
            with self.subTest(claims):
                answer = self.sup.query(claims=claims)
                # refused by the token check itself (401) or by check 8 (403): never by Neo4j
                self.assertIn((answer.status_code, answer.json()["error"]["code"]),
                              ((403, "steward_session_required"), (401, "session_invalid")))
        self.assertEqual(self.sup.query().status_code, 200)

    def test_check10_the_state(self):
        for state, code in (("idle", "slot_idle"), ("loading", "slot_loading"), ("draining", "slot_not_ready"),
                            ("failed", "slot_not_ready")):
            with self.subTest(state):
                with self.sup.instance._lock:
                    self.sup.instance.state = state
                answer = self.sup.query()
                self.assertEqual((answer.status_code, answer.json()["error"]["code"]), (503, code))
        self.assertEqual(self.sup.driver.texts(), [])

    def test_check11_the_body(self):
        for body in ({}, {"query": ""}, {"query": 5}, {"query": "MATCH (n) RETURN n", "params": {}},
                     {"query": "MATCH (n) RETURN n", "timeout_seconds": 0},
                     {"query": "MATCH (n) RETURN n", "timeout_seconds": 21},
                     {"query": "MATCH (n) RETURN n", "row_limit": 1001},
                     {"query": "MATCH (n) RETURN n", "row_limit": True},
                     {"query": "MATCH (n) RETURN n", "row_cap": 5},
                     {"query": "MATCH (n) RETURN n", "build_id": "b_" + "0" * 32},
                     {"query": "MATCH (n) RETURN n " + "x" * 8000}):
            with self.subTest(body=str(body)[:60]):
                answer = self.sup.query(body)
                self.assertEqual((answer.status_code, answer.json()["error"]["code"]), (422, "validation_failed"))
        self.assertEqual(self.sup.query(raw=b"{not json").status_code, 422)
        self.assertEqual(self.sup.query(raw=b"[1]").status_code, 422)
        self.assertEqual(self.sup.driver.texts(), [])


class Guards(unittest.TestCase):
    def setUp(self):
        self.sup = Supervisor()
        self.sup.make_ready()

    def tearDown(self):
        self.sup.close()

    def test_ont58_to_82_hostile_commands_never_reach_neo4j(self):
        with captured_stdout() as out:
            for case, text in HOSTILE.items():
                with self.subTest(case):
                    answer = self.sup.query({"query": text})
                    self.assertEqual((answer.status_code, answer.json()["error"]["code"]), (422, "cypher_rejected"))
        self.assertEqual(self.sup.driver.texts(), [], "nothing reached Neo4j, not even EXPLAIN")
        self.assertEqual(self.sup.driver.sessions, [])
        reasons = {json.loads(line)["detail"].get("reason") for line in out.getvalue().splitlines()
                   if line.startswith("{") and '"admission_refused"' in line}
        self.assertEqual(reasons, {"clause_not_allowed"})

    def test_ont73c_a_text_that_does_not_parse(self):
        with captured_stdout() as out:
            answer = self.sup.query({"query": "MATCH (n) WHERE n.name = 'x RETURN n"})
        self.assertEqual(answer.json()["error"]["code"], "cypher_rejected")
        self.assertIn('"reason": "parse_failed"', out.getvalue())

    def test_ont54_guard2_the_query_type_must_be_r(self):
        for query_type in ("rw", "w", "s", None):
            with self.subTest(query_type), captured_stdout() as out:
                self.sup.driver.calls.clear()
                self.sup.driver.explain_type = query_type
                answer = self.sup.query()
                self.assertEqual((answer.status_code, answer.json()["error"]["code"]), (422, "cypher_rejected"))
                self.assertEqual(self.sup.driver.texts(), ["EXPLAIN MATCH (n:Issuer) RETURN n.id"], "only EXPLAIN ran")
                self.assertIn('"reason": "query_type_not_read"', out.getvalue())

    def test_ont54_guard2_an_explain_error_refuses(self):
        self.sup.driver.explain_error = Neo4jError("Neo.ClientError.Statement.SyntaxError")
        with captured_stdout() as out:
            answer = self.sup.query()
        self.assertEqual((answer.status_code, answer.json()["error"]["code"]), (422, "cypher_rejected"))
        self.assertNotIn(("begin", 20), self.sup.driver.calls)
        self.assertIn('"reason": "explain_failed"', out.getvalue())

    def test_ont56_guard4_the_row_limit(self):
        self.sup.driver.rows = tuple((i,) for i in range(30))
        body = self.sup.query({"query": "MATCH (n) RETURN n.id", "row_limit": 10}).json()
        self.assertEqual((len(body["rows"]), body["truncated"]), (10, True))
        self.assertIn(("rollback",), self.sup.driver.calls)
        body = self.sup.query({"query": "MATCH (n) RETURN n.id"}).json()
        self.assertEqual(len(body["rows"]), 30, "default row_limit 200")

    def test_ont56_guard4_the_timeout_and_memory(self):
        for code, status, error in (("Neo.ClientError.Transaction.TransactionTimedOutClientConfiguration", 504, "query_timeout"),
                                    ("Neo.TransientError.General.MemoryPoolOutOfMemoryError", 502, "neo4j_error"),
                                    ("Neo.ClientError.Statement.ArithmeticError", 422, "cypher_rejected"),
                                    ("Neo.DatabaseError.General.UnknownError", 502, "neo4j_error")):
            with self.subTest(code):
                self.sup.driver.run_error = Neo4jError(code)
                answer = self.sup.query()
                self.assertEqual((answer.status_code, answer.json()["error"]["code"]), (status, error))

    def test_guard4_the_answer_size(self):
        sup = Supervisor({"RUN_MAX_RESULT_BYTES": "200"})
        try:
            sup.make_ready()
            sup.driver.rows = tuple(("x" * 50,) for _ in range(10))
            answer = sup.query()
            self.assertEqual((answer.status_code, answer.json()["error"]["code"]), (413, "result_too_large"))
        finally:
            sup.close()

    def test_a_reload_during_the_query_refuses_its_answer(self):
        instance = self.sup.instance
        original = self.sup.driver.session

        def session(**kwargs):
            with instance._lock:
                instance.load_stamp = dict(instance.load_stamp, loaded_at="2026-12-25T13:00:00Z")
            return original(**kwargs)

        self.sup.driver.session = session
        answer = self.sup.query()
        self.assertEqual((answer.status_code, answer.json()["error"]["code"]), (503, "slot_not_ready"))

    def test_the_text_is_never_logged(self):
        marker = "MARKER-7f3a9c"
        with captured_stdout() as out:
            self.sup.query({"query": f"MATCH (n) WHERE n.id = '{marker}' RETURN n"})
            self.sup.query({"query": f"SHOW TRANSACTIONS YIELD x WHERE x = '{marker}'"})
            self.sup.driver.explain_type = "rw"
            self.sup.query({"query": f"MATCH (n) WHERE n.id = '{marker}' RETURN n"})
        self.assertNotIn(marker, out.getvalue())
        self.assertIn("cypher_rejected", out.getvalue())


class AllWalls(unittest.TestCase):
    def setUp(self):
        self.sup = Supervisor(mode_env=ALLWALLS_ENV)
        self.sup.make_ready()

    def tearDown(self):
        self.sup.close()

    def test_ont05_an_approved_all_walls_session(self):
        self.assertEqual(self.sup.query(claims=all_walls()).status_code, 200)

    def test_ont05_without_approval_refused(self):
        now = int(time.time())
        for claims in ({}, all_walls(all_walls_exp=now - 1), all_walls(approval_id=None),
                       dict(all_walls(), aud=["steward-query", "neo4j-steward"])):
            with self.subTest(str(claims)[:80]):
                answer = self.sup.query(claims=claims)
                self.assertIn(answer.status_code, (401, 403))
                self.assertIn(answer.json()["error"]["code"],
                              ("all_walls_not_approved", "session_wrong_audience", "session_invalid"))
        self.assertEqual(self.sup.driver.texts(), [])

    def test_the_compliance_role_basis(self):
        claims = all_walls(all_walls_basis="compliance_role", approval_id=None)
        claims["flags"]["oversight"] = True
        self.assertEqual(self.sup.query(claims=claims).status_code, 200)


class Status(unittest.TestCase):
    def test_status_route(self):
        with Supervisor() as sup:
            sup.make_ready()
            answer = sup.status()
            self.assertEqual(answer.status_code, 200)
            body = answer.json()
            self.assertEqual(set(body), {"mode", "state", "load_step", "reason", "generation", "build_id", "projection",
                                         "wall_scope", "region", "since", "last_check_at", "load_stamp"})
            self.assertEqual((body["mode"], body["state"], body["generation"], body["build_id"]),
                             ("steward", "ready", None, None))
            self.assertEqual(body["load_stamp"]["role"], "steward_ro")
            self.assertEqual(sup.status("query-api").status_code, 403)

    def test_readyz(self):
        with Supervisor() as sup:
            self.assertEqual(sup.client.get("/readyz").status_code, 200, "idle is a healthy state")
            with sup.instance._lock:
                sup.instance.state, sup.instance.reason = "failed", "load_failed"
            self.assertEqual(sup.client.get("/readyz").status_code, 503)

    def test_unknown_paths(self):
        with Supervisor() as sup:
            sup.make_ready()
            for path in ("/v1/sparql", "/v1/run", "/db/neo4j/tx", "/browser/"):
                self.assertEqual(sup.client.post(path, content=b"{}").status_code, 404, path)


class Values(unittest.TestCase):
    def test_graph_values_are_typed_as_the_contract_says(self):
        from neo4j._codec.hydration.v1.hydration_handler import _GraphHydrator  # type: ignore
        from neo4j.graph import Path

        from steward.queries import to_json

        hydrator = _GraphHydrator()
        a = hydrator.hydrate_node(1, {"Issuer"}, {"id": "ISS-1", "name": "Acme"}, "4:x:1")
        b = hydrator.hydrate_node(2, {"Issuer"}, {"id": "ISS-2"}, "4:x:2")
        r = hydrator.hydrate_relationship(9, 1, 2, "SUPPLIES_TO", {"_start": "ISS-1", "_end": "ISS-2", "w": 1},
                                          "5:x:9", "4:x:1", "4:x:2")
        self.assertEqual(to_json(a), {"id": "ISS-1", "labels": ["Issuer"], "properties": {"name": "Acme"}})
        self.assertEqual(to_json(r), {"type": "SUPPLIES_TO", "start": "ISS-1", "end": "ISS-2", "properties": {"w": 1}})
        self.assertEqual(to_json(Path(a, r)), {"nodes": ["ISS-1", "ISS-2"], "relationships": ["SUPPLIES_TO"]})
        self.assertEqual(to_json([float("nan"), b"\x01", {"k": 1}]), ["nan", "AQ==", {"k": 1}])
        self.assertEqual(json.loads(json.dumps(to_json(b))), {"id": "ISS-2", "labels": ["Issuer"], "properties": {}})


if __name__ == "__main__":
    unittest.main()
