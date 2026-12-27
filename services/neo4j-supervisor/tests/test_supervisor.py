"""L1 tests of the Neo4j supervisor, slot mode (docs/test-plans/neo4j-supervisor.md, the L1 cases
of branch 42: ONT-01 to ONT-04, ONT-06 to ONT-09, ONT-24, ONT-26 to ONT-29, ONT-39, ONT-41,
ONT-42, ONT-45 (the window of the former slot audience), ONT-46, ONT-89 (a restart of the container); and the L1 halves of ONT-32 and ONT-38, whose L2 form needs a test hook).

    python -m unittest discover -s /opt/ifp/tests -t /opt/ifp -v      (run by the test stage)

Neo4j's programs are replaced by fake_neo4j.py and the Bolt client by support.FakeGraph: no Java.
Test names start with the case they prove: ont01_... is ONT-01. Cases of the contract without an
ONT id are named by the contract section (c61_... is api/neo4j-supervisor.md 6.1).
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import unittest
import urllib.request

from tests import support
from tests.support import AS_OF, BUILD_A, BUILD_B, DENY_MARKER, PASSWORD, Supervisor, assignment_doc

sys.path.insert(0, "/opt/ifp")


def code(response) -> str:
    return response.json()["error"]["code"]


class SlotCase(unittest.TestCase):
    env: dict = {}

    def setUp(self):
        self.sup = Supervisor(self.env)
        self.addCleanup(self.sup.close)

    def serve_a(self):
        self.sup.assign(assignment_doc(1))
        self.assertEqual(self.sup.manager.state, "ready", self.sup.manager.snapshot())

    def run_t(self, template, parameters=None, deny=None, **extra):
        body = {"template_id": template, "parameters": parameters if parameters is not None else {}, "build_id": BUILD_A}
        if deny is not None:
            body["deny"] = deny
        body.update(extra)
        return self.sup.query(body)


# ---------------------------------------------------------------- admission: ONT-01 to ONT-04


class Admission(SlotCase):
    def test_ont01_a_matching_call_runs_the_compiled_cypher_and_answers_in_the_run_form(self):
        self.serve_a()
        response = self.sup.query()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["x-ifp-slot-generation"], "1")
        body = response.json()
        self.assertEqual(set(body), {"columns", "rows", "completion", "engine", "generation", "ended_confirmed"})
        self.assertEqual((body["completion"], body["generation"], body["ended_confirmed"]), (None, 1, True))
        self.assertEqual(body["engine"], {"name": "neo4j", "version": "5.26.35", "gds": "2.13.16",
                                          "slot": "neo4j-slot-03", "seed": 42})
        run = self.sup.server.runs[-1]
        self.assertEqual(run["text"], self.sup.release.get("risk/fund_holdings").cypher)
        self.assertEqual({k: run["parameters"][k] for k in ("_build_id", "_projection", "_wall_scope", "_region", "fund")},
                         {"_build_id": BUILD_A, "_projection": "risk", "_wall_scope": "eu-m001", "_region": "EU",
                          "fund": "FND-1"})
        self.assertRegex(run["parameters"]["_graph"], r"^g_[0-9a-f]{32}$")
        self.assertEqual(run["timeout"], 2.0)

    def test_ont01_every_allowed_caller_of_a_slot_is_admitted(self):
        self.serve_a()
        keys = self.sup.keys
        for caller, token, template, params in (
                ("query-api", keys.session(), "risk/fund_holdings", {"fund": "F"}),
                ("xregion-query", keys.session(kind="xregion", holder=None, aud=["xregion-query", "graph-slot", "audit-service"],
                                               flags={"aggregate_only": True}), "risk/fund_holdings", {"fund": "F"}),
                ("projection-builder", keys.session(kind="build_test"), "_platform/publish_counts", {})):
            response = self.sup.query({"template_id": template, "parameters": params, "build_id": BUILD_A},
                                      caller=caller, token=token)
            self.assertEqual(response.status_code, 200, (caller, response.text))
        self.sup.server.identity = [[BUILD_B, "ops", "eu-public", "EU", AS_OF, support.KNOWN_AT]]
        self.sup.assign(assignment_doc(2, BUILD_B, wall_scope="eu-public", projection="ops", contract="ops"))
        self.assertEqual(self.sup.manager.state, "ready", self.sup.manager.snapshot())
        response = self.sup.query({"template_id": "sys-sample-dashboard/funds_by_domicile", "parameters": {},
                                   "build_id": BUILD_B}, caller="systems-query", token=keys.session(kind="system"))
        self.assertEqual(response.status_code, 200, response.text)

    def test_ont02_another_wall_scope_projection_region_are_refused_and_neo4j_not_called(self):
        self.serve_a()
        for reason, token in {"wall_scope": self.sup.keys.session(wall_scope="eu-m002", walls=["M-EU-002"]),
                              "projection": self.sup.keys.session(agent="client", projection="client", contract="client",
                                                                  holder="agent-client-m001")}.items():
            with support.captured_stdout() as log:
                response = self.sup.query(token=token)
            self.assertEqual((response.status_code, code(response)), (403, "slot_assignment_mismatch"), reason)
            self.assertIn('"admission_refused"', log.getvalue())
        response = self.sup.query(token=self.sup.keys.session(region="US"))
        self.assertEqual((response.status_code, code(response)), (401, "session_invalid"))
        self.sup.assign(assignment_doc(2, region="US"))
        self.assertEqual(self.sup.manager.state, "assignment_invalid")
        self.assertEqual(self.sup.server.runs[1:], [])  # only the load step 6 check ever ran

    def test_c61_a_steward_session_on_a_slot_is_refused(self):
        self.serve_a()
        response = self.sup.query(token=self.sup.keys.session(kind="steward", aud=["graph-slot"]))
        self.assertEqual((response.status_code, code(response)), (403, "slot_assignment_mismatch"))

    def test_ont03_assertion_refusals(self):
        self.serve_a()
        keys = self.sup.keys
        now = int(time.time())
        claims = {"iss": "query-api", "aud": support.SLOT, "cell": "eu", "iat": now - 120, "exp": now - 60,
                  "jti": "5f0c2a9e7b1d4c3a8e6f0a1b2c3d4e5f", "mth": "POST", "pth": "/v1/run"}
        replayed = keys.assertion("query-api")
        self.assertEqual(self.sup.query(assertion=replayed).status_code, 200)
        runs = len(self.sup.server.runs)
        cases = [
            ("no assertion", None, 401, "assertion_missing"),
            ("agent-risk-m001", keys.assertion("agent-risk-m001"), 403, "caller_not_allowed"),
            ("ask-service", keys.assertion("ask-service"), 403, "caller_not_allowed"),
            ("steward-query", keys.assertion("steward-query"), 403, "caller_not_allowed"),
            ("tick-ingest", keys.assertion("tick-ingest"), 403, "caller_not_allowed"),
            ("another slot", keys.assertion("neo4j-slot-04"), 403, "caller_not_allowed"),
            ("expired", keys.assertion_claims("query-api", claims), 401, "assertion_expired"),
            ("replayed", replayed, 401, "assertion_replayed"),
            ("audience neo4j-slot-04 sent to slot 03", keys.assertion("query-api", "neo4j-slot-04"), 401, "assertion_wrong_audience"),
            ("other cell", keys.assertion_claims("query-api", dict(claims, iat=now, exp=now + 60, cell="us",
                                                                     jti="6f0c2a9e7b1d4c3a8e6f0a1b2c3d4e5f")), 403, "wrong_cell"),
            ("wrong path", keys.assertion("query-api", path="/v1/query"), 401, "assertion_invalid"),
        ]
        for name, assertion, status, expected in cases:
            if assertion is None:
                response = self.sup.client.post("/v1/run", content=b"{}", headers={"Authorization": "Bearer " + keys.session()})
            else:
                response = self.sup.query(assertion=assertion)
            self.assertEqual((response.status_code, code(response)), (status, expected), name)
        self.assertEqual(len(self.sup.server.runs), runs)

    def test_ont04_session_refusals(self):
        self.serve_a()
        keys = self.sup.keys
        header, payload, signature = keys.session().split(".")
        tampered = ".".join([header, payload, signature[:-4] + ("AAAA" if signature[-4:] != "AAAA" else "BBBB")])
        other_cell = support.Keys(os.path.join(self.sup.tmp, "us-keys"), "us")
        now = int(time.time())
        runs = len(self.sup.server.runs)
        for name, token, status, expected in [
                ("no token", "", 401, "session_missing"),
                ("bad signature", tampered, 401, "session_invalid"),
                ("expired", keys.session(iat=now - 700, nbf=now - 700, exp=now - 100), 401, "session_expired"),
                ("the other cell's key", other_cell.session(), 403, "wrong_cell"),
                ("audience without graph-slot and ontop-slot", keys.session(aud=["query-api"]), 403, "session_wrong_audience"),
                ("a steward instance's audience", keys.session(aud=["query-api", "neo4j-steward"]), 403,
                 "session_wrong_audience")]:
            response = self.sup.query(token=token)
            self.assertEqual((response.status_code, code(response)), (status, expected), name)
        self.assertEqual(len(self.sup.server.runs), runs)

    def test_ont45_the_former_slot_audience_only_within_one_token_lifetime_of_the_start(self):
        # tokens.md 3.2: "graph-slot" always; a token with "ontop-slot" and not "graph-slot" only if
        # its exp is at most 900 s after the supervisor's own start. Every token here is valid
        # otherwise (lifetime 600 s, 900 s for build_test, issued now).
        self.serve_a()
        keys = self.sup.keys
        now = int(time.time())
        old = ["query-api", "llm-gateway", "ontop-slot", "catalog-api", "audit-service"]
        agent_old = keys.session(aud=old, iat=now, nbf=now, exp=now + 600)
        agent_new = keys.session(iat=now, nbf=now, exp=now + 600)
        agent_both = keys.session(aud=old + ["graph-slot"], iat=now, nbf=now, exp=now + 600)
        neither = keys.session(aud=["query-api", "llm-gateway"], iat=now, nbf=now, exp=now + 600)
        bt_old = keys.session(kind="build_test", aud=["ontop-slot"], iat=now, nbf=now, exp=now + 900)
        bt_new = keys.session(kind="build_test", iat=now, nbf=now, exp=now + 900)
        publish = {"template_id": "_platform/publish_counts", "parameters": {}, "build_id": BUILD_A}

        def ask(token, build_test=False):
            runs = len(self.sup.server.runs)
            with support.captured_stdout() as log:
                if build_test:
                    response = self.sup.query(publish, caller="projection-builder", token=token)
                else:
                    response = self.sup.query(token=token)
            return response, len(self.sup.server.runs) - runs, log.getvalue()

        cases = [
            # (start, token, build test?, status): start relative to now
            ("a 600 s ontop-slot token, supervisor just started", now, agent_old, False, 200),
            ("a 600 s ontop-slot token, started 300 s ago: exp = start + 900", now - 300, agent_old, False, 200),
            ("a 600 s ontop-slot token, started 301 s ago: exp = start + 901", now - 301, agent_old, False, 403),
            ("a 900 s build_test ontop-slot token, exp = start + 900", now, bt_old, True, 200),
            ("a 900 s build_test ontop-slot token, exp = start + 901", now - 1, bt_old, True, 403),
            ("ontop-slot after the window (started 1000 s ago)", now - 1000, agent_old, False, 403),
            ("graph-slot after the window", now - 1000, agent_new, False, 200),
            ("graph-slot build_test after the window", now - 1000, bt_new, True, 200),
            ("both names after the window", now - 1000, agent_both, False, 200),
            ("neither name within the window", now, neither, False, 403),
        ]
        for name, start, token, build_test, status in cases:
            self.sup.restart_http(start)
            response, ran, log = ask(token, build_test)
            self.assertEqual(response.status_code, status, (name, response.text))
            if status == 403:
                self.assertEqual(code(response), "session_wrong_audience", name)
                self.assertEqual(ran, 0, name)                          # Neo4j not called
                # the window: refused by the supervisor; neither name: refused by the verifier
                event = '"session_refused"' if name.startswith("neither") else '"admission_refused"'
                self.assertIn(event, log, name)
                self.assertNotIn(token, log, name)

    def test_ont45_the_window_rule_itself(self):
        from ifp_common.errors import IfpError
        from ifp_common.session import FORMER_SLOT_AUDIENCE_WINDOW_SECONDS, SLOT_SESSION_AUDIENCES, slot_audience_check

        self.assertEqual((FORMER_SLOT_AUDIENCE_WINDOW_SECONDS, SLOT_SESSION_AUDIENCES), (900, ("ontop-slot", "graph-slot")))
        self.assertEqual(self.sup.settings.session_audience, ("ontop-slot", "graph-slot"))
        claims = type("C", (), {"aud": ["query-api", "ontop-slot"], "exp": 10_900})()
        slot_audience_check(claims, 10_000)
        for start in (9_999, 0):
            with self.assertRaises(IfpError) as refused:
                slot_audience_check(claims, start)
            self.assertEqual((refused.exception.status, refused.exception.code), (403, "session_wrong_audience"))
        slot_audience_check(type("C", (), {"aud": ["graph-slot"], "exp": 10**9})(), 0)

    def test_c61_check_4_build_test_only_from_the_builder_and_the_builder_only_with_build_test(self):
        self.serve_a()
        keys = self.sup.keys
        body = {"template_id": "_platform/publish_counts", "parameters": {}, "build_id": BUILD_A}
        build_test = keys.session(kind="build_test")
        self.assertEqual(code(self.sup.query(body, caller="query-api", token=build_test)), "session_kind_not_allowed")
        self.assertEqual(code(self.sup.query(body, caller="projection-builder", token=keys.session())), "session_kind_not_allowed")
        self.assertEqual(self.sup.query(body, caller="projection-builder", token=build_test).status_code, 200)

    def test_c61_check_7_a_body_naming_another_build_is_refused(self):
        self.serve_a()
        runs = len(self.sup.server.runs)
        response = self.sup.query({"template_id": "risk/fund_holdings", "parameters": {"fund": "F"}, "build_id": BUILD_B})
        self.assertEqual((response.status_code, code(response)), (409, "build_identity_mismatch"))
        self.assertEqual(len(self.sup.server.runs), runs)


# ---------------------------------------------------------------- checks 8 to 10: ONT-26 to ONT-28, ONT-25 (L1 half)


class Templates(SlotCase):
    def setUp(self):
        super().setUp()
        self.serve_a()
        self.runs = len(self.sup.server.runs)

    def no_run(self):
        self.assertEqual(len(self.sup.server.runs), self.runs)

    def test_ont26_a_template_id_not_in_the_release_or_without_neo4j_is_404(self):
        for template in ("risk/no_such", "risk/no_neo4j_form", "../etc/passwd", "risk", "risk/fund_holdings/x"):
            response = self.run_t(template)
            self.assertEqual((response.status_code, code(response)), (404, "template_not_found"), template)
        self.no_run()

    def test_ont86_a_null_projection_is_accepted_only_for_a_stream_only_similarity(self):
        import tempfile

        from supervisor.release import load_template

        algo = lambda **over: dict(support.TEMPLATES["risk/communities"], algorithm=dict(support.ALGO, **over))
        sim = lambda **over: dict(support.TEMPLATES["risk/similar_neighbours"],
                                  algorithm=dict(support.SIMILAR, **over))
        cases = {
            "wcc with a null projection": (algo(project=None, estimate=None), False),
            "louvain with a null projection": (algo(name="louvain", project=None, estimate=None), False),
            "wcc with an empty projection": (algo(project=""), False),
            "jaccard with an estimate and no projection": (sim(estimate="CALL x"), False),
            "jaccard whose stream names $_graph": (sim(stream=support.B + "CALL gds.x($_graph) // STREAM"), False),
            "jaccard whose count names $_graph": (sim(count=support.B + "RETURN $_graph // COUNT"), False),
            "jaccard without a count": (sim(count=None), False),
            "cosine without a stream": (sim(name="cosine", stream=None), False),
            "jaccard, the stream-only form": (sim(), True),
            "cosine, the stream-only form": (sim(name="cosine"), True),
            "wcc, the projected form": (algo(), True),
        }
        with tempfile.TemporaryDirectory() as tmp:
            for name, (document, accepted) in cases.items():
                path = os.path.join(tmp, "t.json")
                with open(path, "w", encoding="utf-8") as handle:
                    json.dump(document, handle)
                with support.captured_stdout() as log:
                    template = load_template(path, "risk", "t")
                self.assertEqual(template is not None, accepted, name)
                if not accepted:
                    self.assertIn('"template_malformed"', log.getvalue(), name)
                else:
                    self.assertEqual(template.projects, document["algorithm"]["project"] is not None, name)

    def test_ont27_a_body_with_query_text_is_refused(self):
        for field in ("query", "cypher", "statement"):
            response = self.run_t("risk/fund_holdings", {"fund": "F"}, **{field: "MATCH (n) DETACH DELETE n"})
            self.assertEqual((response.status_code, code(response)), (422, "cypher_not_accepted"), field)
        self.no_run()

    def test_ont28_parameters_and_deny_must_fit_the_template(self):
        cases = [
            ("risk/fund_holdings", {"fund": "F"}, [], "deny with a look-up"),
            ("risk/reach", {"issuer": "I"}, None, "a traversal without deny"),
            ("risk/communities", {}, None, "an algorithm without deny"),
            ("risk/fund_holdings", {"fund": "F", "_build_id": BUILD_B}, None, "a parameter named _build_id"),
            ("risk/fund_holdings", {"fund": "F", "other": 1}, None, "an unknown parameter"),
            ("risk/fund_holdings", {}, None, "a missing parameter"),
            ("risk/fund_holdings", {"fund": {"nested": 1}}, None, "a map value"),
            ("risk/counts", {"n": "1", "flag": True, "ratio": 450}, None, "a string for an integer"),
            ("risk/counts", {"n": 1, "flag": 1, "ratio": 450}, None, "an integer for a boolean"),
            ("risk/counts", {"n": True, "flag": True, "ratio": 450}, None, "a boolean for an integer"),
            ("risk/counts", {"n": 1, "flag": True, "ratio": 4.5}, None, "a float for a scaled decimal"),
            ("risk/reach", {"issuer": "I"}, "ENT-1", "deny not a list"),
            ("risk/reach", {"issuer": "I"}, [1, 2], "deny not strings"),
        ]
        for template, parameters, deny, name in cases:
            response = self.run_t(template, parameters, deny)
            self.assertEqual((response.status_code, code(response)), (422, "validation_failed"), name)
        self.no_run()
        self.assertEqual(self.run_t("risk/counts", {"n": 1, "flag": True, "ratio": 450}).status_code, 200)

    def test_c61_check_8_and_10_body_shape_and_size(self):
        for body in ({"template_id": "risk/fund_holdings", "parameters": {"fund": "F"}},
                     {"template_id": "risk/fund_holdings", "parameters": {"fund": "F"}, "build_id": "b_XYZ"},
                     {"template_id": "risk/fund_holdings", "build_id": BUILD_A},
                     {"template_id": "risk/fund_holdings", "parameters": {"fund": "F"}, "build_id": BUILD_A, "other": 1},
                     {"template_id": "risk/fund_holdings", "parameters": {"fund": "F"}, "build_id": BUILD_A, "timeout_seconds": 3},
                     {"template_id": "risk/fund_holdings", "parameters": {"fund": "F"}, "build_id": BUILD_A, "timeout_seconds": 0},
                     {"template_id": 7, "parameters": {}, "build_id": BUILD_A}):
            response = self.sup.query(body)
            self.assertEqual((response.status_code, code(response)), (422, "validation_failed"), body)
        for raw in (b"not json", b"[1, 2]", b"{" + b" " * 1_100_000 + b"}"):
            self.assertEqual(code(self.sup.query(raw=raw)), "validation_failed")
        self.no_run()

    def test_c61_check_9_platform_templates_need_a_build_test_session_but_build_node(self):
        for template in ("_platform/publish_counts", "_platform/write_probe"):
            response = self.run_t(template)
            self.assertEqual((response.status_code, code(response)), (403, "caller_not_allowed"), template)
        self.no_run()
        self.assertEqual(self.run_t("_platform/build_node").status_code, 200)

    def test_ont25_l1_a_value_with_quotes_braces_dollar_and_comments_stays_a_parameter(self):
        hostile = "F' }) MATCH (n) DETACH DELETE n // \" {x: $fund} `\nRETURN 1"
        response = self.run_t("risk/fund_holdings", {"fund": hostile})
        self.assertEqual(response.status_code, 200, response.text)
        run = self.sup.server.runs[-1]
        self.assertEqual(run["parameters"]["fund"], hostile)
        self.assertEqual(run["text"], self.sup.release.get("risk/fund_holdings").cypher)

    def test_c61_deny_lives_only_inside_the_call(self):
        with support.captured_stdout() as log:
            response = self.run_t("risk/reach", {"issuer": "ISS-1"}, [DENY_MARKER])
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(self.sup.server.runs[-1]["parameters"]["deny"], [DENY_MARKER])
            refused = self.run_t("risk/reach", {"issuer": "ISS-1"}, [DENY_MARKER, 7])
            status = self.sup.status()
        self.assertEqual(refused.status_code, 422)
        for text in (log.getvalue(), status.text, refused.text, json.dumps(self.sup.manager.snapshot())):
            self.assertNotIn(DENY_MARKER, text)

    def test_c61_engine_errors_are_not_passed_on(self):
        for template, status, expected in (("risk/broken", 502, "neo4j_error"), ("risk/node", 502, "neo4j_error"),
                                           ("risk/write", 502, "neo4j_error"), ("risk/big", 413, "result_too_large")):
            response = self.run_t(template)
            self.assertEqual((response.status_code, code(response)), (status, expected), template)
            self.assertNotIn("Neo.", response.text)


# ---------------------------------------------------------------- kinds, the budget, the end: ONT-34..39 (L1 halves)


class Kinds(SlotCase):
    def setUp(self):
        super().setUp()
        self.serve_a()

    def test_c61_a_stepwise_traversal_completes_level_by_level_with_frontier_and_visited(self):
        response = self.run_t("risk/reach", {"issuer": "ISS-1"}, [])
        body = response.json()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(body["rows"], [["ISS-2"], ["ISS-3"], ["ISS-4"], ["ISS-5"]])
        self.assertEqual(body["completion"], {"state": "complete", "reason": None, "steps_reached": 3})
        steps = [r for r in self.sup.server.runs if "STEP" in r["text"]]
        self.assertEqual(steps[0]["parameters"]["_frontier"], ["ISS-1"])
        self.assertEqual(steps[1]["parameters"]["_visited"], ["ISS-1", "ISS-2"])
        # a denied node and what is only reachable through it are absent
        body = self.run_t("risk/reach", {"issuer": "ISS-1"}, ["ISS-3"]).json()
        self.assertEqual(body["rows"], [["ISS-2"], ["ISS-4"]])

    def test_c61_a_stepwise_traversal_stops_at_the_node_cap_and_at_the_budget(self):
        body = self.run_t("risk/reach_capped", {"issuer": "ISS-1"}, []).json()
        self.assertEqual(body["completion"], {"state": "stopped", "reason": "node_cap", "steps_reached": 1})
        self.assertEqual(len(body["rows"]), 2)
        response = self.run_t("risk/reach_slow", {"issuer": "ISS-1"}, [], timeout_seconds=2)
        body = response.json()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual((body["completion"]["state"], body["completion"]["reason"]), ("stopped", "budget"))
        self.assertGreaterEqual(body["completion"]["steps_reached"], 1)
        self.assertEqual(len(body["rows"]), body["completion"]["steps_reached"])

    def test_c61_a_bounded_traversal_past_the_budget_is_operation_budget_spent(self):
        response = self.run_t("risk/bounded_slow", {"issuer": "ISS-1"}, [], timeout_seconds=1)
        self.assertEqual((response.status_code, code(response)), (409, "operation_budget_spent"))

    def test_c61_an_algorithm_runs_count_project_estimate_stream_and_drops_its_projection(self):
        response = self.run_t("risk/communities", {}, [DENY_MARKER])
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["rows"], [["n1", 1]])
        texts = [r["text"].split("// ")[-1] for r in self.sup.server.runs[-4:]]
        self.assertEqual(texts, ["COUNT", "PROJECT", "ESTIMATE", "STREAM"])
        name = self.sup.server.runs[-1]["parameters"]["_graph"]
        self.assertEqual(self.sup.server.dropped, [name])
        self.assertEqual(self.sup.status().json()["open_projections"], 0)

    def test_ont35_l1_the_size_rule_refuses_before_anything_is_projected(self):
        response = self.run_t("risk/communities_small_rule", {}, [])
        self.assertEqual((response.status_code, code(response)), (413, "algorithm_too_large"))
        self.assertNotIn("PROJECT", self.sup.server.runs[-1]["text"])
        self.assertEqual(self.sup.server.catalog, set())

    def test_ont36_l1_the_memory_guard_refusal_is_algorithm_too_large_and_the_projection_dropped(self):
        response = self.run_t("risk/communities_oom", {}, [])
        self.assertEqual((response.status_code, code(response)), (413, "algorithm_too_large"))
        self.assertEqual(self.sup.server.catalog, set())

    def test_ont37_l1_an_algorithm_past_the_budget_answers_after_the_end_no_rows_projection_gone(self):
        response = self.run_t("risk/communities_slow", {}, [], timeout_seconds=1)
        self.assertEqual((response.status_code, code(response)), (409, "operation_budget_spent"))
        self.assertIn(self.sup.server.runs[-1]["run_id"], self.sup.server.terminated)
        self.assertEqual(self.sup.server.catalog, set())
        self.assertEqual(self.sup.manager.state, "ready")

    def test_ont84_ont85_a_similarity_runs_its_count_then_its_stream_alone(self):
        for template in ("risk/similar_neighbours", "risk/similar_embedding"):
            before = len(self.sup.server.runs)
            response = self.run_t(template, {"node": "ISS-1"}, [DENY_MARKER])
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["rows"], [["n1", 1]], template)
            runs = self.sup.server.runs[before:]
            self.assertEqual([r["text"].split("// ")[-1] for r in runs], ["COUNT", "STREAM"], template)
            for run in runs:
                self.assertNotIn("_graph", run["parameters"], template)          # nothing projected
                self.assertEqual(run["parameters"]["deny"], [DENY_MARKER], template)
            self.assertEqual(response.json()["engine"]["seed"], 42)
        self.assertEqual((self.sup.server.dropped, self.sup.server.catalog), ([], set()))
        self.assertEqual(self.sup.status().json()["open_projections"], 0)

    def test_ont84_a_similarity_above_its_size_rule_or_its_node_cap_is_refused_by_the_count(self):
        # The count refuses above node_cap, so the stream's LIMIT node_cap never truncates.
        for template in ("risk/similar_small_rule", "risk/similar_over_cap"):
            before = len(self.sup.server.runs)
            response = self.run_t(template, {"node": "ISS-1"}, [])
            self.assertEqual((response.status_code, code(response)), (413, "algorithm_too_large"), template)
            self.assertEqual([r["text"].split("// ")[-1] for r in self.sup.server.runs[before:]], ["COUNT"], template)

    def test_ont84_a_similarity_past_the_budget_is_operation_budget_spent_with_nothing_to_drop(self):
        response = self.run_t("risk/similar_slow", {"node": "ISS-1"}, [], timeout_seconds=1)
        self.assertEqual((response.status_code, code(response)), (409, "operation_budget_spent"))
        self.assertIn(self.sup.server.runs[-1]["run_id"], self.sup.server.terminated)
        self.assertEqual((self.sup.server.dropped, self.sup.status().json()["open_projections"]), ([], 0))

    def test_c61_a_look_up_past_its_timeout_is_query_timeout(self):
        self.assertEqual(code(self.run_t("risk/slow", timeout_seconds=1)), "query_timeout")
        self.assertEqual(code(self.run_t("risk/hang", timeout_seconds=1)), "query_timeout")
        self.assertIn(self.sup.server.runs[-1]["run_id"], self.sup.server.terminated)

    def test_ont38_l1_the_sweeper_drops_a_projection_older_than_the_budget(self):
        self.sup.manager.track("g_" + "a" * 32)
        self.sup.server.catalog.add("g_" + "a" * 32)
        self.assertEqual(self.sup.manager.sweep(), 0)
        self.sup.manager.projections["g_" + "a" * 32] -= 3600
        self.assertEqual(self.sup.manager.sweep(), 1)
        self.assertEqual(self.sup.server.dropped, ["g_" + "a" * 32])
        self.assertEqual(self.sup.status().json()["open_projections"], 0)

    def test_ont39_a_call_neo4j_does_not_end_gives_run_unconfirmed_then_a_restart_from_the_data_volume(self):
        pid = self.sup.process.process.pid
        imports = self.sup.process.imports
        response = self.run_t("risk/neverends", timeout_seconds=1)
        self.assertEqual((response.status_code, code(response)), (503, "run_unconfirmed"))
        self.assertIn(("killed",), self.sup.server.events)
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)
        snap = self.sup.manager.snapshot()
        self.assertEqual((snap["state"], snap["reason"]), ("failed", "run_unconfirmed"))
        self.sup.manager.step()
        self.assertEqual(self.sup.manager.state, "ready")
        self.assertEqual(self.sup.process.imports, imports)
        self.assertIn("\nserver.databases.read_only=neo4j", self.sup.runs()[-1]["conf"])

    def test_c61_a_call_running_while_the_slot_is_re_pointed_returns_no_rows(self):
        def repoint():
            self.sup.manager.generation += 1
        self.sup.server.repoint_hook = repoint
        response = self.run_t("risk/repoint")
        self.assertEqual((response.status_code, code(response)), (503, "slot_not_ready"))

    def test_c61_write_probe_answers_write_refused(self):
        token = self.sup.keys.session(kind="build_test")
        body = {"template_id": "_platform/write_probe", "parameters": {}, "build_id": BUILD_A}
        response = self.sup.query(body, caller="projection-builder", token=token)
        self.assertEqual((response.status_code, response.json()), (200, {"write_refused": True}))
        self.sup.server.read_only = False
        response = self.sup.query(body, caller="projection-builder", token=token)
        self.assertEqual((response.status_code, code(response)), (500, "internal_error"))
        self.assertEqual(self.sup.manager.state, "failed")

    def test_ont16_l1_parallel_calls_each_answered(self):
        results = []
        threads = [threading.Thread(target=lambda: results.append(self.sup.query().status_code)) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        self.assertEqual(results, [200] * 8)
        run_ids = [r["run_id"] for r in self.sup.server.runs if "fund" in r["parameters"]]
        self.assertEqual(len(set(run_ids)), 8)


# ---------------------------------------------------------------- the load sequence: ONT-29 and the order of steps


class LoadSequence(SlotCase):
    def test_c5_the_load_runs_the_seven_steps_in_order(self):
        with support.captured_stdout() as log:
            self.serve_a()
        steps = [json.loads(line)["detail"]["step"] for line in log.getvalue().splitlines() if '"load_step"' in line]
        self.assertEqual(steps, [1, 2, 3, 4, 5, 6, 7])
        events = [e[0] for e in self.sup.server.events]
        self.assertEqual(events, ["connect", "constraints", "fastrp", "close", "connect", "check", "write_probe"])
        self.assertEqual(self.sup.server.events[1], ("constraints", (("Fund", "id"), ("Holding", "id"))))
        self.assertEqual(self.sup.server.events[2], ("fastrp", ("Fund", "Holding"), "_fastrp", 42))
        programs = [(r["program"], r["argv"][:2]) for r in self.sup.runs()]
        self.assertEqual(programs, [("neo4j-admin", ["database", "import"]), ("neo4j-admin", ["dbms", "set-initial-password"]),
                                    ("neo4j", ["console"]), ("neo4j", ["console"])])
        snap = self.sup.manager.snapshot()
        self.assertEqual((snap["state"], snap["load_step"], snap["generation"], snap["build_id"]), ("ready", 7, 1, BUILD_A))
        # the :Build check ran with the release's _platform/build_node
        self.assertIn("BUILDNODE", [r for r in self.sup.server.runs][0]["text"])

    def test_c5_the_import_command_and_the_settings_of_both_starts(self):
        self.serve_a()
        argv = self.sup.runs()[0]["argv"]
        self.assertEqual(argv[:6], ["database", "import", "full", "neo4j", "--threads=1", "--overwrite-destination=true"])
        for flag in ("--id-type=string", "--array-delimiter=;", "--ignore-empty-strings=true", "--max-off-heap-memory=256m"):
            self.assertIn(flag, argv)
        folder = os.path.join(self.sup.slot_dir, "export")
        self.assertIn(f"--nodes=Build={folder}/nodes_Build.csv", argv)
        self.assertIn(f"--relationships=HELD_IN={folder}/rels_HELD_IN.csv", argv)
        # ONT-88 (slot half): the password always follows "--", so one that starts with "-" is
        # never read as an option (the steward half: steward/tests/test_instance.py).
        self.assertEqual(self.sup.runs()[1]["argv"], ["dbms", "set-initial-password", "--", PASSWORD])
        self.assertFalse(os.path.exists(os.path.join(self.sup.data_dir, "run", "import.report")))
        first, second = self.sup.runs()[2]["conf"], self.sup.runs()[3]["conf"]
        self.assertNotIn("\nserver.databases.read_only=", first)
        self.assertIn("\nserver.databases.read_only=neo4j", second)
        for conf in (first, second):
            for line in ("server.memory.heap.max_size=768m", "server.memory.heap.initial_size=768m",
                         "server.memory.pagecache.size=64m", "server.default_listen_address=127.0.0.1",
                         "server.bolt.listen_address=127.0.0.1:7687", "server.http.enabled=false",
                         "db.logs.query.enabled=OFF", "db.logs.query.parameter_logging_enabled=false",
                         "db.transaction.timeout=25s", f"server.directories.data={self.sup.data_dir}/data"):
                self.assertIn(line, conf)
        self.assertEqual(os.stat(os.path.join(self.sup.data_dir, "conf", "neo4j.conf")).st_mode & 0o777, 0o600)

    def test_ont29_nothing_is_admitted_before_step_7(self):
        self.sup.server.block["constraints"] = threading.Event()
        sha = support.write_export(self.sup.slot_dir)
        support.write_assignment(self.sup.slot_dir, assignment_doc(1, manifest_sha256=sha))
        runner = threading.Thread(target=self.sup.manager.step)
        runner.start()
        deadline = time.time() + 10
        while self.sup.manager.snapshot()["load_step"] != 3 and time.time() < deadline:
            time.sleep(0.05)
        snap = self.sup.manager.snapshot()
        self.assertEqual((snap["state"], snap["load_step"]), ("loading", 3))
        self.assertEqual((lambda r: (r.status_code, code(r)))(self.sup.query()), (503, "slot_loading"))
        self.assertEqual(self.sup.client.get("/readyz").status_code, 200)   # loading is healthy
        self.sup.server.block["constraints"].set()
        runner.join(20)
        self.assertEqual(self.sup.query().status_code, 200)

    def test_ont29_each_load_step_made_to_fail(self):
        def failing(setup):
            sup = Supervisor()
            self.addCleanup(sup.close)
            setup(sup)
            sup.assign(assignment_doc(1))
            return sup

        cases = [
            (1, lambda s: s.control(import_exit=1)),
            (2, lambda s: setattr(s.server, "up", lambda: False)),
            (3, lambda s: s.server.fail.add("constraints")),
            (4, lambda s: s.server.fail.add("fastrp")),
            (6, lambda s: setattr(s.server, "identity", [[BUILD_A, "risk", "eu-m002", "EU", AS_OF, support.KNOWN_AT]])),
            (6, lambda s: setattr(s.server, "read_only", False)),
            (6, lambda s: setattr(s.server, "identity", [[BUILD_A, "risk", "eu-m001", "EU", "2026-12-17", support.KNOWN_AT]])),
        ]
        for step, setup in cases:
            sup = failing(setup)
            snap = sup.manager.snapshot()
            self.assertEqual((snap["state"], snap["reason"], snap["load_step"]), ("failed", "load_failed", step), step)
            self.assertIsNone(sup.process.process)
            self.assertEqual(os.listdir(sup.data_dir), [], step)
            self.assertEqual(code(sup.query()), "slot_not_ready")
            sup.manager.step()                 # not retried
            self.assertEqual(sup.manager.state, "failed")

    def test_ont29_step_5_a_read_only_start_that_dies_fails_the_load(self):
        sup = Supervisor()
        self.addCleanup(sup.close)
        starts = []
        real = sup.process.start

        def start(*, read_only):
            starts.append(read_only)
            real(read_only=read_only)
            if read_only:
                sup.process.process.kill()
                sup.process.process.wait()
        sup.process.start = start
        sup.assign(assignment_doc(1))
        snap = sup.manager.snapshot()
        self.assertEqual((snap["state"], snap["reason"], snap["load_step"]), ("failed", "load_failed", 5))

    def test_c5_a_newer_assignment_during_the_load_ends_it(self):
        self.sup.server.block["constraints"] = threading.Event()
        sha = support.write_export(self.sup.slot_dir)
        support.write_assignment(self.sup.slot_dir, assignment_doc(1, manifest_sha256=sha))
        runner = threading.Thread(target=self.sup.manager.step)
        runner.start()
        deadline = time.time() + 10
        while self.sup.manager.snapshot()["load_step"] != 3 and time.time() < deadline:
            time.sleep(0.05)
        sha = support.write_export(self.sup.slot_dir, BUILD_B)
        support.write_assignment(self.sup.slot_dir, assignment_doc(2, BUILD_B, manifest_sha256=sha))
        self.sup.server.block["constraints"].set()
        runner.join(20)
        self.sup.server.identity = [[BUILD_B, "risk", "eu-m001", "EU", AS_OF, support.KNOWN_AT]]
        self.sup.manager.step()
        snap = self.sup.manager.snapshot()
        self.assertEqual((snap["state"], snap["generation"], snap["build_id"]), ("ready", 2, BUILD_B))


# ---------------------------------------------------------------- the assignment and re-pointing: ONT-06, ONT-07, ONT-42


class Repointing(SlotCase):
    def test_ont06_a_renamed_file_stops_neo4j_empties_the_volume_and_loads_the_new_build_once(self):
        self.serve_a()
        first = self.sup.process.process.pid
        old_session = self.sup.keys.session()
        marker = os.path.join(self.sup.data_dir, "data", "marker-of-a")
        with open(marker, "w") as handle:
            handle.write("a")
        self.sup.server.identity = [[BUILD_B, "risk", "eu-m002", "EU", AS_OF, support.KNOWN_AT]]
        self.sup.assign(assignment_doc(2, BUILD_B, wall_scope="eu-m002"))
        with self.assertRaises(ProcessLookupError):
            os.kill(first, 0)
        self.assertFalse(os.path.exists(marker))
        snap = self.sup.manager.snapshot()
        self.assertEqual((snap["state"], snap["generation"], snap["build_id"], snap["wall_scope"]),
                         ("ready", 2, BUILD_B, "eu-m002"))
        self.assertEqual(self.sup.process.imports, 2)
        self.sup.manager.step()
        self.assertEqual(self.sup.process.imports, 2)
        self.assertEqual(code(self.sup.query(token=old_session)), "slot_assignment_mismatch")
        new = self.sup.keys.session(wall_scope="eu-m002", walls=["M-EU-002"])
        response = self.sup.query({"template_id": "risk/fund_holdings", "parameters": {"fund": "F"}, "build_id": BUILD_B},
                                  token=new)
        self.assertEqual(response.json()["rows"][0][0], BUILD_B)

    def test_ont07_only_the_temporary_file_is_ignored(self):
        sha = support.write_export(self.sup.slot_dir)
        temporary = os.path.join(self.sup.slot_dir, "assignment.json.tmp")
        with open(temporary, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(assignment_doc(1, manifest_sha256=sha)))
        self.sup.manager.step()
        self.assertEqual((self.sup.manager.state, self.sup.process.imports), ("idle", 0))
        os.replace(temporary, os.path.join(self.sup.slot_dir, "assignment.json"))
        self.sup.manager.step()
        self.assertEqual((self.sup.manager.state, self.sup.process.imports), ("ready", 1))

    def test_ont42_a_freed_slot_stops_neo4j_and_empties_its_data_volume(self):
        self.serve_a()
        pid = self.sup.process.process.pid
        self.assertTrue(os.path.isdir(os.path.join(self.sup.data_dir, "data", "transactions")))
        self.sup.assign(assignment_doc(2, state="idle"))
        self.assertEqual(self.sup.manager.snapshot()["state"], "idle")
        self.assertIsNone(self.sup.process.process)
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)
        self.assertEqual(os.listdir(self.sup.data_dir), [])
        self.assertEqual(support.java_processes(), [])
        self.assertEqual(code(self.sup.query()), "slot_idle")

    def test_c5_a_removed_file_frees_the_slot(self):
        self.serve_a()
        os.remove(os.path.join(self.sup.slot_dir, "assignment.json"))
        self.sup.manager.step()
        self.assertEqual((self.sup.manager.state, self.sup.process.process), ("idle", None))
        self.assertEqual(os.listdir(self.sup.data_dir), [])

    def test_c5_assignments_that_name_anything_else_are_invalid(self):
        sha = support.write_export(self.sup.slot_dir)
        bad = {
            "a version 1 assignment": dict(assignment_doc(1, manifest_sha256=sha), version=1),
            "another engine": dict(assignment_doc(1, manifest_sha256=sha), engine="other"),
            "another slot number": assignment_doc(1, slot_no=4, manifest_sha256=sha),
            "another region": assignment_doc(1, region="US", manifest_sha256=sha),
            "no password": dict(assignment_doc(1, manifest_sha256=sha), neo4j={}),
            "a password with a quote": assignment_doc(1, password="a" * 30 + "'", manifest_sha256=sha),
            "no time pair": {k: v for k, v in assignment_doc(1, manifest_sha256=sha).items() if k != "time_pair"},
            "a wrong manifest hash": assignment_doc(1, manifest_sha256="1" * 64),
            "a projection with no export plan": assignment_doc(1, projection="client", manifest_sha256=sha),
            "a bad build id": assignment_doc(1, build_id="b_XYZ", manifest_sha256=sha),
            "an unknown state": dict(assignment_doc(1, manifest_sha256=sha), state="busy"),
            "not JSON": "{not json",
            "not an object": "[1, 2]",
        }
        for generation, (name, document) in enumerate(bad.items(), start=1):
            if isinstance(document, dict):
                document = dict(document, generation=generation)
            self.sup.assign(document, export=False)
            self.assertEqual(self.sup.manager.state, "assignment_invalid", name)
            self.assertEqual(self.sup.process.imports, 0, name)
            ready = self.sup.client.get("/readyz")
            self.assertEqual((ready.status_code, ready.json()["checks"]["assignment"]), (503, False), name)
            self.assertEqual(code(self.sup.query()), "slot_not_ready", name)

    def test_c5_an_export_folder_that_is_not_exactly_the_plan_is_invalid(self):
        for generation, kwargs in enumerate(({"extra": "nodes_Extra.csv"}, {"tamper": "nodes_Fund.csv"}), start=1):
            sha = support.write_export(self.sup.slot_dir, **kwargs)
            self.sup.assign(assignment_doc(generation, manifest_sha256=sha), export=False)
            self.assertEqual(self.sup.manager.state, "assignment_invalid", kwargs)
        os.remove(os.path.join(self.sup.slot_dir, "export", "nodes_Fund.csv"))
        self.sup.assign(assignment_doc(3, manifest_sha256=sha), export=False)
        self.assertEqual(self.sup.manager.state, "assignment_invalid")
        self.assertEqual(self.sup.process.imports, 0)

    def test_c5_the_manifest_is_export_manifest_json_with_entries_name_and_sha256(self):
        # The form found at integration of phase H (manifest.json, entries keyed `file`) is refused
        # with check export_manifest, hash right or not; the contract's form is loaded.
        for generation, kwargs in enumerate(({"manifest_name": "manifest.json"}, {"entry_key": "file"}), start=1):
            sha = support.write_export(self.sup.slot_dir, **kwargs)
            with support.captured_stdout() as log:
                self.sup.assign(assignment_doc(generation, manifest_sha256=sha), export=False)
            self.assertEqual(self.sup.manager.state, "assignment_invalid", kwargs)
            self.assertIn('"export_manifest"', log.getvalue(), kwargs)
        self.assertEqual(self.sup.process.imports, 0)
        sha = support.write_export(self.sup.slot_dir)
        self.sup.assign(assignment_doc(3, manifest_sha256=sha), export=False)
        snap = self.sup.manager.snapshot()
        self.assertEqual((snap["state"], snap["generation"], snap["build_id"]), ("ready", 3, BUILD_A), snap)
        self.assertEqual(self.sup.process.imports, 1)

    def test_c5_a_lower_or_equal_generation_is_ignored(self):
        self.serve_a()
        for generation in (1, 0):
            with support.captured_stdout() as log:
                self.sup.assign(assignment_doc(generation, BUILD_B))
            self.assertEqual(self.sup.manager.snapshot()["build_id"], BUILD_A)
            self.assertIn('"assignment_stale"', log.getvalue())
        self.assertEqual(self.sup.process.imports, 1)


# ---------------------------------------------------------------- health: ONT-08, ONT-09, ONT-32 (L1 half), status


class Health(SlotCase):
    def test_ont08_no_assignment_means_idle_and_no_java(self):
        self.sup.manager.step()
        self.assertEqual(self.sup.manager.state, "idle")
        self.assertIsNone(self.sup.process.process)
        self.assertEqual(support.java_processes(), [])
        ready = self.sup.client.get("/readyz")
        self.assertEqual((ready.status_code, ready.json()), (200, {"status": "ready", "checks": {"assignment": True, "endpoint": True}}))
        self.assertEqual(code(self.sup.query()), "slot_idle")
        self.assertEqual(self.sup.client.get("/healthz").json(), {"status": "ok", "service": support.SLOT, "cell": "eu"})

    def test_ont09_neo4j_dies_is_restarted_read_only_from_the_data_volume_without_an_import(self):
        self.serve_a()
        os.killpg(self.sup.process.process.pid, signal.SIGKILL)
        self.sup.process.process.wait()
        self.sup.manager.step()
        snap = self.sup.manager.snapshot()
        self.assertEqual((snap["state"], snap["reason"]), ("failed", "child_exited"))
        self.assertEqual(code(self.sup.query()), "slot_not_ready")
        time.sleep(1.1)
        self.sup.manager.step()
        self.assertEqual(self.sup.manager.state, "ready")
        self.assertEqual((self.sup.process.imports, self.sup.process.starts), (1, 3))
        self.assertIn("\nserver.databases.read_only=neo4j", self.sup.runs()[-1]["conf"])

    def test_ont09_repeated_failure_stays_failed_with_a_reason_and_backs_off(self):
        self.serve_a()
        self.sup.control(die_after=0.2)
        os.killpg(self.sup.process.process.pid, signal.SIGKILL)
        self.sup.process.process.wait()
        self.sup.manager.step()
        time.sleep(1.1)
        self.sup.manager.step()
        time.sleep(0.5)
        self.sup.manager.step()
        snap = self.sup.manager.snapshot()
        self.assertEqual((snap["state"], snap["reason"]), ("failed", "child_exited"))
        starts = self.sup.process.starts
        self.sup.manager.step()
        self.assertEqual(self.sup.process.starts, starts)
        self.assertEqual(self.sup.client.get("/readyz").json()["checks"], {"assignment": True, "endpoint": False})

    def test_ont32_l1_a_changed_build_node_fails_the_slot_at_the_next_check_and_it_stays_failed(self):
        self.sup.close()
        self.sup = Supervisor({"NEO4J_CHECK_SECONDS": "1"})
        self.serve_a()
        first = self.sup.manager.snapshot()["last_check_at"]
        time.sleep(1.1)
        self.sup.manager.step()
        self.assertEqual(self.sup.manager.state, "ready")
        self.assertGreaterEqual(self.sup.manager.snapshot()["last_check_at"], first)
        self.sup.server.identity = [[BUILD_B, "risk", "eu-m001", "EU", AS_OF, support.KNOWN_AT]]
        time.sleep(1.1)
        self.sup.manager.step()
        snap = self.sup.manager.snapshot()
        self.assertEqual((snap["state"], snap["reason"]), ("failed", "build_check_failed"))
        self.assertIsNone(self.sup.process.process)
        self.assertEqual(code(self.sup.query()), "slot_not_ready")
        time.sleep(1.1)
        self.sup.manager.step()                # not started again until a new generation
        self.assertEqual(self.sup.manager.state, "failed")

    def test_ont32_l1_an_error_of_the_check_fails_the_slot_too(self):
        self.sup.close()
        self.sup = Supervisor({"NEO4J_CHECK_SECONDS": "1"})
        self.serve_a()
        self.sup.server.check_error = True
        time.sleep(1.1)
        self.sup.manager.step()
        self.assertEqual(self.sup.manager.snapshot()["reason"], "build_check_failed")

    def test_c63_status_needs_the_assertion_only_and_enforces_the_caller_list(self):
        self.serve_a()
        response = self.sup.status("projection-builder")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual({k: body[k] for k in ("mode", "state", "load_step", "reason", "generation", "build_id", "projection",
                                                "wall_scope", "region", "load_stamp")},
                         {"mode": "slot", "state": "ready", "load_step": 7, "reason": None, "generation": 1,
                          "build_id": BUILD_A, "projection": "risk", "wall_scope": "eu-m001", "region": "EU",
                          "load_stamp": None})
        self.assertIsNotNone(body["last_check_at"])
        self.assertNotIn("password", response.text)
        self.assertEqual(code(self.sup.status("agent-risk-m001")), "caller_not_allowed")
        self.assertEqual(code(self.sup.client.get("/v1/status")), "assertion_missing")

    def test_c6_only_the_supervisor_paths_are_served(self):
        self.serve_a()
        runs = len(self.sup.server.runs)
        for method, path in (("POST", "/v1/query"), ("POST", "/v1/cypher"), ("GET", "/db/neo4j/tx"),
                             ("GET", "/browser/"), ("GET", "/")):
            self.assertIn(self.sup.client.request(method, path).status_code, (404, 405), path)
        self.assertEqual(self.sup.client.get("/v1/run").status_code, 405)
        self.assertEqual(len(self.sup.server.runs), runs)

    def test_ont41_logs_and_status_hold_no_query_text_parameter_deny_id_password_or_token(self):
        token = self.sup.keys.session()
        with support.captured_stdout() as log:
            self.serve_a()
            self.sup.query({"template_id": "risk/fund_holdings", "parameters": {"fund": "SECRET-FUND-VALUE"},
                            "build_id": BUILD_A}, token=token)
            self.sup.query({"template_id": "risk/reach", "parameters": {"issuer": "SECRET-ISSUER"}, "deny": [DENY_MARKER],
                            "build_id": BUILD_A}, token=token)
            self.sup.query({"template_id": "risk/communities_slow", "parameters": {}, "deny": [DENY_MARKER],
                            "build_id": BUILD_A, "timeout_seconds": 1}, token=token)
            self.sup.query({"template_id": "risk/fund_holdings", "parameters": {"fund": "SECRET-FUND-VALUE"},
                            "build_id": BUILD_B}, token=token)
            self.sup.query({"cypher": "MATCH (n) RETURN n SECRETTEXT", "build_id": BUILD_A}, token=token)
            status = self.sup.status()
        text = log.getvalue()
        self.assertIn('"run_served"', text)
        self.assertIn('"admission_refused"', text)
        for secret in ("SECRET-FUND-VALUE", "SECRET-ISSUER", DENY_MARKER, "SECRETTEXT", "MATCH", PASSWORD, token,
                       token.split(".")[2], "a value of a row"):
            self.assertNotIn(secret, text)
            self.assertNotIn(secret, status.text)
        for line in text.splitlines():
            json.loads(line)


# ---------------------------------------------------------------- a restart of the container: ONT-89


class Resume(SlotCase):
    """A restart of the container while a build is ready (CPS-27, found by the branch 54 gate):
    the builder has deleted export/ after step 7; the first generation seen after the start is
    resumed from the data volume when the resume marker names it exactly."""

    def marker(self) -> str:
        return os.path.join(self.sup.data_dir, "resume.json")

    def served_then_restarted(self, *, remove_export: bool = True):
        self.serve_a()
        if remove_export:
            shutil.rmtree(os.path.join(self.sup.slot_dir, "export"))   # the builder's step 9n
        self.sup.restart_container()

    def test_ont89_the_marker_is_written_after_step_7_with_the_six_values_and_no_password(self):
        self.serve_a()
        with open(self.marker(), encoding="utf-8") as handle:
            text = handle.read()
        with open(os.path.join(self.sup.slot_dir, "assignment.json"), encoding="utf-8") as handle:
            sha = json.load(handle)["export"]["manifest_sha256"]
        self.assertEqual(json.loads(text), {"version": 1, "generation": 1, "build_id": BUILD_A, "projection": "risk",
                                            "wall_scope": "eu-m001", "region": "EU", "manifest_sha256": sha})
        self.assertNotIn(PASSWORD, text)
        self.assertEqual(os.stat(self.marker()).st_mode & 0o777, 0o600)
        self.assertFalse(os.path.exists(os.path.join(self.sup.slot_dir, "resume.json")))

    def test_ont89_a_restart_with_the_marker_and_no_export_resumes_without_an_import(self):
        self.served_then_restarted()
        with support.captured_stdout() as log:
            self.sup.manager.step()
        snap = self.sup.manager.snapshot()
        self.assertEqual((snap["state"], snap["load_step"], snap["generation"], snap["build_id"]), ("ready", 7, 1, BUILD_A))
        self.assertEqual((self.sup.process.imports, self.sup.process.starts), (0, 1))
        self.assertIn("\nserver.databases.read_only=neo4j", self.sup.runs()[-1]["conf"])
        self.assertEqual([e[0] for e in self.sup.server.events], ["connect", "check"])   # the :Build check ran
        resumed = [json.loads(line) for line in log.getvalue().splitlines() if '"slot_resumed"' in line]
        self.assertEqual(len(resumed), 1)
        self.assertNotIn(PASSWORD, log.getvalue())
        self.assertNotIn("BUILDNODE", log.getvalue())
        self.assertEqual(self.sup.client.get("/readyz").status_code, 200)
        response = self.sup.query()
        self.assertEqual((response.status_code, response.json()["rows"][0][0]), (200, BUILD_A))
        self.assertTrue(os.path.isfile(self.marker()))

    def test_ont89_no_marker_stays_assignment_invalid(self):
        self.served_then_restarted()
        os.remove(self.marker())
        with support.captured_stdout() as log:
            self.sup.manager.step()
        self.assertEqual(self.sup.manager.state, "assignment_invalid")
        self.assertIn('"export_files"', log.getvalue())
        self.assertNotIn('"slot_resumed"', log.getvalue())
        self.assertEqual((self.sup.process.imports, self.sup.process.starts), (0, 0))
        self.assertEqual(self.sup.client.get("/readyz").json()["checks"], {"assignment": False, "endpoint": False})

    def test_ont89_a_marker_for_another_build_generation_or_manifest_stays_assignment_invalid(self):
        for name, change in (("build_id", BUILD_B), ("generation", 2), ("manifest_sha256", "1" * 64),
                             ("wall_scope", "eu-m002")):
            with self.subTest(name):
                self.sup.close()
                self.sup = Supervisor(self.env)
                self.addCleanup(self.sup.close)
                self.served_then_restarted()
                with open(self.marker(), encoding="utf-8") as handle:
                    document = json.load(handle)
                document[name] = change
                with open(self.marker(), "w", encoding="utf-8") as handle:
                    json.dump(document, handle)
                self.sup.manager.step()
                self.assertEqual(self.sup.manager.state, "assignment_invalid", name)
                self.assertEqual((self.sup.process.imports, self.sup.process.starts), (0, 0), name)
                self.assertFalse(os.path.exists(self.marker()), name)   # the volume emptied, as today

    def test_ont89_an_export_present_but_wrong_is_not_resumed(self):
        self.served_then_restarted(remove_export=False)
        with open(os.path.join(self.sup.slot_dir, "export", "nodes_Fund.csv"), "a") as handle:
            handle.write("tampered\n")
        with support.captured_stdout() as log:
            self.sup.manager.step()
        self.assertEqual(self.sup.manager.state, "assignment_invalid")
        self.assertIn('"export_file_sha256"', log.getvalue())
        self.assertNotIn('"slot_resumed"', log.getvalue())
        self.assertEqual(self.sup.process.starts, 0)
        # an empty export/ is present too: not resumed
        self.sup.close()
        self.sup = Supervisor(self.env)
        self.addCleanup(self.sup.close)
        self.served_then_restarted()
        os.makedirs(os.path.join(self.sup.slot_dir, "export"))
        self.sup.manager.step()
        self.assertEqual((self.sup.manager.state, self.sup.process.starts), ("assignment_invalid", 0))

    def test_ont89_a_resume_whose_build_check_fails_is_failed_and_not_started_again(self):
        self.served_then_restarted()
        self.sup.server.identity = [[BUILD_B, "risk", "eu-m001", "EU", AS_OF, support.KNOWN_AT]]
        self.sup.manager.step()
        snap = self.sup.manager.snapshot()
        self.assertEqual((snap["state"], snap["reason"]), ("failed", "build_check_failed"))
        self.assertIsNone(self.sup.process.process)
        self.assertEqual(self.sup.process.imports, 0)
        self.assertFalse(os.path.exists(self.marker()))
        self.assertEqual(code(self.sup.query()), "slot_not_ready")
        time.sleep(1.1)
        self.sup.manager.step()
        self.assertEqual((self.sup.manager.state, self.sup.process.starts), ("failed", 1))

    def test_ont89_a_new_generation_after_a_resume_loads_normally_and_replaces_the_marker(self):
        self.served_then_restarted()
        self.sup.manager.step()
        self.assertEqual(self.sup.manager.state, "ready")
        self.sup.server.identity = [[BUILD_B, "risk", "eu-m001", "EU", AS_OF, support.KNOWN_AT]]
        self.sup.assign(assignment_doc(2, BUILD_B))
        snap = self.sup.manager.snapshot()
        self.assertEqual((snap["state"], snap["generation"], snap["build_id"]), ("ready", 2, BUILD_B))
        self.assertEqual(self.sup.process.imports, 1)
        with open(self.marker(), encoding="utf-8") as handle:
            document = json.load(handle)
        self.assertEqual((document["generation"], document["build_id"]), (2, BUILD_B))
        # a later generation with export/ absent is never resumed: only the first after a start
        shutil.rmtree(os.path.join(self.sup.slot_dir, "export"))
        support.write_assignment(self.sup.slot_dir, dict(assignment_doc(3, BUILD_B), export={
            "folder": "export", "manifest_sha256": document["manifest_sha256"]}))
        self.sup.manager.step()
        self.assertEqual(self.sup.manager.state, "assignment_invalid")

    def test_ont89_going_idle_removes_the_marker(self):
        self.serve_a()
        self.assertTrue(os.path.isfile(self.marker()))
        self.sup.assign(assignment_doc(2, state="idle"))
        self.assertEqual(self.sup.manager.state, "idle")
        self.assertFalse(os.path.exists(self.marker()))
        self.assertEqual(os.listdir(self.sup.data_dir), [])


# ---------------------------------------------------------------- settings, processors, start and stop: ONT-46


class SettingsAndProcess(unittest.TestCase):
    def load(self, env):
        from ifp_common.settings import SettingsError, load
        from supervisor.settings import Settings

        with support.environment(env):
            try:
                return load(Settings)
            except SettingsError as error:
                return error

    def test_c3_slot_settings_and_their_defaults(self):
        s = self.load(support.SLOT_ENV)
        self.assertEqual((s.slot_number, s.slot_dir, s.slot_data_dir, s.neo4j_heap_mb, s.neo4j_pagecache_mb,
                          s.neo4j_start_timeout_seconds, s.neo4j_check_seconds, s.query_timeout_seconds,
                          s.run_margin_seconds, s.run_confirm_seconds, s.run_max_result_bytes, s.run_max_body_bytes,
                          s.sweep_seconds, s.slot_poll_seconds, s.session_audience),
                         (3, "/run/ifp/slot", "/slot", 768, 64, 180, 30, 20, 5, 10, 8388608, 1048576, 10, 1,
                          ("ontop-slot", "graph-slot")))

    def test_c3_wrong_settings_are_refused(self):
        from ifp_common.settings import SettingsError

        for env in (dict(support.SLOT_ENV, NEO4J_MODE="steward"), dict(support.SLOT_ENV, NEO4J_MODE="dev"),
                    dict(support.SLOT_ENV, SLOT_NO="11"), dict(support.SLOT_ENV, SLOT_NO="04"),
                    dict(support.SLOT_ENV, IFP_SERVICE="graph-slot-03"),
                    dict(support.SLOT_ENV, IFP_CELL="global", IFP_REGION="GLOBAL"),
                    dict(support.SLOT_ENV, NEO4J_HEAP_MB="0")):
            self.assertIsInstance(self.load(env), SettingsError, env)

    def test_ont46_java_under_taskset_with_12_processors_shared_with_4(self):
        from supervisor.neo4j_process import Neo4jProcess, cpu_list

        self.assertEqual((cpu_list(12), cpu_list(5), cpu_list(4)), ("4-11", "4-4", None))
        a = type("A", (), {"files": lambda self, kind: [("Build", "/s/b.csv")] if kind == "nodes" else [],
                           "password": PASSWORD})()
        process = Neo4jProcess(data_dir="/tmp/x", conf_template="/dev/null", heap_mb=768, pagecache_mb=64, processors=12)
        self.assertEqual(process.import_command(a)[:3], ["taskset", "-c", "4-11"])
        with support.captured_stdout() as log:
            process = Neo4jProcess(data_dir="/tmp/x", conf_template="/dev/null", heap_mb=768, pagecache_mb=64, processors=4)
        self.assertEqual(process.import_command(a)[0], "/var/lib/neo4j/bin/neo4j-admin")
        self.assertEqual(log.getvalue().count('"cpu_sets_shared"'), 1)

    def test_ont46_the_server_jvm_is_started_under_taskset(self):
        from supervisor.neo4j_process import Neo4jProcess

        process = Neo4jProcess(data_dir="/tmp/x", conf_template="/dev/null", heap_mb=768, pagecache_mb=64, processors=12)
        self.assertEqual(process._command(["/var/lib/neo4j/bin/neo4j", "console"]),
                         ["taskset", "-c", "4-11", "/var/lib/neo4j/bin/neo4j", "console"])

    def run_supervisor(self, env):
        full = {"PATH": os.environ["PATH"], "HOME": "/tmp", "PYTHONPATH": "/opt/ifp"}
        full.update(env)
        return subprocess.Popen([sys.executable, "-m", "supervisor"], cwd="/opt/ifp", env=full,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def test_c3_a_wrong_setting_stops_the_start_with_exit_code_2(self):
        process = self.run_supervisor(dict(support.SLOT_ENV, NEO4J_MODE="dev"))
        out, err = process.communicate(timeout=30)
        self.assertEqual(process.returncode, 2)
        self.assertIn(b"NEO4J_MODE", err)

    def test_c3_steward_mode_without_its_settings_stops_the_start_with_exit_code_2(self):
        # Since branch 46 steward is a mode of the same image: __main__ hands it to the steward
        # package, whose own settings (STEWARD_COPY_ROLE, ...) a slot's environment lacks.
        process = self.run_supervisor(dict(support.SLOT_ENV, NEO4J_MODE="steward"))
        out, err = process.communicate(timeout=30)
        self.assertEqual(process.returncode, 2)
        self.assertIn(b"STEWARD_COPY_ROLE", err)

    def test_c8_the_process_waits_for_the_keys_serves_idle_and_ends_with_0_on_sigterm(self):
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
                self.assertLess(time.time() - started, 30)
                events = [json.loads(line)["event"] for line in lines if line.startswith("{")]
                self.assertIn("supervisor_stopped", events)
                self.assertIn("release_loaded", events)
            finally:
                if process.poll() is None:
                    process.kill()

    def test_c8_shutdown_stops_neo4j(self):
        sup = Supervisor()
        self.addCleanup(sup.close)
        sup.assign(assignment_doc(1))
        pid = sup.process.process.pid
        sup.manager.shutdown()
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)


class GraphValues(unittest.TestCase):
    def test_c61_values_are_json_and_graph_objects_are_refused(self):
        import datetime

        from supervisor.graph import ResultNotScalar, to_json_value

        self.assertEqual(to_json_value([1, "a", None, True, {"k": [1]}]), [1, "a", None, True, {"k": [1]}])
        self.assertEqual(to_json_value(datetime.date(2026, 6, 30)), "2026-06-30")
        from neo4j.time import Date, DateTime
        import pytz

        self.assertEqual(to_json_value(Date(2026, 6, 30)), "2026-06-30")
        self.assertEqual(to_json_value(DateTime(2026, 7, 15, 23, 59, 59, tzinfo=pytz.UTC)), "2026-07-15T23:59:59.000000000Z")

        class Node:
            pass
        with self.assertRaises(ResultNotScalar):
            to_json_value(Node())

    def test_c61_error_classes(self):
        from supervisor.graph import RunFailed, RunTimeout, TooLarge, WriteRefused, classify

        def err(code, message=""):
            return type("E", (Exception,), {"code": code, "message": message})()
        self.assertIsInstance(classify(err("Neo.ClientError.Transaction.TransactionTimedOutClientConfiguration")), RunTimeout)
        self.assertIsInstance(classify(err("Neo.TransientError.Transaction.Terminated")), RunTimeout)
        self.assertIsInstance(classify(err("Neo.ClientError.General.WriteOnReadOnlyAccessDatabase")), WriteRefused)
        self.assertIsInstance(classify(err("Neo.TransientError.General.OutOfMemoryError")), TooLarge)
        self.assertIsInstance(classify(err("Neo.ClientError.Procedure.ProcedureCallFailed",
                                           "Procedure was blocked since minimum estimated memory exceeds")), TooLarge)
        self.assertIsInstance(classify(err("Neo.ClientError.Procedure.ProcedureNotFound")), RunFailed)

    def test_c5_the_build_check_compares_six_values_with_any_time_form(self):
        from supervisor.assignment import Assignment
        from supervisor.manager import build_matches

        a = Assignment(generation=1, state="assigned", build_id=BUILD_A, projection="risk", wall_scope="eu-m001",
                       region="EU", as_of=AS_OF, known_at="2026-12-21T08:40:11Z")
        good = [BUILD_A, "risk", "eu-m001", "EU", "2026-12-18", "2026-12-21T08:40:11.000000000Z"]
        self.assertTrue(build_matches([good], a))
        self.assertFalse(build_matches([good, good], a))
        self.assertFalse(build_matches([good[:5] + ["2026-12-21T08:40:12Z"]], a))
        self.assertFalse(build_matches([good[:4] + ["2026-12-17", good[5]]], a))


# ---------------------------------------------------------------- the image: ONT-24


@unittest.skipUnless(os.path.isdir("/opt/ifp/tests/image"), "runs in the image's test stage")
class Image(unittest.TestCase):
    def test_ont24_base_by_digest_gds_by_checksum(self):
        with open("/opt/ifp/tests/image/Dockerfile", encoding="utf-8") as handle:
            text = handle.read()
        froms = [line for line in text.splitlines() if line.startswith("FROM neo4j:")]
        self.assertTrue(froms)
        for line in froms:
            self.assertRegex(line, r"^FROM neo4j:5\.26\.35-community@sha256:[0-9a-f]{64} AS ")
        self.assertRegex(text, r"ADD --checksum=sha256:[0-9a-f]{64} --chmod=0644 \\\n\s+https://graphdatascience\.ninja/")

    def test_ont24_the_accepted_alerts_and_licences_are_listed(self):
        import re

        with open("/opt/ifp/tests/image/neo4j.md", encoding="utf-8") as handle:
            text = handle.read()
        with open("/opt/ifp/tests/image/Dockerfile", encoding="utf-8") as handle:
            recipe = handle.read()
        self.assertIn(re.search(r"neo4j:5\.26\.35-community@(sha256:[0-9a-f]{64})", recipe).group(1), text)
        for needle in ("GPLv3", "pre-release agreement", "debug.log", "dbms.*", "scanner", "item 23"):
            self.assertIn(needle, text)

    def test_ont24_the_supervisor_is_present_and_runs_as_10001(self):
        self.assertEqual((os.getuid(), os.getgid()), (10001, 10001))
        self.assertTrue(os.path.isfile("/opt/ifp/supervisor/__main__.py"))
        self.assertTrue(os.access("/var/lib/neo4j/bin/neo4j-admin", os.X_OK))
        self.assertTrue(os.access("/var/lib/neo4j/bin/cypher-shell", os.X_OK))
        self.assertTrue(os.access("/usr/bin/taskset", os.X_OK))
        self.assertEqual(os.listdir("/var/lib/neo4j/plugins"), ["neo4j-graph-data-science-2.13.16.jar"])

    def test_ont24_the_release_and_the_policy_data_are_baked_in(self):
        for contract in ("research", "risk", "client", "trading", "ops", "sys-sample-dashboard", "_platform"):
            self.assertTrue(os.path.isdir(f"/opt/ifp/generated/templates/{contract}"), contract)
        self.assertTrue(os.path.isdir("/opt/ifp/generated/builder"))
        self.assertTrue(os.path.isfile("/app/generated/policy/data.json"))
        self.assertTrue(os.path.isfile("/opt/ifp/neo4j-slot/neo4j.conf"))

    def test_ont24_python_is_the_pinned_one_with_ifp_common_and_the_driver(self):
        self.assertEqual(sys.version_info[:3], (3, 13, 18))
        import ifp_common.deps  # noqa: F401
        import neo4j

        self.assertEqual(neo4j.__version__, "5.28.8")
        self.assertFalse(os.path.exists("/opt/python/bin/pip"))


if __name__ == "__main__":
    unittest.main()
