"""Algorithm and traversal templates, the label map, the deny expansion, the export plan and a whole
compile (branch 43): docs/test-plans/schema-compiler.md, CMP-48 to CMP-50, CMP-52, CMP-53, CMP-55,
CMP-58 and CMP-59 (generated-layout.md 4.2, 4.4, 7.5, 7.6, 7.9, 7.13).
"""

from __future__ import annotations

import json
import re
import shutil

import pytest
import yaml

from compiler import algorithms as alg
from compiler import cypher_check as cyp
from compiler import graphmap as gm
from compiler import templates as tpl
from compiler.build import committed_files, generate, validate
from conftest import FIXTURES, ROOT, doc, edit_yaml, problems_with, refused

CAPS = {"chain_depth_cap": 4, "projection_max_nodes": 17728, "projection_max_relationships": 62520}
SUPPLY = {"classes": ["ifp:Issuer"], "relations": ["ifp:suppliesTo"], "weight": True, "orientation": "undirected",
          "size_rule": {"max_nodes": 5000, "max_relationships": 20000}}
CONTRACT = {"subgraphs": {"supply_chain": SUPPLY,
                          "unweighted": {"classes": ["ifp:Issuer"], "relations": ["ifp:suppliesTo"]}}}
SUBJECT = {"louvain": "member", "leiden": "member", "wcc": "member", "bfs": "node", "dijkstra": "node",
           "yens": "node", "jaccard": "similar", "cosine": "similar"}


@pytest.fixture(scope="module")
def research():
    sources = validate(ROOT)
    return tpl.ContractView(sources.ontology, sources.agents["research"].contract["terms"])


def algo(name, settings=None, subgraph="supply_chain", node_cap=1000, columns=None):
    var = SUBJECT[name]
    out = {"operation": "op", "version": "1.0.0", "kind": "algorithm", "summary": "s", "aggregate": False,
           "parameters": [{"name": n, "type": "entity", "class": "ifp:Issuer", "required": True}
                          for n in alg.CALLER[name]],
           "algorithm": {"name": name, "subgraph": subgraph, "parameters": settings or {}},
           "node_cap": node_cap,
           "result": {"subject": {"var": var, "class": "ifp:Issuer", "label": "{" + var + "_name}"},
                      "statement": "{" + var + "}", "limit": 50}}
    if columns is not None:
        out["result"]["columns"] = columns
    return out


# ------------------------------------------------------------------ CMP-48 one fixture per algorithm


@pytest.mark.parametrize("name", alg.ALGORITHM_NAMES)
def test_cmp_48_each_algorithm_compiles(research, name):
    sp = algo(name)
    assert alg.check(research, "op", sp, CONTRACT, CAPS) == []
    out = alg.compile_algorithm(sp, CONTRACT, CAPS, research)
    member = out["algorithm"]
    assert member["concurrency"] == 1 and member["random_seed"] == alg.SEED and member["name"] == name
    stream = member["stream"]
    assert stream.startswith(alg.BUILD) and "NOT" in stream and "$deny" in stream
    assert " AS _prov_walls" in stream and "_prov_source" in stream
    if name in alg.SIMILARITY:
        # stream-only (CMP-66): the size-rule count, then the stream; no projection, no estimate
        assert member["project"] is None and member["estimate"] is None
        assert "$_graph" not in member["count"] and "$_graph" not in stream and "gds.util.asNode" not in stream
        assert member["count"].startswith(alg.BUILD) and "RETURN nodes, count(r) AS relationships" in member["count"]
        assert "NOT c.id IN $deny" in member["count"] and "NOT s.id IN $deny" in member["count"] \
            and "NOT t.id IN $deny" in member["count"]
        assert f"LIMIT {sp['node_cap']}" in stream                      # candidates within node_cap
        assert f"* {10 ** alg.SCALE}" in stream                           # a score as a scaled integer
    else:
        for step in ("count", "project"):
            assert member[step].startswith(alg.BUILD)
            assert "NOT s.id IN $deny" in member[step] and "NOT t.id IN $deny" in member[step]
        assert "gds.graph.project($_graph, s, t," in member["project"]     # the Cypher-aggregation function
        assert "CALL gds.graph.project" not in member["project"]           # never the native projection
        assert "relationshipProperties: r {.weight}" in member["project"]
        assert "undirectedRelationshipTypes" in member["project"]
        assert ".estimate($_graph," in member["estimate"]
        assert "gds.util.asNode" in stream and "NOT n.id IN $deny" in stream  # deny again after the mapping
        assert "concurrency: 1" in stream
    assert "'" not in re.sub(r"'weight'|\['\*'\]", "", stream)            # no literal value of a parameter


def test_cmp_66_a_similarity_counts_every_candidate_so_node_cap_never_cuts(research):
    """The count covers every candidate the stream may compare (the given node included), so a
    count above node_cap is refused by the supervisor before the stream's LIMIT could cut."""
    for name in alg.SIMILARITY:
        member = alg.compile_algorithm(algo(name), CONTRACT, CAPS, research)["algorithm"]
        count, stream = member["count"], member["stream"]
        candidates = re.search(r"MATCH \(c:(\w+)\) WHERE c <> a AND NOT c\.id IN \$deny( AND c\._fastrp IS NOT NULL)?", stream)
        assert candidates, stream
        assert f"MATCH (c:{candidates.group(1)}) WHERE NOT c.id IN $deny{candidates.group(2) or ''}\n" in count
        assert ("_fastrp" in count) == (name == "cosine")
        assert "WITH count(c) AS nodes" in count and "count(r) * 2" not in count   # nothing projected, each once
        from test_cypher import assert_every_node_denied
        assert_every_node_denied(count)                                    # $deny on every node of the count


def test_cmp_48_settings_as_written(research):
    louvain = alg.compile_algorithm(algo("louvain", {"maxIterations": 5, "maxLevels": 3}), CONTRACT, CAPS, research)
    assert "maxLevels: 3, maxIterations: 5" in louvain["algorithm"]["stream"]
    assert louvain["algorithm"]["max_iterations"] == 5 and louvain["algorithm"]["max_levels"] == 3
    assert "min(n.id) AS community" in louvain["algorithm"]["stream"]       # the canonical id
    leiden = alg.compile_algorithm(algo("leiden"), CONTRACT, CAPS, research)["algorithm"]
    assert f"randomSeed: {alg.SEED}" in leiden["stream"]
    yens = alg.compile_algorithm(algo("yens", {"k": 2}), CONTRACT, CAPS, research)["algorithm"]
    assert "k: 2" in yens["stream"] and "index + 1 AS path" in yens["stream"]
    cosine = alg.compile_algorithm(algo("cosine"), CONTRACT, CAPS, research)
    assert "_fastrp" in cosine["algorithm"]["stream"]
    assert [c["name"] for c in cosine["columns"]] == ["node", "similar", "score"]
    assert cosine["columns"][2]["scale"] == alg.SCALE


def test_cmp_48_faults(research):
    faults = [algo("yens", {"k": 4}), algo("jaccard", {"k": 11}), algo("louvain", subgraph="nope"),
              algo("dijkstra", subgraph="unweighted")]
    for sp in faults:
        assert "algorithm_rule" in {c for c, _ in alg.check(research, "op", sp, CONTRACT, CAPS)}, sp["algorithm"]


@pytest.mark.parametrize("change,code", [
    (lambda s: s["algorithm"].update(name="pagerank"), "algorithm_rule"),            # no centrality
    (lambda s: s["algorithm"]["parameters"].update(graphName="other"), "algorithm_rule"),
    (lambda s: s["algorithm"]["parameters"].update(maxIterations=21), "algorithm_rule"),
    (lambda s: s["algorithm"].update(cypher="MATCH (n) RETURN n"), "algorithm_rule"),
    (lambda s: s["result"].update(columns=[{"name": "secret", "var": "secret", "type": "string"}]), "algorithm_rule"),
    (lambda s: s.update(aggregate=True), "aggregate_rule"),
    (lambda s: s["parameters"].append({"name": "x", "type": "entity", "class": "ifp:Issuer"}), "parameter_mismatch"),
    (lambda s: s["result"]["subject"].update(var="community"), "subject_class"),
    (lambda s: s["result"].update(statement="{other}"), "parameter_mismatch"),
    (lambda s: s.pop("node_cap"), "algorithm_rule"),
])
def test_cmp_48_algorithm_rules(research, change, code):
    sp = algo("louvain")
    change(sp)
    assert code in {c for c, _ in alg.check(research, "op", sp, CONTRACT, CAPS)}


def test_cmp_48_team_columns_are_a_subset(research):
    sp = algo("louvain", columns=[{"name": "member", "var": "member", "type": "entity"},
                                  {"name": "community", "var": "community", "type": "entity"}])
    assert alg.check(research, "op", sp, CONTRACT, CAPS) == []
    assert [c["name"] for c in alg.compile_algorithm(sp, CONTRACT, CAPS)["columns"]] == ["member", "community"]


# ------------------------------------------------------------------ CMP-49 the size rule


def test_cmp_49_size_rule(research):
    projection = {"edges": [{"relation": "ifp:suppliesTo", "weight": {"kind": "constant", "value": "1.0"}}]}
    above = {"subgraphs": {"s": dict(SUPPLY, size_rule={"max_nodes": 17729})}}
    assert "algorithm_rule" in {c for c, _ in alg.check_subgraphs(research, above, projection, CAPS)}
    without = {"subgraphs": {"s": {"classes": ["ifp:Issuer"], "relations": ["ifp:suppliesTo"]}}}
    assert alg.check_subgraphs(research, without, projection, CAPS) == []
    assert alg.size_rule(without["subgraphs"]["s"], CAPS) == {"max_nodes": 17728, "max_relationships": 62520}
    assert alg.size_rule(without["subgraphs"]["s"], {}) == {"max_nodes": 17728, "max_relationships": 62520}
    assert "algorithm_rule" in {c for c, _ in alg.check(research, "op", algo("wcc", node_cap=17729), CONTRACT, CAPS)}
    count = alg.compile_algorithm(algo("wcc"), CONTRACT, CAPS)["algorithm"]["count"]
    assert "count(r) * 2 AS relationships" in count                       # undirected: what the projection holds
    for bad in (dict(SUPPLY, classes=["ifp:Holding"]), dict(SUPPLY, orientation="sideways"),
                dict(SUPPLY, weight="yes"), dict(SUPPLY, query="MATCH (n) RETURN n")):
        found = {c for c, _ in alg.check_subgraphs(research, {"subgraphs": {"s": bad}}, projection, CAPS)}
        assert found & {"algorithm_rule", "term_outside_contract"}, bad
    unweighted = {"edges": [{"relation": "ifp:suppliesTo"}]}
    assert "algorithm_rule" in {c for c, _ in alg.check_subgraphs(research, {"subgraphs": {"s": SUPPLY}}, unweighted, CAPS)}


# ------------------------------------------------------------------ CMP-50 traversal templates

STEP = (FIXTURES / "cypher" / "supplier_reach.cypher").read_text(encoding="utf-8")


def traversal(form="stepwise", frontier="supplier", node_cap=2000, limit=None):
    out = {"operation": "op", "version": "1.0.0", "kind": "traversal", "summary": "s", "aggregate": False,
           "parameters": [{"name": "start", "type": "entity", "class": "ifp:Issuer", "required": True}],
           "traversal": {"form": form, "seed": "start", "frontier_column": frontier}, "node_cap": node_cap,
           "result": {"subject": {"var": "supplier", "class": "ifp:Issuer", "label": "{supplier_name}"},
                      "columns": [{"name": "supplier", "var": "supplier", "type": "entity"},
                                  {"name": "customer", "var": "customer", "type": "entity"}],
                      "statement": "{supplier_name} supplies {customer}, {_step} steps from the start.",
                      "provenance_of": "supplier"}}
    if limit is not None:
        out["result"]["limit"] = limit
    return out


def test_cmp_50_traversal_rules(research):
    assert cyp.check(research, "op", STEP, traversal(), CAPS) == []
    no_frontier = STEP.replace("customer.id IN $_frontier AND ", "")
    assert "traversal_rule" in {c for c, _ in cyp.check(research, "op", no_frontier, traversal(), CAPS)}
    assert "traversal_rule" in {c for c, _ in cyp.check(research, "op", STEP, traversal(frontier=None), CAPS)}
    assert "traversal_rule" in {c for c, _ in cyp.check(research, "op", STEP, traversal(limit=100), CAPS)}
    bounded = (FIXTURES / "cypher" / "supplier_paths.cypher").read_text(encoding="utf-8")
    sp = traversal(form="bounded")
    sp["parameters"] = [{"name": "issuer", "type": "entity", "class": "ifp:Issuer", "required": True}]
    sp["traversal"] = {"form": "bounded", "seed": "issuer"}
    sp["result"]["columns"] = [{"name": "issuer", "var": "issuer", "type": "entity"},
                               {"name": "supplier", "var": "supplier", "type": "entity"},
                               {"name": "hops", "var": "hops", "type": "integer"}]
    sp["result"]["statement"] = "{supplier} {hops}"
    sp["result"]["subject"]["label"] = "{supplier}"
    assert cyp.check(research, "op", bounded, sp, CAPS) == []
    out = cyp.compile_cypher(research, "op", bounded, sp, CAPS)
    assert out["traversal"] == {"form": "bounded", "frontier_column": None, "seed": "issuer", "step": None}
    assert out["node_cap"] == 2000 and out["cypher"].endswith("LIMIT 2000")


# ------------------------------------------------------------------ CMP-52 the label map


def test_cmp_52_label_map(real):
    labels = doc(real, "graph/label_map.json")
    sources = validate(ROOT)
    onto = sources.ontology
    assert set(labels["classes"]) == {f"ifp:{c}" for c in onto.classes}
    assert set(labels["relations"]) == {f"ifp:{r}" for r in onto.relations}
    for name, item in labels["classes"].items():
        assert item["label"] == name[4:] and item["key"] == "id"
        for prop in item["properties"].values():
            assert (prop["type"] == "decimal") == ("scale" in prop)
    assert labels["classes"]["ifp:Holding"]["properties"]["ifp:weightPct"] == {
        "column": "weight_pct", "property": "weightPct", "scale": 1, "type": "decimal"}
    assert labels["relations"]["ifp:holdsInstrument"]["type"] == "HOLDS_INSTRUMENT"
    assert labels["relations"]["ifp:suppliesTo"]["attributes"]["ifp:revenueSharePct"]["property"] == "revenueSharePct"
    assert labels["tags"] == {"known_at": "knownAt", "residency": "residency", "source": "source",
                              "valid_from": "validFrom", "valid_to": "validTo", "walls": "walls", "weight": "weight"}
    assert labels["build"]["label"] == "Build" and labels["build"]["properties"]["buildId"] == "build_id"
    assert labels["platform_properties"] == {"_fastrp": {"dimension": 256, "type": "float[]"}}
    assert set(labels["not_imported"]) >= {"d_*", "score", "reach_*", "chunk", "tick_slice"}
    assert "ifp:Link" not in labels["classes"] and gm.problems(onto) == []


# ------------------------------------------------------------------ CMP-53 the deny expansion


def test_cmp_53_deny_expansion(root):
    edit_yaml(root / "agents" / "risk" / "contract.yaml", lambda d: d.__setitem__("defining_relations", [
        {"relation": "ifp:holdsInstrument", "deny": "subject"}, {"relation": "ifp:issuedBy", "deny": "subject"}]))
    result = generate(root)
    assert doc(result, "graph/deny/risk.json") == {"contract": "risk", "rounds": 2, "steps": [
        {"deny": "subject", "relation": "ifp:holdsInstrument",
         "sql": "SELECT src_id FROM e_holds_instrument WHERE dst_id = ANY($1::text[])"},
        {"deny": "subject", "relation": "ifp:issuedBy",
         "sql": "SELECT src_id FROM e_issued_by WHERE dst_id = ANY($1::text[])"}]}
    assert doc(generate_without_defining_relations(root, "client"), "graph/deny/client.json") == {
        "contract": "client", "rounds": 0, "steps": []}


def generate_without_defining_relations(root, contract):
    edit_yaml(root / "agents" / contract / "contract.yaml", lambda d: d.pop("defining_relations", None))
    return generate(root)


def test_cmp_53_deny_expansion_rule(root):
    edit_yaml(root / "agents" / "risk" / "contract.yaml", lambda d: d.__setitem__("defining_relations", [
        {"relation": "ifp:suppliesTo", "deny": "subject"}, {"relation": "ifp:issuedBy", "deny": "sideways"}]))
    assert len(problems_with(refused(root), "deny_expansion_rule")) == 2


# ------------------------------------------------------------------ CMP-55 the export plan


def test_cmp_55_export_plan(real):
    plans = sorted(p for p in real.files if p.startswith("builder/") and p.endswith(".export.json"))
    assert plans == [f"builder/{a}.export.json" for a in ("client", "ops", "research", "risk", "trading")]
    label_map = "sha256:" + __import__("hashlib").sha256(real.files["graph/label_map.json"]).hexdigest()
    for path in plans:
        plan = doc(real, path)
        tables = [n["build_table"] for n in plan["nodes"]] + [r["build_table"] for r in plan["relationships"]]
        assert all(t.startswith(("n_", "e_")) for t in tables) and plan["build_node"]["build_table"] == "build_identity"
        assert {"chunk", "manifest", "score", "source_stamp", "tick_slice", "withheld_count"} <= set(plan["not_exported"])
        assert all(n["order_by"] == ["id"] for n in plan["nodes"])
        assert all(r["order_by"] == ["src_id", "dst_id"] for r in plan["relationships"])
        assert plan["import"]["threads"] == 1 and plan["label_map"] == label_map
        assert plan["fastrp"] == {"concurrency": 1, "embedding_dimension": 256, "node_labels": "all",
                                  "property": "_fastrp", "random_seed": 42, "relationship_types": "all"}
        assert len(plan["constraints"]) == len(plan["nodes"])
    risk = doc(real, "builder/risk.export.json")
    holding = next(n for n in risk["nodes"] if n["label"] == "Holding")
    assert {"column": "weight_pct", "header": "weightPct:long", "scale": 1} in holding["columns"]
    assert [c["header"] for c in holding["columns"]][-6:] == ["walls:string[]", "residency", "validFrom:date",
                                                               "validTo:date", "knownAt:datetime", "source"]
    assert holding["columns"][0] == {"column": "id", "header": "id:ID"}
    assert "d_similar_portfolio" in risk["not_exported"] and "reach_portfolio_issuer" in risk["not_exported"]
    rel = risk["relationships"][0]
    assert [c["header"] for c in rel["columns"]][:3] == [":START_ID", ":END_ID", "weight:double"]
    mandate = next(n for n in doc(real, "builder/trading.export.json")["nodes"] if n["label"] == "Mandate")
    assert "objective" not in [c["column"] for c in mandate["columns"]]   # terms.properties narrows it


# ------------------------------------------------------------------ CMP-58 and CMP-59 a whole compile

ALGORITHM = {
    "operation": "t43_issuer_communities", "version": "1.0.0", "kind": "algorithm",
    "summary": "Communities of issuers along supply links.", "aggregate": False, "parameters": [],
    "algorithm": {"name": "louvain", "subgraph": "t43_supply", "parameters": {"maxLevels": 10, "maxIterations": 10}},
    "node_cap": 5000,
    "result": {"subject": {"var": "member", "class": "ifp:Issuer", "label": "{member_name}"},
               "columns": [{"name": "community", "var": "community", "type": "entity"},
                           {"name": "member", "var": "member", "type": "entity"},
                           {"name": "community_size", "var": "community_size", "type": "integer"}],
               "statement": "{member_name} belongs to the community of {community} ({community_size} members).",
               "limit": 500},
}
REACH = {
    "operation": "t43_supplier_reach", "version": "1.0.0", "kind": "traversal",
    "summary": "The suppliers an issuer reaches.", "aggregate": False,
    "parameters": [{"name": "start", "type": "entity", "class": "ifp:Issuer", "required": True}],
    "traversal": {"form": "stepwise", "seed": "start", "frontier_column": "supplier"}, "node_cap": 2000,
    "result": {"subject": {"var": "supplier", "class": "ifp:Issuer", "label": "{supplier_name}"},
               "columns": [{"name": "supplier", "var": "supplier", "type": "entity"},
                           {"name": "customer", "var": "customer", "type": "entity"}],
               "statement": "{supplier_name} supplies {customer}, {_step} steps from the start.",
               "provenance_of": "supplier"},
}


def _add_templates(root):
    shutil.copytree(ROOT / "generated", root / "generated", dirs_exist_ok=True)  # stored SQL is read back
    research = root / "agents" / "research"
    (research / "templates" / "t43_supplier_reach.cypher").write_text(STEP, encoding="utf-8")
    (research / "templates" / "t43_supplier_reach.yaml").write_text(yaml.safe_dump(REACH, sort_keys=False),
                                                                    encoding="utf-8")
    (research / "templates" / "t43_issuer_communities.yaml").write_text(yaml.safe_dump(ALGORITHM, sort_keys=False),
                                                                         encoding="utf-8")

    def contract(d):
        d["operations"] += ["t43_issuer_communities", "t43_supplier_reach"]
        d.setdefault("subgraphs", {})["t43_supply"] = {"classes": ["ifp:Issuer"], "relations": ["ifp:suppliesTo"],
                                                       "orientation": "undirected"}
    edit_yaml(research / "contract.yaml", contract)
    (root / "agents" / "risk" / "templates" / "fund_holding_weight.cypher").write_text(WEIGHT_CYPHER, encoding="utf-8")


WEIGHT_CYPHER = """// generated-layout.md 7.5, the example with both forms
MATCH (fund_node:Fund {id: $fund})-[:HAS_PORTFOLIO]->(:Portfolio)<-[:HELD_IN]-(holding:Holding)
      -[:HOLDS_INSTRUMENT]->(instrument_node:Instrument {id: $instrument})
RETURN holding.id AS holding, $fund AS fund, fund_node.name AS fund_name, $instrument AS instrument,
       instrument_node.name AS instrument_name, holding.weightPct AS weight_pct
ORDER BY holding
"""


def test_cmp_58_two_engines(root, real):
    _add_templates(root)
    result = generate(root)
    only_rq = [doc(result, p) for p in result.files if p.startswith("templates/") and p.endswith(".json")
               and not p.startswith("templates/_platform/") and doc(result, p).get("engines") == ["ontop"]]
    assert all(t["cypher"] is None and t["deny"] is False and t["sparql"] for t in only_rq)
    both = doc(result, "templates/risk/fund_holding_weight.json")
    assert both["engines"] == ["neo4j", "ontop"]
    assert both["sparql"] == doc(real, "templates/risk/fund_holding_weight.json")["sparql"]
    assert both["cypher"].startswith(cyp.BUILD_MATCH) and both["cypher"].endswith("LIMIT 101")
    assert both["cypher_source_sha256"].startswith("sha256:") and both["result"]["columns"][2]["scale"] == 1
    algorithm = doc(result, "templates/research/t43_issuer_communities.json")
    assert algorithm["engines"] == ["neo4j"] and algorithm["cypher"] is None and algorithm["deny"] is True
    assert algorithm["size_rule"] == {"max_nodes": 17728, "max_relationships": 62520}
    assert "sparql" not in algorithm and algorithm["algorithm"]["name"] == "louvain"
    reach = doc(result, "templates/research/t43_supplier_reach.json")
    assert reach["kind"] == "traversal" and reach["traversal"]["form"] == "stepwise" and reach["result"]["limit"] == 2000
    operations = {o["name"]: o for o in doc(result, "contracts/research.json")["operations"]}
    assert operations["t43_issuer_communities"]["kind"] == "algorithm"
    assert operations["t43_issuer_communities"]["engines"] == ["neo4j"]
    assert operations["issuer_profile"]["kind"] == "graph" and "ontop" in operations["issuer_profile"]["engines"]
    assert generate(root).files == result.files                            # regenerating changes nothing


def test_cmp_58_refusal_names_the_cypher_file(root):
    _add_templates(root)
    path = root / "agents" / "research" / "templates" / "t43_supplier_reach.cypher"
    path.write_text(STEP.replace("RETURN DISTINCT", "CALL db.labels() RETURN DISTINCT"), encoding="utf-8")
    problem = problems_with(refused(root), "procedure_not_allowed")[0]
    assert problem.source == "agents/research/templates/t43_supplier_reach.cypher"


def test_cmp_59_regenerate_branch_43(real):
    """Every sparql member and every file under ontop/ is byte-identical to the committed release (until
    branch 54); the Neo4j members are the only additions; the release has the part graph."""
    committed = committed_files(ROOT / "generated")
    for path, data in real.files.items():
        if path.startswith("ontop/"):
            assert committed.get(path) == data, path
        if path.startswith("templates/") and path in committed and not path.startswith("templates/_platform/"):
            now, before = json.loads(data), json.loads(committed[path])
            assert now.get("sparql") == before.get("sparql"), path
            assert {"engines", "cypher", "deny", "node_cap", "size_rule", "traversal", "algorithm"} <= set(now), path
    parts = json.loads(real.files["release.json"])["parts"]
    assert set(parts) == {"checks", "contracts", "graph", "mappings", "ontology", "policy", "record_migrations",
                          "templates"}


# ------------------------------------------------------------------ CMP-65 neighbour lists, each neighbour once


def test_cmp_65_jaccard_neighbour_lists_are_distinct(research):
    """Peer links are stored in both directions and supply pairs can be mutual: a neighbour reached by
    two relationships is still one neighbour, so the score is shared neighbours over the neighbours
    either has (research-q21: 0.333, not 0.200 or 0.250). L2 half: compiler/l2/cypher/tests."""
    from ifp_common.cypher import nodes as cn
    from ifp_common.cypher import parse
    from test_cypher import assert_every_node_denied

    contract = {"subgraphs": {"issuer_network": {"classes": ["ifp:Issuer"],
                                                 "relations": ["ifp:peerOf", "ifp:suppliesTo"]}}}
    sp = algo("jaccard", subgraph="issuer_network")
    assert alg.check(research, "op", sp, contract, CAPS) == []
    stream = alg.compile_algorithm(sp, contract, CAPS, research)["algorithm"]["stream"]
    tree = parse(stream)
    lists = [node for node in cn.walk(tree) if isinstance(node, cn.Subquery) and node.kind == "COLLECT"]
    assert len(lists) == 2
    for found in lists:
        last = found.query.clauses[-1]
        assert isinstance(last, cn.Return) and last.distinct                      # each neighbour once
        assert found.query.clauses[0].patterns[0].element.parts[1].types == ["PEER_OF", "SUPPLIES_TO"]
    assert not any(isinstance(node, cn.PatternComp) for node in cn.walk(tree))    # no per-relationship list
    assert_every_node_denied(stream)
    # the other compiled forms build no neighbour list that could repeat a node
    for name in ("cosine", "louvain", "bfs", "dijkstra", "yens"):
        member = alg.compile_algorithm(algo(name), CONTRACT, CAPS, research)["algorithm"]
        assert "[(" not in member["stream"], name
