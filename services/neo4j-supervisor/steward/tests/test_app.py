"""The HTTP side of steward mode: admission S1 to S6 and guards 2 to 4 (NSS-10 to NSS-24 in
docs/test-plans/neo4j-supervisor-steward.md). Neo4j is a fake driver that records every text it is
given: a refusal is proven to happen before any text reaches Neo4j.
"""

from __future__ import annotations

import json
import time
import unittest

from support import (ALLWALLS_ENV, FakeDriver, Neo4jError, Supervisor, all_walls, captured_stdout)


class Admission(unittest.TestCase):
    def setUp(self):
        self.sup = Supervisor()
        self.sup.make_ready()

    def tearDown(self):
        self.sup.close()

    def test_a_steward_query_is_answered_with_the_load_stamp(self):  # NSS-10
        self.sup.driver.columns, self.sup.driver.rows = ("id",), (("ISS-1",), ("ISS-2",))
        answer = self.sup.query({"query": "MATCH (n:Issuer) RETURN n.id AS id"})
        self.assertEqual(answer.status_code, 200, answer.text)
        body = answer.json()
        self.assertEqual(body["columns"], ["id"])
        self.assertEqual(body["rows"], [["ISS-1"], ["ISS-2"]])
        self.assertEqual(body["load"]["role"], "steward_ro")
        self.assertEqual(body["load"]["loaded_at"], "2026-12-25T12:00:00Z")
        self.assertEqual((body["instance"], body["query_type"], body["truncated"]), ("a", "r", False))

    def test_guard3_a_read_transaction_on_the_database_neo4j(self):  # NSS-11
        self.sup.query()
        session = self.sup.driver.sessions[-1]
        self.assertEqual(session["database"], "neo4j")
        self.assertEqual(session["default_access_mode"], "READ")
        self.assertIn(("begin", 20), self.sup.driver.calls)            # guard 4: the timeout
        self.assertEqual(self.sup.driver.texts(), ["EXPLAIN MATCH (n:Issuer) RETURN n.id", "MATCH (n:Issuer) RETURN n.id"])

    def test_s1_only_steward_query_may_call(self):  # NSS-12
        for caller in ("query-api", "oversight-service", "agent-risk-m001"):
            with self.subTest(caller):
                answer = self.sup.query(caller=caller)
                self.assertEqual(answer.status_code, 403)
                self.assertEqual(answer.json()["error"]["code"], "caller_not_allowed")
        self.assertEqual(self.sup.query(assertion="").status_code, 401)
        self.assertEqual(self.sup.driver.texts(), [])

    def test_s2_the_session_audience(self):  # NSS-13
        self.assertEqual(self.sup.query(claims={"aud": ["steward-query", "ontop-steward"]}).status_code, 200,
                         "the Ontop audience is accepted until branch 54")
        answer = self.sup.query(claims={"aud": ["steward-query", "query-api"]})
        self.assertEqual((answer.status_code, answer.json()["error"]["code"]), (403, "session_wrong_audience"))
        answer = self.sup.query(token="not-a-token")
        self.assertEqual(answer.status_code, 401)

    def test_s3_a_steward_session(self):  # NSS-14
        for claims in ({"kind": "agent", "agent": "risk", "projection": "risk", "contract": "risk", "holder": "agent-risk-m001",
                        "wall_scope": "eu-m001", "walls": ["M-EU-001"], "flags": {"steward": False}},
                       {"flags": {"steward": False}}):
            with self.subTest(claims):
                answer = self.sup.query(claims=claims)
                # refused by the token check itself (401) or by S3 (403): never by Neo4j
                self.assertIn((answer.status_code, answer.json()["error"]["code"]),
                              ((403, "steward_session_required"), (401, "session_invalid")))
        self.assertEqual(self.sup.driver.texts(), [])

    def test_s5_not_ready(self):  # NSS-15
        with self.sup.instance._lock:
            self.sup.instance.state = "loading"
        answer = self.sup.query()
        self.assertEqual((answer.status_code, answer.json()["error"]["code"]), (503, "steward_not_ready"))
        with self.sup.instance._lock:
            self.sup.instance.state, self.sup.instance.accepting = "ready", False   # draining
        self.assertEqual(self.sup.query().status_code, 503)
        self.assertEqual(self.sup.driver.texts(), [])

    def test_s6_the_body(self):  # NSS-16
        for body in ({}, {"query": ""}, {"query": 5}, {"query": "MATCH (n) RETURN n", "params": {}},
                     {"query": "MATCH (n) RETURN n", "timeout_seconds": 0},
                     {"query": "MATCH (n) RETURN n", "timeout_seconds": 21},
                     {"query": "MATCH (n) RETURN n", "row_cap": 1001},
                     {"query": "MATCH (n) RETURN n", "row_cap": True},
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

    def test_guard1_hostile_commands_never_reach_neo4j(self):  # NSS-17
        for text in ("SHOW TRANSACTIONS", "TERMINATE TRANSACTIONS 'neo4j-transaction-1'", "SHOW SETTINGS",
                     "CALL dbms.listConfig()", "CALL dbms.killConnections([])", "CREATE USER m SET PASSWORD 'x'",
                     "USE system SHOW USERS", "EXPLAIN MATCH (n) RETURN n", "PROFILE MATCH (n) RETURN n",
                     "CYPHER 5 MATCH (n) RETURN n", "MATCH (n) DETACH DELETE n", "LOAD CSV FROM 'x' AS l RETURN l",
                     "MATCH (n) RETURN n; SHOW TRANSACTIONS"):
            with self.subTest(text):
                answer = self.sup.query({"query": text})
                self.assertEqual((answer.status_code, answer.json()["error"]["code"]), (422, "cypher_rejected"))
        self.assertEqual(self.sup.driver.texts(), [], "nothing reached Neo4j")
        self.assertEqual(self.sup.driver.sessions, [])

    def test_guard2_the_query_type_must_be_r(self):  # NSS-18
        for query_type in ("rw", "w", "s", None):
            with self.subTest(query_type):
                self.sup.driver.calls.clear()
                self.sup.driver.explain_type = query_type
                answer = self.sup.query()
                self.assertEqual((answer.status_code, answer.json()["error"]["code"]), (422, "cypher_rejected"))
                self.assertEqual(self.sup.driver.texts(), ["EXPLAIN MATCH (n:Issuer) RETURN n.id"],
                                 "only the EXPLAIN ran")

    def test_guard2_an_explain_error_refuses(self):  # NSS-19
        self.sup.driver.explain_error = Neo4jError("Neo.ClientError.Statement.SyntaxError")
        answer = self.sup.query()
        self.assertEqual((answer.status_code, answer.json()["error"]["code"]), (422, "cypher_rejected"))
        self.assertNotIn(("begin", 20), self.sup.driver.calls)

    def test_guard4_the_row_cap(self):  # NSS-20
        self.sup.driver.rows = tuple((i,) for i in range(30))
        answer = self.sup.query({"query": "MATCH (n) RETURN n.id", "row_cap": 10})
        body = answer.json()
        self.assertEqual((len(body["rows"]), body["truncated"]), (10, True))
        self.assertIn(("rollback",), self.sup.driver.calls)

    def test_guard4_the_timeout_and_memory(self):  # NSS-21
        for code, status, error in (("Neo.ClientError.Transaction.TransactionTimedOutClientConfiguration", 504, "query_timeout"),
                                    ("Neo.TransientError.General.MemoryPoolOutOfMemoryError", 413, "result_too_large"),
                                    ("Neo.ClientError.Statement.ArithmeticError", 422, "cypher_rejected"),
                                    ("Neo.DatabaseError.General.UnknownError", 502, "neo4j_error")):
            with self.subTest(code):
                self.sup.driver.run_error = Neo4jError(code)
                answer = self.sup.query()
                self.assertEqual((answer.status_code, answer.json()["error"]["code"]), (status, error))

    def test_guard4_the_answer_size(self):  # NSS-22
        sup = Supervisor({"STEWARD_MAX_RESULT_BYTES": "200"})
        try:
            sup.make_ready()
            sup.driver.rows = tuple(("x" * 50,) for _ in range(10))
            answer = sup.query()
            self.assertEqual((answer.status_code, answer.json()["error"]["code"]), (413, "result_too_large"))
        finally:
            sup.close()

    def test_a_reload_during_the_query_refuses_its_answer(self):  # NSS-23
        instance = self.sup.instance
        original = self.sup.driver.session

        def session(**kwargs):
            with instance._lock:
                instance.generation += 1
            return original(**kwargs)

        self.sup.driver.session = session
        answer = self.sup.query()
        self.assertEqual((answer.status_code, answer.json()["error"]["code"]), (503, "steward_not_ready"))

    def test_the_text_is_never_logged(self):  # NSS-24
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

    def test_an_approved_all_walls_session(self):  # NSS-25 (ONT-05)
        self.assertEqual(self.sup.query(claims=all_walls()).status_code, 200)
        self.assertEqual(self.sup.driver.sessions[-1]["database"], "neo4j")

    def test_without_approval_refused(self):  # NSS-25
        now = int(time.time())
        for claims in ({}, all_walls(all_walls_exp=now - 1), all_walls(approval_id=None),
                       all_walls(all_walls_basis="self"), dict(all_walls(), all_walls=False, wall_scope="eu-public")):
            with self.subTest(str(claims)[:80]):
                answer = self.sup.query(claims=claims)
                self.assertIn(answer.status_code, (401, 403))
                self.assertIn(answer.json()["error"]["code"],
                              ("all_walls_not_approved", "session_wrong_audience", "session_invalid", "session_expired"))
        self.assertEqual(self.sup.driver.texts(), [])

    def test_the_compliance_role_basis(self):
        claims = all_walls(all_walls_basis="compliance_role", approval_id=None)
        claims["flags"]["oversight"] = True
        self.assertEqual(self.sup.query(claims=claims).status_code, 200)


class Status(unittest.TestCase):
    def test_status_for_steward_query_only(self):  # NSS-26
        with Supervisor() as sup:
            stamp = sup.make_ready()
            answer = sup.status()
            self.assertEqual(answer.status_code, 200)
            body = answer.json()
            self.assertEqual((body["state"], body["instance"], body["role"]), ("ready", "a", "steward_ro"))
            self.assertEqual(body["load"]["load_id"], stamp["load_id"])
            self.assertEqual(sup.status("query-api").status_code, 403)

    def test_readyz_follows_the_copy(self):
        with Supervisor() as sup:
            self.assertEqual(sup.client.get("/readyz").status_code, 503)
            sup.make_ready()
            self.assertEqual(sup.client.get("/readyz").status_code, 200)

    def test_unknown_paths(self):
        with Supervisor() as sup:
            sup.make_ready()
            for path in ("/v1/sparql", "/v1/run", "/db/neo4j/tx", "/browser/"):
                self.assertEqual(sup.client.post(path, content=b"{}").status_code, 404, path)


class Values(unittest.TestCase):
    def test_graph_values_are_typed(self):  # NSS-27
        from neo4j.graph import Graph

        from steward.queries import to_json

        graph = Graph()
        hydrator = graph.Hydrator(graph) if hasattr(graph, "Hydrator") else None
        if hydrator is None:
            from neo4j._codec.hydration.v1.hydration_handler import _GraphHydrator  # type: ignore
            hydrator = _GraphHydrator()
            graph = hydrator.graph
        a = hydrator.hydrate_node(1, {"Issuer"}, {"id": "ISS-1", "name": "Acme"}, "4:x:1")
        b = hydrator.hydrate_node(2, {"Issuer"}, {"id": "ISS-2"}, "4:x:2")
        r = hydrator.hydrate_relationship(9, 1, 2, "SUPPLIES_TO", {"src": "ISS-1", "dst": "ISS-2"}, "5:x:9", "4:x:1", "4:x:2")
        self.assertEqual(to_json(a), {"$node": {"labels": ["Issuer"], "properties": {"id": "ISS-1", "name": "Acme"}}})
        self.assertEqual(to_json(r), {"$rel": {"type": "SUPPLIES_TO", "properties": {"dst": "ISS-2", "src": "ISS-1"}}})
        from neo4j.graph import Path

        path = to_json(Path(a, r))
        self.assertEqual([n["$node"]["properties"]["id"] for n in path["$path"]["nodes"]], ["ISS-1", "ISS-2"])
        self.assertEqual(to_json([float("nan"), b"\x01", {"k": 1}]), ["nan", {"$bytes": "AQ=="}, {"k": 1}])
        self.assertEqual(json.loads(json.dumps(to_json(b))), {"$node": {"labels": ["Issuer"], "properties": {"id": "ISS-2"}}})


if __name__ == "__main__":
    unittest.main()
