"""L1 tests of POST /v1/plan, the query plans of branch 56b (docs/test-plans/neo4j-supervisor.md,
ONT-90 to ONT-94; docs/contracts/query-plans.md; api/neo4j-supervisor.md 6.4).

ONT-90 a plan of the session's contract is checked, compiled here and run as a graph template:
       the text that ran is the library's compiled text, the platform values and $deny are bound
       by the supervisor, the answer is the run form plus the plan's hashes and text.
ONT-91 a body with Cypher text, an unknown field, a wrong build or no deny is refused before any
       compilation, as /v1/run refuses it.
ONT-92 a plan the checks refuse is 422 plan_invalid with the reason only; nothing runs.
ONT-93 a compiled text that EXPLAIN does not report read-only is 422 plan_not_compiled; nothing runs.
ONT-94 a contract without a vocabulary is 404 not_found; a build-test or steward session is refused;
       a vocabulary file that names another contract is left out at start.
"""

from __future__ import annotations

import json
import sys
import unittest

from tests.support import BUILD_A, BUILD_B, Supervisor, assignment_doc

sys.path.insert(0, "/opt/ifp")


def code(response) -> str:
    return response.json()["error"]["code"]


class PlanCase(unittest.TestCase):
    def setUp(self):
        self.sup = Supervisor({})
        self.addCleanup(self.sup.close)
        self.sup.assign(assignment_doc(1))
        self.assertEqual(self.sup.manager.state, "ready", self.sup.manager.snapshot())

    def plan_runs(self) -> list[dict]:
        return [r for r in self.sup.server.runs if "MATCH (n0:" in r["text"]]


class Plans(PlanCase):
    def test_ont90_a_plan_runs_as_the_compiled_text_with_bound_values(self):
        from ifp_common import query_plan

        plan = {"start": {"class": "Fund", "where": [{"property": "name", "op": "contains", "value": "Atlas"}]},
                "follow": [{"relation": "holds", "class": "Holding",
                            "where": [{"property": "weight", "op": "gte", "value": "0.05"}]}],
                "properties": ["weight"], "limit": 10}
        response = self.sup.plan({"plan": plan, "build_id": BUILD_A, "deny": ["ENT-1"]})
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        vocab = self.sup.release.vocabularies["risk"]
        compiled, bound = query_plan.compile_plan(query_plan.check(plan, vocab), vocab)
        runs = self.plan_runs()
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["text"], compiled["cypher"])
        self.assertEqual({k: runs[0]["parameters"][k] for k in ("_build_id", "_projection", "_wall_scope", "_region")},
                         {"_build_id": BUILD_A, "_projection": "risk", "_wall_scope": "eu-m001", "_region": "EU"})
        self.assertEqual(runs[0]["parameters"]["deny"], ["ENT-1"])
        self.assertEqual((runs[0]["parameters"]["p1"], runs[0]["parameters"]["p2"]), ("Atlas", 500))  # scale 4
        self.assertEqual(body["plan"], {"sha256": compiled["plan_sha256"], "cypher_sha256": compiled["cypher_sha256"],
                                        "cypher": compiled["cypher"]})
        self.assertTrue(body["ended_confirmed"])
        self.assertEqual(response.headers["x-ifp-slot-generation"], "1")
        self.assertEqual(int(response.headers["content-length"]), len(response.content))   # the whole body
        self.assertIn(("explain", compiled["cypher"]), self.sup.server.events)

    def test_ont91_bodies_refused_before_compilation(self):
        plan = {"start": {"class": "Fund"}}
        cases = [
            ({"plan": plan, "build_id": BUILD_A, "deny": [], "cypher": "MATCH (n) DETACH DELETE n"}, 422,
             "cypher_not_accepted"),
            ({"plan": plan, "build_id": BUILD_A, "deny": [], "query": "x"}, 422, "cypher_not_accepted"),
            ({"plan": plan, "build_id": BUILD_A, "deny": [], "template_id": "risk/fund_holdings"}, 422,
             "validation_failed"),
            ({"plan": plan, "build_id": BUILD_A}, 422, "validation_failed"),
            ({"plan": plan, "build_id": BUILD_A, "deny": "ENT-1"}, 422, "validation_failed"),
            ({"plan": plan, "build_id": BUILD_A, "deny": [], "timeout_seconds": 999}, 422, "validation_failed"),
            ({"plan": plan, "build_id": BUILD_B, "deny": []}, 409, "build_identity_mismatch"),
            ({"plan": plan, "build_id": "b_1", "deny": []}, 422, "validation_failed"),
        ]
        for body, status, expected in cases:
            response = self.sup.plan(body)
            self.assertEqual((response.status_code, code(response)), (status, expected), body)
        self.assertEqual(self.sup.plan(raw=b"not json").status_code, 422)
        self.assertEqual(self.plan_runs(), [])

    def test_ont92_a_refused_plan_gives_the_reason_only(self):
        for plan, reason in [({"start": {"class": "Issuer"}}, "unknown_class"),
                             ({"start": {"class": "Fund"}, "properties": ["password"]}, "unknown_property"),
                             ({"start": {"class": "Fund", "where": [{"property": "name", "op": "contains",
                                                                     "value": "x') DETACH DELETE (n"}]},
                               "limit": 5000}, "limit")]:
            response = self.sup.plan({"plan": plan, "build_id": BUILD_A, "deny": []})
            self.assertEqual(response.status_code, 422, response.text)
            error = response.json()["error"]
            self.assertEqual((error["code"], error["detail"]), ("plan_invalid", {"reason": reason}))
            self.assertNotIn("DELETE", response.text)
        self.assertEqual(self.plan_runs(), [])

    def test_ont93_a_text_explain_does_not_call_read_only_is_not_run(self):
        self.sup.server.explain_type = "rw"
        response = self.sup.plan()
        self.assertEqual((response.status_code, code(response)), (422, "plan_not_compiled"))
        self.assertEqual(self.plan_runs(), [])

    def test_ont94_who_may_send_a_plan(self):
        response = self.sup.plan(token=self.sup.keys.session(contract="ops"))
        self.assertEqual((response.status_code, code(response)), (404, "not_found"))
        self.assertNotIn("ops", self.sup.release.vocabularies)      # its file names another contract
        response = self.sup.plan(token=self.sup.keys.session(kind="build_test"), caller="projection-builder")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.plan_runs(), [])


if __name__ == "__main__":
    unittest.main()
