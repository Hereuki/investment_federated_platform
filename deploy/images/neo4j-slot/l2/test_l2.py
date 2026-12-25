"""L2 of ifp/neo4j-slot (docs/test-plans/neo4j-supervisor.md, the L2 cases of branch 42): one real
slot - the supervisor, Neo4j 5.26.35 Community and GDS 2.13.16 - in the throw-away project
ifp-t42, against hand-made fixture builds and hand-written compiled templates (the compiler comes
in branch 43). The runner writes export/ and assignment.json into the slot's sub-path as the
builder will (branch 44) and calls the supervisor as query-api and projection-builder do.

    python -m unittest -v /opt/ifp/l2/test_l2.py     (the "test" service of compose.l2.yaml)

The tests run in name order: build A (generation 1), build B (generation 2: re-pointing), build
A again (generation 3: two loads of one build compared), then the slot is freed.
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import socket
import sys
import time
import unittest

import httpx

sys.path.insert(0, "/opt/ifp/l2")
import l2lib  # noqa: E402
from l2lib import BUILD_A, BUILD_B, SLOT_HOST  # noqa: E402

BASE = f"http://{SLOT_HOST}:8000"
SLOTS = "/run/ifp/slots"
DATA = "/slotdata"                      # the slot's data volume, read-only here
CRED = l2lib.Credentials("/keys")
MARKERS = ["ENT-RESTRICTED-L2-MARKER-0001", "ENT-RESTRICTED-L2-MARKER-0002"]
LOAD_WAIT_SECONDS = 420
STATE: dict = {}


def status() -> dict:
    response = httpx.get(BASE + "/v1/status", headers={"X-IFP-Assertion": CRED.assertion(
        "projection-builder", method="GET", path="/v1/status")}, timeout=10)
    response.raise_for_status()
    return response.json()


def wait_ready(generation: int, build: str, *, seen_loading: list | None = None) -> dict:
    deadline = time.time() + LOAD_WAIT_SECONDS
    last = None
    while time.time() < deadline:
        snap = status()
        if (snap["state"], snap["load_step"], snap["generation"]) != last:
            print("status:", json.dumps({k: snap[k] for k in ("state", "reason", "load_step", "generation")}), flush=True)
            last = (snap["state"], snap["load_step"], snap["generation"])
        if snap["state"] == "loading" and snap["generation"] == generation and seen_loading is not None:
            seen_loading.append(code(run("risk/l2_count", build=build)))
        if snap["state"] == "ready" and snap["generation"] == generation and snap["build_id"] == build:
            return snap
        if snap["state"] in ("failed", "assignment_invalid") and snap["generation"] == generation:
            raise AssertionError(f"the load failed: {snap}")
        time.sleep(0.5)
    raise AssertionError(f"not ready in {LOAD_WAIT_SECONDS} s: {last}")


def run(template: str, parameters: dict | None = None, *, build: str = BUILD_A, token: str | None = None,
        caller: str = "query-api", timeout: int | None = None, deny: list | None = None, **extra) -> httpx.Response:
    body = {"template_id": template, "parameters": parameters or {}, "build_id": build}
    if deny is not None:
        body["deny"] = deny
    if timeout is not None:
        body["timeout_seconds"] = timeout
    body.update(extra)
    headers = {"X-IFP-Assertion": CRED.assertion(caller), "Authorization": "Bearer " + (token or CRED.session())}
    return httpx.post(BASE + "/v1/run", json=body, headers=headers, timeout=90)


def code(response) -> str | None:
    try:
        return response.json()["error"]["code"]
    except (KeyError, ValueError, TypeError):
        return None


def session_b() -> str:
    return CRED.session(wall_scope="eu-m002", walls=["M-EU-002"])


def nodes_of(fixture: dict) -> int:
    return sum(len(rows) for rows in fixture["nodes"].values())


def digest(build: str, token: str | None = None) -> dict:
    """The internal node ids, the _fastrp vectors and the WCC, Louvain and Leiden partitions."""
    ids = run("risk/l2_ids", build=build, token=token).json()["rows"]
    out = {"element_ids": {r[0]: r[1] for r in ids}, "vectors": {r[0]: r[2] for r in ids}}
    for name in ("wcc", "louvain", "leiden"):
        rows = run(f"risk/l2_{name}", build=build, token=token, deny=[], timeout=20).json()["rows"]
        groups: dict = {}
        for node, community in rows:
            groups.setdefault(community, []).append(node)
        out[name] = sorted(sorted(g) for g in groups.values())
    return out


class SlotL2(unittest.TestCase):
    fixture_a = l2lib.fixture(BUILD_A)
    fixture_b = l2lib.fixture(BUILD_B)

    def test_00_ont08_an_idle_slot_admits_nothing(self):
        snap = status()
        self.assertEqual((snap["state"], snap["generation"], snap["build_id"]), ("idle", 0, None))
        self.assertEqual(code(run("risk/l2_count")), "slot_idle")

    def test_01_ont30_the_load_sequence_on_the_fixture_build(self):
        started = time.time()
        l2lib.write_build(SLOTS, BUILD_A, 1, l2lib.PASSWORD_A)
        loading: list = []
        snap = wait_ready(1, BUILD_A, seen_loading=loading)
        print(f"ONT-30: build A loaded in {time.time() - started:.1f} s", flush=True)
        self.assertTrue(set(loading) <= {"slot_loading"}, loading)
        self.assertEqual((snap["load_step"], snap["projection"], snap["wall_scope"], snap["region"]),
                         (7, "risk", "eu-m001", "EU"))
        self.assertNotIn(l2lib.PASSWORD_A, json.dumps(snap))
        self.assertEqual(run("risk/l2_settings").json()["rows"], [["neo4j"]])
        STATE["digest_a1"] = digest(BUILD_A)

    def test_02_ont10_the_slice_template_returns_the_expected_rows(self):
        for fund in self.fixture_a["funds"]:
            response = run("risk/l2_fund_holdings", {"fund": fund})
            self.assertEqual(response.status_code, 200, response.text)
            body = response.json()
            self.assertEqual(body["columns"], ["holding", "instrument_name", "weight_pct"])
            self.assertEqual(body["rows"], [list(r) for r in self.fixture_a["expected_holdings"][fund]])
            self.assertEqual((body["ended_confirmed"], body["completion"], body["generation"]), (True, None, 1))
            self.assertEqual(body["engine"], {"name": "neo4j", "version": "5.26.35", "gds": "2.13.16",
                                              "slot": "neo4j-slot-03", "seed": 42})

    def test_03_ont30_fastrp_was_written_at_step_4(self):
        vectors = STATE["digest_a1"]["vectors"]
        self.assertEqual(len(vectors), nodes_of(self.fixture_a))
        self.assertTrue(all(isinstance(v, list) and len(v) == 256 for v in vectors.values()))

    def test_04_ont34_a_traversal_complete_stopped_at_the_node_cap_and_at_the_budget(self):
        issuers = self.fixture_a["issuers"]
        body = run("risk/l2_supply_reach", {"issuer": issuers[0]}, deny=MARKERS).json()
        self.assertEqual(body["rows"], [[i] for i in issuers[1:6]])
        self.assertEqual(body["completion"], {"state": "complete", "reason": None, "steps_reached": 5})
        body = run("risk/l2_supply_reach", {"issuer": issuers[0]}, deny=MARKERS + [issuers[2]]).json()
        self.assertEqual(body["rows"], [[issuers[1]]])       # the denied node and all beyond it are absent
        body = run("risk/l2_supply_reach_capped", {"issuer": issuers[0]}, deny=[]).json()
        self.assertEqual(body["completion"], {"state": "stopped", "reason": "node_cap", "steps_reached": 2})
        response = run("risk/l2_supply_reach_slow", {"issuer": issuers[0]}, deny=[], timeout=1)
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        print("ONT-34 budget:", body["completion"], flush=True)
        self.assertEqual((body["completion"]["state"], body["completion"]["reason"]), ("stopped", "budget"))
        self.assertEqual(len(body["rows"]), body["completion"]["steps_reached"])
        body = run("risk/l2_reach_bounded", {"issuer": issuers[0]}, deny=[]).json()
        self.assertEqual(body["rows"], [[i] for i in issuers[1:5]])
        self.assertEqual(code(run("risk/l2_supply_reach", {"issuer": issuers[0]})), "validation_failed")

    def test_05_c61_an_algorithm_on_its_own_projection(self):
        response = run("risk/l2_wcc", deny=MARKERS, timeout=20)
        self.assertEqual(response.status_code, 200, response.text)
        issuers = self.fixture_a["issuers"]
        component = {r[0]: r[1] for r in response.json()["rows"]}
        self.assertEqual(sorted(component), sorted(issuers))
        self.assertEqual(len({component[i] for i in issuers[:6]}), 1)
        self.assertNotEqual(component[issuers[0]], component[issuers[6]])
        rows = run("risk/l2_wcc", deny=MARKERS + [issuers[2]], timeout=20).json()["rows"]
        self.assertNotIn(issuers[2], [r[0] for r in rows])
        self.assertEqual(status()["open_projections"], 0)

    def test_05b_ont84_ont85_a_stream_only_similarity_counts_then_streams(self):
        # The chain ISS-01 -> ... -> ISS-06: ISS-03's neighbours are 02 and 04, so 01 shares one of
        # two (500) and 05 one of three (333); with 01 denied, 02's neighbours are 03 alone, which
        # 04 shares of its two (500), and 01 is neither a candidate nor a neighbour.
        issuers = self.fixture_a["issuers"]
        response = run("risk/l2_jaccard", {"node": issuers[2]}, deny=MARKERS, timeout=20)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["rows"], [[issuers[2], issuers[0], 500], [issuers[2], issuers[4], 333]])
        rows = run("risk/l2_jaccard", {"node": issuers[1]}, deny=[issuers[0]], timeout=20).json()["rows"]
        self.assertEqual(rows, [[issuers[1], issuers[3], 500]])
        response = run("risk/l2_cosine", {"node": issuers[0]}, deny=[issuers[1]], timeout=20)
        self.assertEqual(response.status_code, 200, response.text)
        rows = response.json()["rows"]
        self.assertEqual(len(rows), len(issuers) - 2)                     # every candidate but the denied one
        self.assertTrue(all(r[0] == issuers[0] and r[1] not in (issuers[0], issuers[1])
                            and isinstance(r[2], int) and -1000 <= r[2] <= 1000 for r in rows), rows)
        self.assertEqual(status()["open_projections"], 0)                  # nothing projected
        for template in ("risk/l2_jaccard_small_rule", "risk/l2_jaccard_over_cap"):   # 8 issuers: above both
            response = run(template, {"node": issuers[2]}, deny=[], timeout=20)
            self.assertEqual((response.status_code, code(response)), (413, "algorithm_too_large"), template)

    def test_06_ont35_the_size_rule_refuses_before_the_projection(self):
        response = run("risk/l2_wcc_small_rule", deny=[], timeout=20)
        self.assertEqual((response.status_code, code(response)), (413, "algorithm_too_large"))
        self.assertEqual(status()["open_projections"], 0)

    def test_07_ont37_an_algorithm_past_the_budget(self):
        started = time.time()
        response = run("risk/l2_algorithm_slow", deny=MARKERS, timeout=2)
        took = time.time() - started
        print(f"ONT-37: answered after {took:.1f} s (budget 2 s)", flush=True)
        self.assertEqual((response.status_code, code(response)), (409, "operation_budget_spent"))
        self.assertEqual(run("risk/l2_transactions").json()["rows"], [[0]])
        self.assertEqual(status()["open_projections"], 0)
        self.assertLess(took, 2 + 1 + 10 + 5)

    def test_08_c61_a_look_up_past_its_timeout(self):
        response = run("risk/l2_slow", timeout=2)
        self.assertEqual((response.status_code, code(response)), (504, "query_timeout"))
        self.assertEqual(run("risk/l2_transactions").json()["rows"], [[0]])

    def test_09_ont25_a_value_with_quotes_braces_dollar_comment_and_line_break(self):
        hostile = "x' }) MATCH (n) DETACH DELETE n // \" {a: $text} ` \\\nRETURN 1"
        response = run("risk/l2_echo", {"text": hostile})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["rows"], [[hostile, BUILD_A]])
        self.assertEqual(run("risk/l2_count").json()["rows"], [[nodes_of(self.fixture_a) + 1]])

    def test_10_ont31_writes_refused_and_write_probe(self):
        self.assertEqual(code(run("risk/l2_write")), "neo4j_error")
        build_test = CRED.session(kind="build_test")
        response = run("_platform/write_probe", caller="projection-builder", token=build_test)
        self.assertEqual((response.status_code, response.json()), (200, {"write_refused": True}))
        self.assertEqual(code(run("_platform/write_probe")), "caller_not_allowed")
        self.assertEqual(run("risk/l2_count").json()["rows"], [[nodes_of(self.fixture_a) + 1]])

    def test_11_ont43_publish_templates_on_the_clean_build(self):
        build_test = CRED.session(kind="build_test")
        # The compiled platform templates of the release (generated/templates/_platform/), not copies.
        counts = run("_platform/publish_counts", caller="projection-builder", token=build_test).json()["rows"]
        want = {("label", label): len(rows) for label, rows in self.fixture_a["nodes"].items()}
        want.update({("type", kind): len(rows) for kind, rows in self.fixture_a["rels"].items()})
        want[("label", "Build")] = 1                                     # exactly one :Build node
        self.assertEqual({(kind, name): n for kind, name, n in counts}, {k: v for k, v in want.items() if v})
        walls = run("_platform/publish_walls", {"walls": ["M-EU-001"]}, caller="projection-builder", token=build_test)
        self.assertEqual(walls.json().get("rows"), [[0]], walls.text)
        residency = run("_platform/publish_residency", {"region": "EU"}, caller="projection-builder", token=build_test)
        self.assertEqual(residency.json().get("rows"), [[0]], residency.text)

    def test_12_ont12_the_barrier_on_a_real_slot(self):
        self.assertEqual(code(run("risk/l2_count", build=BUILD_B)), "build_identity_mismatch")
        self.assertEqual(code(run("risk/l2_count", token=session_b())), "slot_assignment_mismatch")
        self.assertEqual(code(run("risk/l2_nope")), "template_not_found")
        self.assertEqual(code(run("risk/l2_count", cypher="MATCH (n) DETACH DELETE n")), "cypher_not_accepted")
        self.assertEqual(code(run("risk/l2_count", caller="tick-ingest")), "caller_not_allowed")
        rows = run("risk/l2_fund_holdings", {"fund": self.fixture_b["funds"][0]}).json()["rows"]
        self.assertEqual(rows, [])             # no data of B exists in the slot

    def test_13_ont19_l2_port_7687_closed_and_nothing_on_7474_from_outside(self):
        for port in (7687, 7474, 7473):
            with self.assertRaises(OSError):
                socket.create_connection((SLOT_HOST, port), timeout=3).close()
        socket.create_connection((SLOT_HOST, 8000), timeout=3).close()

    def test_14_ont16_eight_parallel_look_ups(self):
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            answers = list(pool.map(lambda _: run("risk/l2_count"), range(8)))
        self.assertEqual([a.status_code for a in answers], [200] * 8)

    def test_15_ont17_fifty_look_ups_and_ten_algorithm_runs(self):
        fund = self.fixture_a["funds"][0]
        for _ in range(50):
            self.assertEqual(run("risk/l2_fund_holdings", {"fund": fund}).status_code, 200)
        for _ in range(10):
            self.assertEqual(run("risk/l2_louvain", deny=[], timeout=20).status_code, 200)
        # run.sh reads the slot's memory.peak and OOM state afterwards

    def test_16_ont40_the_log_test(self):
        """Traversals and algorithms with marker deny ids, a failing query with a marker
        parameter and calls ended by the timeout ran above; now no marker in any file of /slot."""
        self.assertEqual(code(run("risk/l2_fail", {"text": MARKERS[0]})), "neo4j_error")
        run("risk/l2_supply_reach", {"issuer": self.fixture_a["issuers"][0]}, deny=MARKERS)
        found = []
        for root, _, files in os.walk(DATA):
            for name in files:
                path = os.path.join(root, name)
                try:
                    with open(path, "rb") as handle:
                        data = handle.read()
                except OSError as error:
                    found.append(f"unreadable {path}: {error}")
                    continue
                found += [f"{m} in {path}" for m in MARKERS if m.encode() in data]
        self.assertEqual(found, [])
        query_log = os.path.join(DATA, "logs", "query.log")
        self.assertFalse(os.path.exists(query_log) and os.path.getsize(query_log) > 0)
        self.assertTrue(os.path.isfile(os.path.join(DATA, "logs", "debug.log")))

    # ------------------------------------------------------------------ re-pointing to B, back to A, freeing

    def test_20_ont13_re_pointing_loads_build_b_and_a_is_gone(self):
        l2lib.write_build(SLOTS, BUILD_B, 2, l2lib.PASSWORD_B)
        loading: list = []
        wait_ready(2, BUILD_B, seen_loading=loading)
        self.assertTrue(set(loading) <= {"slot_loading", "build_identity_mismatch", "slot_assignment_mismatch"}, loading)
        fund = self.fixture_b["funds"][2]
        response = run("risk/l2_fund_holdings", {"fund": fund}, build=BUILD_B, token=session_b())
        self.assertEqual(response.json()["rows"], [list(r) for r in self.fixture_b["expected_holdings"][fund]])
        self.assertEqual(code(run("risk/l2_count")), "slot_assignment_mismatch")
        self.assertEqual(code(run("risk/l2_count", build=BUILD_A, token=session_b())), "build_identity_mismatch")
        found = []
        for root, _, files in os.walk(DATA):
            for name in files:
                with open(os.path.join(root, name), "rb") as handle:
                    if b"FND-A-1" in handle.read():
                        found.append(name)
        self.assertEqual(found, [])          # A's data, transaction logs and log files are gone

    def test_21_ont43_publish_templates_on_the_doctored_build(self):
        build_test = CRED.session(kind="build_test", wall_scope="eu-m002", walls=["M-EU-002"])
        walls = run("_platform/publish_walls", {"walls": ["M-EU-002"]}, build=BUILD_B, caller="projection-builder",
                    token=build_test)
        self.assertEqual(walls.json().get("rows"), [[1]], walls.text)
        residency = run("_platform/publish_residency", {"region": "EU"}, build=BUILD_B, caller="projection-builder",
                        token=build_test)
        self.assertEqual(residency.json().get("rows"), [[1]], residency.text)

    def test_22_ont33_two_loads_of_one_build_are_equal(self):
        l2lib.write_build(SLOTS, BUILD_A, 3, l2lib.PASSWORD_A)
        wait_ready(3, BUILD_A)
        second = digest(BUILD_A)
        first = STATE["digest_a1"]
        for key in ("element_ids", "vectors", "wcc", "louvain", "leiden"):
            self.assertEqual(second[key], first[key], key)

    def test_30_ont42_a_freed_slot_empties_its_data_volume(self):
        l2lib.write_assignment(os.path.join(SLOTS, l2lib.SLOT),
                               {"version": 2, "engine": "neo4j", "generation": 4, "slot_no": 3, "state": "idle"})
        deadline = time.time() + 120
        while status()["state"] != "idle" and time.time() < deadline:
            time.sleep(1)
        self.assertEqual(status()["state"], "idle")
        self.assertEqual(sorted(os.listdir(DATA)), [])
        self.assertEqual(code(run("risk/l2_count")), "slot_idle")


if __name__ == "__main__":
    unittest.main()
