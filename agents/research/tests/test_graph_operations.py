"""Research's graph operations (branch 48, the owner's requirement): kinds traversal and algorithm.

L1, no database; runs where tests/test_cypher_templates.py runs (that module also holds the
one-level steps of the traversals to the look-ups' rules). agents/research/TESTPLAN.md, RNG-*:
the operations are in the contract with their templates, subgraph types and bounds in the form
of generated-layout.md 4.2 and 4.4, the instructions name them, and their test questions carry
the fixed answers that tests/parity/research/export.py computes with networkx, independently of Neo4j (checked
on GDS by tests/parity/research/run_l2.sh).
"""

from __future__ import annotations

import pytest

from test_cypher_templates import LOOKUPS, SRC, TEMPLATES, contract, cypher, expected, questions, spec

TRAVERSALS = ["issuer_customer_reach", "issuer_supplier_reach"]
ALGORITHMS = ["issuer_similar_by_embedding", "issuer_similar_by_neighbours", "issuer_supply_community",
              "issuer_supply_paths"]
GRAPH_OPERATIONS = TRAVERSALS + ALGORITHMS
PROJECTION_MAX_NODES, PROJECTION_MAX_RELATIONSHIPS = 17728, 62520  # caps (generated-layout.md 5)
# 4.4, "Algorithm templates": the parameters the team may set and the answer columns the compiler provides.
ALGORITHM_TABLE = {
    "louvain": ({"maxLevels", "maxIterations"}, set(), {"member", "community", "community_size"}),
    "leiden": ({"maxLevels"}, set(), {"member", "community", "community_size"}),
    "wcc": (set(), set(), {"member", "community", "community_size"}),
    "bfs": ({"maxDepth"}, {"source", "target"}, {"step", "node"}),
    "dijkstra": (set(), {"source", "target"}, {"step", "node", "cost"}),
    "yens": ({"k"}, {"source", "target"}, {"path", "step", "node", "cost"}),
    "jaccard": ({"k"}, {"node"}, {"node", "similar", "score"}),
    "cosine": ({"k"}, {"node"}, {"node", "similar", "score"}),
}


def test_rng01_the_contract_lists_every_operation_and_its_subgraph_types():
    c = contract()
    assert sorted(c["operations"]) == sorted(LOOKUPS + GRAPH_OPERATIONS)
    for operation in GRAPH_OPERATIONS:
        assert (TEMPLATES / f"{operation}.yaml").is_file()
    for name, sub in c["subgraphs"].items():
        assert sub["classes"] and set(sub["classes"]) <= set(c["terms"]["classes"]), name
        assert set(sub["relations"]) <= set(c["terms"]["relations"]), name
        assert sub["orientation"] in ("natural", "undirected") and isinstance(sub["weight"], bool)
        assert 0 < sub["size_rule"]["max_nodes"] <= PROJECTION_MAX_NODES
        assert 0 < sub["size_rule"]["max_relationships"] <= PROJECTION_MAX_RELATIONSHIPS


def test_rng01b_the_deny_expansion_of_research():
    """defining_relations (4.2, 7.13): a restricted issuer brings its instruments, the ESG
    assessments of it and the deal events that target it."""
    c = contract()
    assert c["defining_relations"] == [
        {"relation": "ifp:issuedBy", "deny": "subject"},
        {"relation": "ifp:assesses", "deny": "subject"},
        {"relation": "ifp:targets", "deny": "subject"},
    ]
    assert all(r["relation"] in c["terms"]["relations"] for r in c["defining_relations"])


@pytest.mark.parametrize("operation", TRAVERSALS)
def test_rng02_a_traversal_is_stepwise_and_bounded_by_its_node_cap(operation):
    tpl = spec(operation)
    assert tpl["kind"] == "traversal" and tpl["aggregate"] is False
    t = tpl["traversal"]
    assert t["form"] == "stepwise" and t["seed"] in {p["name"] for p in tpl["parameters"] if p["type"] == "entity"}
    assert t["frontier_column"] in {c["name"] for c in tpl["result"]["columns"] if c["type"] == "entity"}
    assert 1 <= tpl["node_cap"] <= PROJECTION_MAX_NODES and "limit" not in tpl["result"]
    text = cypher(operation)
    assert "$_frontier" in text and "NOT" in text and "$_visited" in text, "the frontier and the visited set"
    assert "{_step}" in tpl["result"]["statement"]


@pytest.mark.parametrize("operation", ALGORITHMS)
def test_rng03_an_algorithm_template_has_no_cypher(operation):
    tpl = spec(operation)
    assert tpl["kind"] == "algorithm" and not (TEMPLATES / f"{operation}.cypher").exists()
    a = tpl["algorithm"]
    settable, entity_params, columns = ALGORITHM_TABLE[a["name"]]
    assert a["subgraph"] in contract()["subgraphs"]
    assert set(a.get("parameters") or {}) <= settable
    assert {p["name"] for p in tpl["parameters"]} == entity_params
    assert all(p["type"] == "entity" for p in tpl["parameters"]), "no free value narrows an algorithm"
    assert {c["name"] for c in tpl["result"]["columns"]} == columns
    for c in tpl["result"]["columns"]:
        if c["name"] in ("score", "cost"):
            assert c["type"] == "decimal" and c["scale"] == 3
    assert 1 <= tpl["node_cap"] <= PROJECTION_MAX_NODES and tpl["aggregate"] is False


def test_rng04_the_bounds_of_the_owner():
    paths = spec("issuer_supply_paths")["algorithm"]
    assert paths["name"] in ("bfs", "dijkstra", "yens") and paths["parameters"]["k"] <= 3
    assert spec("issuer_supply_community")["algorithm"]["name"] in ("louvain", "leiden", "wcc")
    for op in ("issuer_similar_by_neighbours", "issuer_similar_by_embedding"):
        assert spec(op)["algorithm"]["parameters"]["k"] <= 10 and spec(op)["result"]["limit"] <= 10
    assert spec("issuer_similar_by_neighbours")["algorithm"]["name"] == "jaccard"
    assert spec("issuer_similar_by_embedding")["algorithm"]["name"] == "cosine"
    sub = contract()["subgraphs"][paths["subgraph"]]
    assert sub["orientation"] == "natural", "paths follow supply"
    assert sub["weight"] is True, "Yen runs on a weighted subgraph (4.4)"


def test_rng05_the_instructions_name_every_operation():
    text = (SRC / "instructions.md").read_text(encoding="utf-8")
    for operation in LOOKUPS + GRAPH_OPERATIONS:
        assert f"`{operation}`" in text, operation
    assert "model-derived" in text and "stopped at the budget" in text


GRAPH_QUESTIONS = {
    "research-q16": ("reach_up_0042", "issuer_supplier_reach"),
    "research-q17": ("reach_down_0005", "issuer_customer_reach"),
    "research-q18": ("reach_up_deepest", "issuer_supplier_reach"),
    "research-q19": ("paths_0005_0042", "issuer_supply_paths"),
    "research-q20": ("community_planted", "issuer_supply_community"),
    "research-q21": ("neighbours_0001", "issuer_similar_by_neighbours"),
}


def graph_case(name: str, build: str = "eu-public", deny=()) -> dict:
    [case] = [c for c in expected()["graph"]["cases"]
              if c["case"] == name and c["build"] == build and c["deny"] == sorted(deny)]
    return case


@pytest.mark.parametrize("qid", sorted(GRAPH_QUESTIONS))
def test_rng06_every_graph_question_has_its_fixed_answer(qid):
    case_name, operation = GRAPH_QUESTIONS[qid]
    [q] = [e for e in questions() if e["id"] == qid]
    assert q["expect"]["operation"] == operation and {"routing", "publish_test"} <= set(q["use"])
    facts = [f["values"] for f in q["expect"]["facts"]]
    for build in ("eu-public", "eu-rl01", "us-public", "us-rl01"):  # the same supply network everywhere
        case = graph_case(case_name, build)
        assert q["expect"]["parameters"] == case["parameters"]
        if operation.endswith("_reach"):
            rows = [{"reached": r["reached"], "via": r["via"]} for r in case["rows"]]
            assert q["expect"]["fact_count"] == len(rows)
            assert facts and all(f in rows for f in facts)
        elif operation == "issuer_supply_paths":
            nodes = [{"path": i + 1, "step": s, "node": n, "cost": case["costs"][i][s]}
                     for i, p in enumerate(case["paths"]) for s, n in enumerate(p)]
            assert facts == nodes and q["expect"]["fact_count"] == len(nodes)
        elif operation == "issuer_supply_community":
            assert sorted(f["member"] for f in facts) == case["members"]
            assert {f["community"] for f in facts} == {case["community"]}
            assert all(f["community_size"] == len(case["members"]) for f in facts)
            assert q["expect"]["fact_count"] == 60, "every issuer of the view has its community"
        elif operation == "issuer_similar_by_neighbours":
            assert [{"similar": f["similar"], "score": f["score"]} for f in facts] == case["rows"]


def test_rng07_the_planted_chain_and_a_walk_of_unknown_depth():
    """The fixed answers on the planted supply chain of demo-world.md 7.1, and the walk that
    reaches step 9 on the generated part of the supply network (the depth is not known in advance)."""
    assert [(r["reached"], r["_step"]) for r in graph_case("reach_up_0042")["rows"]] == [
        ("ISS-GL-0003", 1), ("ISS-GL-0006", 1), ("ISS-GL-0005", 2)]
    assert graph_case("paths_0005_0042")["paths"] == [["ISS-GL-0005", "ISS-GL-0003", "ISS-GL-0042"]]
    assert graph_case("paths_0005_0042")["costs"] == [["0.000", "0.040", "0.390"]]
    assert graph_case("paths_0042_0005")["paths"] == [], "supply paths follow the direction of supply"
    assert graph_case("community_planted")["community"] == "ISS-GL-0003"
    assert max(r["_step"] for r in graph_case("reach_up_deepest")["rows"]) == 9


def test_rng08_a_restriction_leaves_the_query_time_answers_without_the_entity():
    """Plan entry 48: with Cobalt Semiconductors Inc restricted (its expansion by
    defining_relations: the issuer and its instrument, sent as $deny), reach, paths, communities
    and neighbour similarity answer without it; the embedding answer is withheld by the query API
    (409 derived_withheld, not here)."""
    deny = expected()["graph"]["deny_case"]
    assert deny == ["ISS-GL-0003", "INS-GL-0003"]
    assert [r["reached"] for r in graph_case("reach_up_0042", deny=deny)["rows"]] == ["ISS-GL-0006"]
    assert graph_case("paths_0005_0042", deny=deny)["paths"] == []
    c = graph_case("community_planted", deny=deny)
    assert c["members"] == ["ISS-GL-0006", "ISS-GL-0042"] and c["community"] == "ISS-GL-0006"
    assert graph_case("neighbours_0042", deny=deny)["rows"] == []
    for case in expected()["graph"]["cases"]:
        if case["deny"]:
            text = repr({k: v for k, v in case.items() if k not in ("deny", "parameters")})
            assert "ISS-GL-0003" not in text, case["case"]


def test_rng09_the_embedding_question():
    """Its two peers come first (recorded on GDS by tests/parity/research/run_l2.sh, agents/research/TESTPLAN.md);
    no other value is fixed."""
    [q] = [e for e in questions() if e["id"] == "research-q22"]
    assert q["expect"]["operation"] == "issuer_similar_by_embedding"
    assert q["expect"]["parameters"] == {"node": "ISS-GL-0001"}
    assert [f["values"]["similar"] for f in q["expect"]["facts"]] == ["ISS-GL-0002", "ISS-GL-0005"]
    assert q["expect"]["fact_count"] == 10
