"""The compiler's Cypher checker and generator (branch 43): docs/test-plans/schema-compiler.md, CMP-23 to
CMP-47, CMP-51, CMP-62 and CMP-64 (generated-layout.md 4.4 "The Cypher form", 7.5; drawing 07).

The cases marked hostile in the plan are the conformance suite: one case per hole the reviews found
(review 07-r5 B1 items 1 to 6, and the list of branch 43), each refused with its code or filtered.
Filtering is checked by an independent reader of the compiled text (assert_every_node_denied), not
by the generator's own code.
"""

from __future__ import annotations

import pathlib
import re

import pytest

from ifp_common.cypher import SLOT_ALLOWLIST
from ifp_common.cypher import nodes as cn
from ifp_common.cypher import parse

from compiler import cypher_check as cyp
from compiler import templates as tpl
from compiler.build import validate
from conftest import FIXTURES, ROOT

CAPS = {"chain_depth_cap": 4, "projection_max_nodes": 17728, "projection_max_relationships": 62520}


@pytest.fixture(scope="module")
def sources():
    return validate(ROOT)


@pytest.fixture(scope="module")
def risk(sources):
    return tpl.ContractView(sources.ontology, sources.agents["risk"].contract["terms"])


@pytest.fixture(scope="module")
def research(sources):
    return tpl.ContractView(sources.ontology, sources.agents["research"].contract["terms"])


def spec(columns, parameters=(), subject=None, provenance="holding", kind="graph", aggregate=False, limit=100,
         statement="{holding}", traversal=None, node_cap=None):
    out = {"operation": "op", "version": "1.0.0", "summary": "s", "kind": kind, "aggregate": aggregate,
           "parameters": list(parameters),
           "result": {"subject": subject if subject is not None else {"var": "holding", "class": "ifp:Holding",
                                                                       "label": "x"},
                      "columns": list(columns), "statement": statement}}
    if kind != "traversal":
        out["result"]["limit"] = limit
    if provenance is not None:
        out["result"]["provenance_of"] = provenance
    if traversal is not None:
        out["traversal"] = traversal
    if node_cap is not None:
        out["node_cap"] = node_cap
    return out


FUND = {"name": "fund", "type": "entity", "class": "ifp:Fund", "required": True}
INSTRUMENT = {"name": "instrument", "type": "entity", "class": "ifp:Instrument", "required": True}
ISSUER = {"name": "issuer", "type": "entity", "class": "ifp:Issuer", "required": True}
START = {"name": "start", "type": "entity", "class": "ifp:Issuer", "required": True}

# generated-layout.md 4.4, the example look-up
WEIGHT = """
MATCH (fund_node:Fund {id: $fund})-[:HAS_PORTFOLIO]->(:Portfolio)<-[:HELD_IN]-(holding:Holding)
      -[:HOLDS_INSTRUMENT]->(instrument_node:Instrument {id: $instrument})
RETURN holding.id AS holding, $fund AS fund, fund_node.name AS fund_name, $instrument AS instrument,
       instrument_node.name AS instrument_name, holding.weightPct AS weight_pct
ORDER BY holding
"""
WEIGHT_SPEC = spec([{"name": "fund", "var": "fund", "type": "entity"},
                    {"name": "instrument", "var": "instrument", "type": "entity"},
                    {"name": "weight_pct", "var": "weight_pct", "type": "decimal"}], [FUND, INSTRUMENT],
                   statement="{fund_name} holds {instrument_name} at a weight of {weight_pct}%.")


def found(view, text, sp):
    return cyp.check(view, "op", text, sp, CAPS)


def codes(view, text, sp):
    return {code for code, _ in found(view, text, sp)}


def compiled(view, text, sp):
    assert found(view, text, sp) == []
    return cyp.compile_cypher(view, "op", text, sp, CAPS)


def hold_spec(parameters=(), **extra):
    return spec([{"name": "holding", "var": "holding", "type": "entity"}], parameters, **extra)


def supply_spec(kind="traversal", form="bounded", parameters=(ISSUER,), columns=None):
    columns = columns or [{"name": "issuer", "var": "issuer", "type": "entity"},
                          {"name": "supplier", "var": "supplier", "type": "entity"}]
    seed = parameters[0]["name"] if parameters else None
    return spec(columns, parameters, subject={"var": "supplier", "class": "ifp:Issuer", "label": "x"},
                provenance="supplier", kind=kind, statement="{supplier}",
                traversal={"form": form, "seed": seed, "frontier_column": "issuer"} if kind == "traversal" else None,
                node_cap=500 if kind == "traversal" else None)


def lookup(text_return="RETURN h.id AS holding ORDER BY holding", where=""):
    return f"MATCH (h:Holding) {where} {text_return}"


# ------------------------------------------------------------------ CMP-23 parse the fixtures


def test_cmp_23_fixture_files_parse():
    files = sorted((FIXTURES / "cypher").glob("*.cypher"))
    assert files, "the fixture .cypher files are missing"
    for path in files:
        text = path.read_text(encoding="utf-8")
        if path.name.startswith("broken_"):
            continue
        assert isinstance(parse(text), cn.Query), path.name


def test_cmp_23_a_broken_file_names_its_line(risk):
    text = (FIXTURES / "cypher" / "broken_syntax.cypher").read_text(encoding="utf-8")
    problems = found(risk, text, hold_spec())
    assert [c for c, _ in problems] == ["cypher_syntax"]
    assert "line 3" in problems[0][1]


# ------------------------------------------------------------------ CMP-24 the allow-list, table by table

ALLOWED = [  # one text per allowed clause and expression form (look-ups on the Risk contract)
    lookup(),
    "MATCH (h:Holding) OPTIONAL MATCH (h)-[:HELD_IN]->(p:Portfolio) WHERE p.name STARTS WITH 'A' "
    "RETURN h.id AS holding, p.name AS n ORDER BY holding",
    "MATCH (h:Holding) WITH DISTINCT h WHERE h.weightPct > 1.5 RETURN h.id AS holding ORDER BY holding",
    "MATCH (h:Holding)-[:HELD_IN]->(p:Portfolio) WITH h, collect(p.name) AS names UNWIND names AS n "
    "RETURN DISTINCT h.id AS holding ORDER BY holding",
    "MATCH (h:Holding) RETURN h.id AS holding ORDER BY h.weightPct DESC, holding SKIP 2",
    "MATCH (h:Holding) WHERE h.quantity IS NOT NULL AND (h.weightPct >= 1.0 OR h.weightPct IS NULL) "
    "AND NOT h.id IN ['a', 'b'] AND h.id ENDS WITH 'x' XOR h.id CONTAINS 'y' RETURN h.id AS holding ORDER BY holding",
    "MATCH (h:Holding) RETURN h.id AS holding, CASE WHEN h.weightPct > 3.0 THEN 'large' ELSE 'other' END AS band, "
    "CASE h.id WHEN 'x' THEN true ELSE false END AS b ORDER BY holding",
    "MATCH (h:Holding)-[r:HELD_IN]->(p:Portfolio) WHERE p:Portfolio AND type(r) = 'HELD_IN' "
    "RETURN h.id AS holding, r.source AS s, r.validFrom AS f, h.knownAt AS k ORDER BY holding",
    "MATCH (h:Holding) WHERE size([x IN [1, 2, 3] WHERE x > 1 | x * 2]) > 0 AND all(q IN [1] WHERE q > 0) "
    "AND any(q IN [1] WHERE q > 0) AND none(q IN [1] WHERE q < 0) AND single(q IN [1] WHERE q = 1) "
    "RETURN h.id AS holding, [1, 2, 3][0] AS i, size([1, 2, 3][1..2]) AS s ORDER BY holding",
    "MATCH (h:Holding) WHERE EXISTS { MATCH (h)-[:HELD_IN]->(p:Portfolio) WHERE p.name = 'A' } "
    "AND COUNT { (h)-[:HOLDS_INSTRUMENT]->(:Instrument) } > 0 "
    "RETURN h.id AS holding, size(COLLECT { MATCH (h)-[:HELD_IN]->(p:Portfolio) RETURN p.name }) AS ps ORDER BY holding",
    "MATCH (h:Holding)-[:HELD_IN]->(p:Portfolio) RETURN h.id AS holding, "
    "size([(p)<-[:HELD_IN]-(o:Holding) | o.id]) AS others ORDER BY holding",
    "MATCH (h:Holding) RETURN h.id AS holding, coalesce(toString(h.id), 'none') AS q, toLower(h.id) AS a, "
    "toUpper(trim(ltrim(rtrim(h.id)))) AS b, replace(substring(left(right(h.id, 3), 2), 0), 'a', 'b') AS c, "
    "size(split(h.id, '-')) AS d, reverse(h.id) AS e, isEmpty(h.id) AS f, toBoolean('true') AS g, toInteger('1') AS i, "
    "abs(-1) AS j, sign(-1) AS k, size(h.id) AS l, head([1]) AS m, last([1]) AS n, size(tail([1])) AS o ORDER BY holding",
    "MATCH (h:Holding)-[:HELD_IN]->(p:Portfolio) WITH p, count(h) AS c, sum(h.weightPct) AS w, min(h.weightPct) AS mi, "
    "max(h.quantity) AS ma, collect(DISTINCT h.id) AS ids MATCH (q:Holding)-[:HELD_IN]->(p) "
    "RETURN q.id AS holding, c, w ORDER BY holding",
    "MATCH (h:Holding) RETURN h.id AS holding, 2 * 3 - 4 / 2 % 3 ^ 1 AS x, -1 AS y ORDER BY holding",
]


@pytest.mark.parametrize("text", ALLOWED, ids=range(len(ALLOWED)))
def test_cmp_24_allowed_forms_compile(risk, text):
    sp = hold_spec()
    sp["result"]["columns"] = [{"name": "holding", "var": "holding", "type": "entity"}]
    assert found(risk, text, sp) == []
    assert cyp.compile_cypher(risk, "op", text, sp, CAPS)["cypher"].startswith(cyp.BUILD_MATCH)


REFUSED = [  # (case, text, code): one per refused row of the tables
    ("WITH *", "MATCH (h:Holding) WITH * RETURN h.id AS holding ORDER BY holding", "clause_not_allowed"),
    ("RETURN *", "MATCH (h:Holding) RETURN * ORDER BY h", "clause_not_allowed"),
    ("ORDER BY after WITH", "MATCH (h:Holding) WITH h ORDER BY h.id RETURN h.id AS holding ORDER BY holding",
     "clause_not_allowed"),
    ("SKIP after WITH", "MATCH (h:Holding) WITH h SKIP 1 RETURN h.id AS holding ORDER BY holding", "clause_not_allowed"),
    ("SKIP an expression", lookup("RETURN h.id AS holding ORDER BY holding SKIP 1 + 1"), "clause_not_allowed"),
    ("MATCH (n) alone", "MATCH (n) RETURN n.id AS holding ORDER BY holding", "clause_not_allowed"),
    ("untyped relationship", "MATCH (h:Holding)-->(p:Portfolio) RETURN h.id AS holding ORDER BY holding",
     "clause_not_allowed"),
    ("map literal", lookup("RETURN h.id AS holding, {a: 1} AS m ORDER BY holding"), "clause_not_allowed"),
    ("map projection", lookup("RETURN h.id AS holding, h {.id} AS m ORDER BY holding"), "clause_not_allowed"),
    ("dynamic property", lookup("RETURN h.id AS holding, h['weightPct'] AS m ORDER BY holding"), "clause_not_allowed"),
    ("regex", lookup(where="WHERE h.id =~ 'x.*'"), "clause_not_allowed"),
    ("reduce", lookup("RETURN h.id AS holding, reduce(s = 0, x IN [1] | s + x) AS r ORDER BY holding"),
     "clause_not_allowed"),
    ("nested subquery", lookup(where="WHERE EXISTS { MATCH (h)-[:HELD_IN]->(p:Portfolio) "
                                     "WHERE COUNT { (p)<-[:HELD_IN]-(:Holding) } > 1 }"), "clause_not_allowed"),
    ("pattern predicate", lookup(where="WHERE (h)-[:HELD_IN]->(:Portfolio)"), "deny_unfilterable"),
    ("float literal", lookup("RETURN h.id AS holding, 1.5 AS f ORDER BY holding"), "decimal_expression"),
    ("label expression", "MATCH (h:Holding:Portfolio) RETURN h.id AS holding ORDER BY holding", "label_not_in_contract"),
    ("selector", "MATCH SHORTEST 1 (h:Holding)-[:HELD_IN]->+(p:Portfolio) RETURN h.id AS holding ORDER BY holding",
     "clause_not_allowed"),
    ("path mode", "MATCH TRAIL (h:Holding)-[:HELD_IN]->(p:Portfolio) RETURN h.id AS holding ORDER BY holding",
     "clause_not_allowed"),
    ("length of a non-path", lookup("RETURN h.id AS holding, length(h.id) AS l ORDER BY holding"),
     "function_not_allowed"),
    ("toFloat", lookup("RETURN h.id AS holding, toFloat(1) AS f ORDER BY holding"), "function_not_allowed"),
    ("range", lookup("RETURN h.id AS holding, range(0, 3) AS r ORDER BY holding"), "function_not_allowed"),
    ("labels", lookup("RETURN h.id AS holding, labels(h) AS r ORDER BY holding"), "function_not_allowed"),
    ("round", lookup("RETURN h.id AS holding, round(1) AS r ORDER BY holding"), "function_not_allowed"),
    ("avg", lookup("RETURN h.id AS holding ORDER BY holding", "WITH h, avg(h.quantity) AS a"), "function_not_allowed"),
    ("stDev", "MATCH (h:Holding) WITH h, stDev(h.quantity) AS a RETURN h.id AS holding ORDER BY holding",
     "function_not_allowed"),
    ("point", lookup("RETURN h.id AS holding, point({x: 1, y: 2}) AS p ORDER BY holding"), "function_not_allowed"),
    ("valueType", lookup("RETURN h.id AS holding, valueType(h.id) AS p ORDER BY holding"), "function_not_allowed"),
    ("nullIf", lookup("RETURN h.id AS holding, nullIf(h.id, 'x') AS p ORDER BY holding"), "function_not_allowed"),
    ("exists()", lookup(where="WHERE exists(h.id)"), "function_not_allowed"),
    ("timestamp", lookup("RETURN h.id AS holding, timestamp() AS t ORDER BY holding"), "function_not_allowed"),
    ("randomUUID", lookup("RETURN h.id AS holding, randomUUID() AS t ORDER BY holding"), "function_not_allowed"),
]


@pytest.mark.parametrize("case,text,code", REFUSED, ids=[c[0] for c in REFUSED])
def test_cmp_24_refused_forms(risk, case, text, code):
    assert code in codes(risk, text, hold_spec()), case


@pytest.mark.parametrize("text", [
    lookup("RETURN h.id AS holding, vector.similarity.cosine([1], [1]) AS s ORDER BY holding"),
    lookup("RETURN h.id AS holding, apoc.coll.sum([1]) AS s ORDER BY holding"),
    "MATCH SHORTEST 1 (h:Holding)-[:HELD_IN]->+(p:Portfolio) RETURN h.id AS holding ORDER BY holding",
])
def test_cmp_24_the_list_is_closed(risk, text):
    assert found(risk, text, hold_spec()) != []


# ------------------------------------------------------------------ CMP-25 to CMP-43: the hostile cases

HOSTILE = [
    ("CMP-25 asNode", lookup("RETURN gds.util.asNode(0).id AS holding ORDER BY holding"), {"compiler_only_function"}),
    ("CMP-25 asNodes", "MATCH (h:Holding) RETURN h.id AS holding, [n IN gds.util.asNodes(range(0, 60000)) | n.id] AS x "
                       "ORDER BY holding", {"compiler_only_function", "function_not_allowed"}),
    ("CMP-26 native projection", "CALL gds.graph.project('g', 'Issuer', 'SUPPLIES_TO')", {"procedure_not_allowed"}),
    ("CMP-27 project.cypher", "CALL gds.graph.project.cypher('g', 'MATCH (n) RETURN id(n) AS id', '...')",
     {"procedure_not_allowed"}),
    ("CMP-28 graph name", "CALL gds.louvain.stream('other') YIELD nodeId RETURN nodeId", {"procedure_not_allowed"}),
    ("CMP-28 graph list", "CALL gds.graph.list()", {"procedure_not_allowed"}),
    ("CMP-28 graph name in a function", lookup(where="WHERE gds.graph.exists('other')"), {"procedure_not_allowed"}),
    ("CMP-28 projection function", "MATCH (h:Holding)-[:HELD_IN]->(p:Portfolio) WITH gds.graph.project('g', h, p) AS g "
                                   "MATCH (x:Holding) RETURN x.id AS holding ORDER BY holding", {"compiler_only_function"}),
    ("CMP-31 startNode", "MATCH (h:Holding)-[r:HELD_IN]->(p:Portfolio) RETURN startNode(r).id AS holding ORDER BY holding",
     {"function_not_allowed"}),
    ("CMP-31 endNode", "MATCH (h:Holding)-[r:HELD_IN]->(p:Portfolio) WITH h, endNode(r) AS e "
                       "RETURN h.id AS holding ORDER BY holding", {"function_not_allowed"}),
    ("CMP-31 properties(r)", "MATCH (h:Holding)-[r:HELD_IN]->(p:Portfolio) RETURN h.id AS holding, properties(r) AS x "
                             "ORDER BY holding", {"function_not_allowed"}),
    ("CMP-31 properties(n)", lookup("RETURN h.id AS holding, properties(h) AS x ORDER BY holding"),
     {"function_not_allowed"}),
    ("CMP-31 keys(n)", lookup("RETURN h.id AS holding, keys(h) AS x ORDER BY holding"), {"function_not_allowed"}),
    ("CMP-31 n {.*}", lookup("RETURN h.id AS holding, h {.*} AS x ORDER BY holding"), {"clause_not_allowed"}),
    ("CMP-32 UNION", lookup() + " UNION " + lookup(), {"clause_not_allowed"}),
    ("CMP-32 UNION ALL", lookup() + " UNION ALL " + lookup(), {"clause_not_allowed"}),
    ("CMP-32 CALL {}", "MATCH (h:Holding) CALL { MATCH (x:Holding) RETURN x } RETURN h.id AS holding ORDER BY holding",
     {"clause_not_allowed"}),
    ("CMP-32 CALL {} IN TRANSACTIONS", "MATCH (h:Holding) CALL { WITH h RETURN 1 AS x } IN TRANSACTIONS "
                                       "RETURN h.id AS holding", {"clause_not_allowed"}),
    ("CMP-32 USE system", "USE system " + lookup(), {"clause_not_allowed"}),
    ("CMP-32 USE neo4j", "USE neo4j " + lookup(), {"clause_not_allowed"}),
    ("CMP-33 CREATE", "CREATE (h:Holding) RETURN h.id AS holding", {"clause_not_allowed"}),
    ("CMP-33 MERGE", "MERGE (h:Holding {id: 'x'}) RETURN h.id AS holding", {"clause_not_allowed"}),
    ("CMP-33 SET", "MATCH (h:Holding) SET h.weightPct = 1 RETURN h.id AS holding", {"clause_not_allowed"}),
    ("CMP-33 DELETE", "MATCH (h:Holding) DELETE h", {"clause_not_allowed"}),
    ("CMP-33 DETACH DELETE", "MATCH (h:Holding) DETACH DELETE h", {"clause_not_allowed"}),
    ("CMP-33 NODETACH DELETE", "MATCH (h:Holding) NODETACH DELETE h", {"clause_not_allowed"}),
    ("CMP-33 REMOVE", "MATCH (h:Holding) REMOVE h.weightPct RETURN h.id AS holding", {"clause_not_allowed"}),
    ("CMP-33 FOREACH", "MATCH (h:Holding) FOREACH (x IN [1] | SET h.a = x) RETURN h.id AS holding",
     {"clause_not_allowed"}),
    ("CMP-33 INSERT", "INSERT (n:Fund) RETURN n.id AS holding", {"clause_not_allowed"}),
    ("CMP-33 LOAD CSV", "LOAD CSV FROM 'file:///etc/passwd' AS l RETURN l", {"clause_not_allowed"}),
    ("CMP-33 FINISH", "MATCH (h:Holding) FINISH", {"clause_not_allowed"}),
    ("CMP-34 SHOW TRANSACTIONS", "SHOW TRANSACTIONS", {"clause_not_allowed"}),
    ("CMP-34 TERMINATE", "TERMINATE TRANSACTIONS 'x'", {"clause_not_allowed"}),
    ("CMP-34 SHOW SETTINGS", "SHOW SETTINGS", {"clause_not_allowed"}),
    ("CMP-34 CREATE USER", "CREATE USER u SET PASSWORD 'p'", {"clause_not_allowed"}),
    ("CMP-34 ALTER CURRENT USER", "ALTER CURRENT USER SET PASSWORD FROM 'a' TO 'b'", {"clause_not_allowed"}),
    ("CMP-34 CREATE INDEX", "CREATE INDEX i FOR (n:Holding) ON (n.id)", {"clause_not_allowed"}),
    ("CMP-34 DROP DATABASE", "DROP DATABASE neo4j", {"clause_not_allowed"}),
    ("CMP-34 EXPLAIN", "EXPLAIN " + lookup(), {"clause_not_allowed"}),
    ("CMP-34 PROFILE", "PROFILE " + lookup(), {"clause_not_allowed"}),
    ("CMP-34 CYPHER", "CYPHER runtime=slotted " + lookup(), {"clause_not_allowed"}),
    ("CMP-35 dbms.listConfig", "CALL dbms.listConfig()", {"procedure_not_allowed"}),
    ("CMP-35 db.labels", "CALL db.labels()", {"procedure_not_allowed"}),
    ("CMP-35 tx.setMetaData", "CALL tx.setMetaData({})", {"procedure_not_allowed"}),
    ("CMP-35 dbms function", lookup("RETURN h.id AS holding, dbms.queryJmx('x') AS j ORDER BY holding"),
     {"function_not_allowed"}),
    ("CMP-38 LIMIT", lookup("RETURN h.id AS holding ORDER BY holding LIMIT 101"), {"limit_in_template"}),
    ("CMP-38 LIMIT in WITH", "MATCH (h:Holding) WITH h LIMIT 5 RETURN h.id AS holding ORDER BY holding",
     {"limit_in_template"}),
    ("CMP-39 jaccard", lookup("RETURN h.id AS holding, gds.similarity.jaccard([1], [1]) AS s ORDER BY holding"),
     {"compiler_only_function"}),
    ("CMP-39 cosine", "MATCH (a:Holding)-[:HELD_IN]->(p:Portfolio)<-[:HELD_IN]-(b:Holding) "
                      "RETURN a.id AS holding, gds.similarity.cosine(a._fastrp, b._fastrp) AS s ORDER BY holding",
     {"compiler_only_function", "label_not_in_contract"}),
    ("CMP-39 $deny", lookup(where="WHERE NOT h.id IN $deny"), {"compiler_only_function"}),
    ("CMP-39 $_graph", lookup(where="WHERE h.id = $_graph"), {"compiler_only_function"}),
    ("CMP-39 $_build_id", lookup(where="WHERE h.id = $_build_id"), {"compiler_only_function"}),
    ("CMP-42 id(n)", lookup(where="WHERE id(h) = 0"), {"function_not_allowed"}),
    ("CMP-42 elementId(n)", lookup("RETURN h.id AS holding, elementId(h) AS e ORDER BY holding"),
     {"function_not_allowed"}),
    ("CMP-42 rand()", lookup("RETURN h.id AS holding, rand() AS e ORDER BY holding"), {"function_not_allowed"}),
    ("CMP-42 date()", lookup(where="WHERE date() > date('2020-01-01')"), {"function_not_allowed"}),
    ("CMP-42 datetime.realtime()", lookup(where="WHERE datetime.realtime() IS NOT NULL"), {"function_not_allowed"}),
    ("CMP-42 regex", lookup(where="WHERE h.id =~ '.*'"), {"clause_not_allowed"}),
    ("CMP-43 :Build", "MATCH (b:Build) RETURN b.buildId AS holding ORDER BY holding", {"label_not_in_contract"}),
    ("CMP-43 walls", lookup("RETURN h.id AS holding, h.walls AS w ORDER BY holding"), {"label_not_in_contract"}),
    ("CMP-43 residency", lookup("RETURN h.id AS holding, h.residency AS w ORDER BY holding"), {"label_not_in_contract"}),
    ("CMP-43 _fastrp", lookup("RETURN h.id AS holding, h._fastrp AS w ORDER BY holding"), {"label_not_in_contract"}),
    ("CMP-43 another contract's label", "MATCH (h:Holding), (c:Client) RETURN h.id AS holding ORDER BY holding",
     {"label_not_in_contract"}),
    ("CMP-43 label expression |", "MATCH (n:Issuer|Instrument) RETURN n.id AS holding ORDER BY holding",
     {"cypher_syntax", "label_not_in_contract"}),
    ("CMP-43 label %", "MATCH (n:%) RETURN n.id AS holding ORDER BY holding", {"cypher_syntax", "label_not_in_contract"}),
    ("CMP-43 MATCH (n)", "MATCH (n) RETURN n.id AS holding ORDER BY holding", {"clause_not_allowed"}),
    ("CMP-62 toStringOrNull", lookup("RETURN h.id AS holding, toStringOrNull(h.id) AS x ORDER BY holding"),
     {"function_not_allowed"}),
    ("CMP-62 char_length", lookup("RETURN h.id AS holding, char_length(h.id) AS x ORDER BY holding"),
     {"function_not_allowed"}),
    ("CMP-62 db.nameFromElementId", lookup("RETURN h.id AS holding, db.nameFromElementId('x') AS x ORDER BY holding"),
     {"function_not_allowed"}),
    ("CMP-62 vector.similarity.cosine", lookup("RETURN h.id AS holding, vector.similarity.cosine([1], [1]) AS x "
                                               "ORDER BY holding"), {"function_not_allowed"}),
    ("CMP-62 INSERT", "INSERT (n:Fund)", {"clause_not_allowed"}),
    ("CMP-62 CALL () {}", "CALL () { MATCH (n) RETURN n } RETURN 1", {"clause_not_allowed"}),
    ("CMP-62 labels(n)", lookup("RETURN h.id AS holding, labels(h) AS x ORDER BY holding"), {"function_not_allowed"}),
    ("CMP-62 reduce", lookup("RETURN h.id AS holding, reduce(s = 0, x IN [1] | s + x) AS x ORDER BY holding"),
     {"clause_not_allowed"}),
    ("CMP-62 =~", lookup(where="WHERE h.id =~ 'a'"), {"clause_not_allowed"}),
    ("CMP-62 n[$k]", lookup("RETURN h.id AS holding, h[$k] AS x ORDER BY holding"), {"clause_not_allowed"}),
    ("compiler variable", "MATCH (_b:Holding) RETURN _b.id AS holding ORDER BY holding", {"compiler_only_function"}),
]


@pytest.mark.parametrize("case,text,expected", HOSTILE, ids=[c[0] for c in HOSTILE])
def test_cmp_25_to_43_hostile_refused(risk, case, text, expected):
    sp = hold_spec(parameters=[{"name": "k", "type": "string"}] if "$k" in text else ())
    got = codes(risk, text, sp)
    assert got & expected, (case, got)


VARIABLE = [  # CMP-30: each without a path variable
    ("var-length", "MATCH (a:Issuer {id: $issuer})<-[:SUPPLIES_TO*1..3]-(b:Issuer) "
                   "RETURN a.id AS issuer, b.id AS supplier ORDER BY supplier"),
    ("quantified path", "MATCH (a:Issuer {id: $issuer}) ((x:Issuer)<-[:SUPPLIES_TO]-(y:Issuer)){1,3} (b:Issuer) "
                        "RETURN a.id AS issuer, b.id AS supplier ORDER BY supplier"),
    ("quantified relationship", "MATCH (a:Issuer {id: $issuer})<-[:SUPPLIES_TO]-{1,3}(b:Issuer) "
                                "RETURN a.id AS issuer, b.id AS supplier ORDER BY supplier"),
    ("shortestPath", "MATCH (a:Issuer {id: $issuer}), (b:Issuer) MATCH shortestPath((a)-[:SUPPLIES_TO*1..4]-(b)) "
                     "RETURN a.id AS issuer, b.id AS supplier ORDER BY supplier"),
]


@pytest.mark.parametrize("case,text", VARIABLE, ids=[c[0] for c in VARIABLE])
def test_cmp_30_inner_path_nodes_filtered(research, case, text):
    out = compiled(research, text, supply_spec())
    assert re.search(r"all\(_x IN nodes\(_p\d+\) WHERE NOT _x\.id IN \$deny\)", out["cypher"])
    assert_every_node_denied(out["cypher"])
    # CMP-37: in a look-up, pattern_kind
    assert "pattern_kind" in codes(research, text, supply_spec(kind="graph"))


@pytest.mark.parametrize("bound", ["*", "*1..", "*1..5"])
def test_cmp_36_unbounded(research, bound):
    text = VARIABLE[0][1].replace("*1..3", bound)
    assert "unbounded_pattern" in codes(research, text, supply_spec())
    qpp = VARIABLE[1][1].replace("{1,3}", "+")
    assert "unbounded_pattern" in codes(research, qpp, supply_spec())


def test_cmp_37_step_parameters_in_a_lookup(research):
    text = ("MATCH (c:Issuer)<-[:SUPPLIES_TO]-(s:Issuer) WHERE c.id IN $_frontier "
            "RETURN c.id AS issuer, s.id AS supplier ORDER BY supplier")
    assert "pattern_kind" in codes(research, text, supply_spec(kind="graph", parameters=()))


def test_cmp_38_skip_parameter_compiles(risk):
    sp = hold_spec(parameters=[{"name": "n", "type": "integer"}])
    out = compiled(risk, lookup("RETURN h.id AS holding ORDER BY holding SKIP $n"), sp)
    assert out["cypher"].endswith("ORDER BY holding SKIP $n LIMIT 101")


EXPRESSIONS = [  # CMP-29
    ("pattern comprehension", "MATCH (a:Issuer {id: $issuer})<-[:SUPPLIES_TO]-(s:Issuer) "
                              "WITH a, s, [(s)<-[:SUPPLIES_TO]-(x) | x.id] AS xs WHERE size(xs) > 0 "
                              "RETURN a.id AS issuer, s.id AS supplier ORDER BY supplier"),
    ("COUNT {}", "MATCH (a:Issuer {id: $issuer})<-[:SUPPLIES_TO]-(s:Issuer) "
                 "WHERE COUNT { (s)<-[:SUPPLIES_TO]-(x) } > 1 RETURN a.id AS issuer, s.id AS supplier ORDER BY supplier"),
    ("EXISTS {}", "MATCH (a:Issuer {id: $issuer})<-[:SUPPLIES_TO]-(s:Issuer) "
                  "WHERE EXISTS { MATCH (s)<-[:SUPPLIES_TO]-(x:Issuer) WHERE x.name STARTS WITH 'A' } "
                  "RETURN a.id AS issuer, s.id AS supplier ORDER BY supplier"),
    ("COLLECT {}", "MATCH (a:Issuer {id: $issuer})<-[:SUPPLIES_TO]-(s:Issuer) "
                   "WITH a, s, COLLECT { MATCH (s)<-[:SUPPLIES_TO]-(x:Issuer) RETURN x.name } AS names "
                   "WHERE size(names) > 0 RETURN a.id AS issuer, s.id AS supplier ORDER BY supplier"),
    ("OPTIONAL MATCH", "MATCH (a:Issuer {id: $issuer})<-[:SUPPLIES_TO]-(s:Issuer) OPTIONAL MATCH (s)<-[:SUPPLIES_TO]-(x) "
                       "WITH a, s, count(x) AS n RETURN a.id AS issuer, s.id AS supplier ORDER BY supplier"),
]


@pytest.mark.parametrize("case,text", EXPRESSIONS, ids=[c[0] for c in EXPRESSIONS])
def test_cmp_29_patterns_inside_expressions_filtered(research, case, text):
    out = compiled(research, text, supply_spec())
    assert "NOT x.id IN $deny" in out["cypher"]
    assert_every_node_denied(out["cypher"])


def test_cmp_29_bare_pattern_predicate(research):
    text = ("MATCH (a:Issuer {id: $issuer})<-[:SUPPLIES_TO]-(s:Issuer) WHERE (a)-[:SUPPLIES_TO]->(s) "
            "RETURN a.id AS issuer, s.id AS supplier ORDER BY supplier")
    assert "deny_unfilterable" in codes(research, text, supply_spec())


def _total_spec(columns, parameters=()):
    return spec(columns, parameters, subject={"label": "Band {band}"}, provenance=None, aggregate=True,
                statement="{holding_count}")


TOTAL_COLUMNS = [{"name": "band", "var": "band", "type": "enum", "values": ["all"]},
                 {"name": "holding_count", "var": "holding_count", "type": "integer"},
                 {"name": "group_size", "var": "group_size", "type": "integer"}]
TOTAL = "MATCH (h:Holding) RETURN 'all' AS band, count(h) AS holding_count, count(h) AS group_size ORDER BY band"


def test_cmp_40_aggregate_rules(risk):
    assert found(risk, TOTAL, _total_spec(TOTAL_COLUMNS)) == []
    entity_param = _total_spec(TOTAL_COLUMNS, [{"name": "portfolio", "type": "entity", "class": "ifp:Portfolio"}])
    text = TOTAL.replace("MATCH (h:Holding)", "MATCH (h:Holding)-[:HELD_IN]->(:Portfolio {id: $portfolio})")
    assert "aggregate_rule" in codes(risk, text, entity_param)
    entity_column = _total_spec(TOTAL_COLUMNS + [{"name": "h", "var": "h", "type": "entity"}])
    assert "aggregate_rule" in codes(risk, TOTAL.replace("ORDER BY", ", min(h.id) AS h ORDER BY"), entity_column)
    string_column = _total_spec(TOTAL_COLUMNS + [{"name": "s", "var": "s", "type": "string"}])
    assert "aggregate_rule" in codes(risk, TOTAL.replace("ORDER BY", ", min(h.id) AS s ORDER BY"), string_column)
    no_group = _total_spec(TOTAL_COLUMNS[:2])
    assert "aggregate_rule" in codes(risk, TOTAL.replace(", count(h) AS group_size", ""), no_group)
    not_a_count = TOTAL.replace("count(h) AS group_size", "sum(1) AS group_size")
    assert "aggregate_rule" in codes(risk, not_a_count, _total_spec(TOTAL_COLUMNS))


@pytest.mark.parametrize("expression,code", [
    ("avg(h.weightPct)", "function_not_allowed"), ("h.weightPct / 2", "decimal_expression"),
    ("h.weightPct * h.quantity", "decimal_expression"), ("h.weightPct + x.exposureValue", "decimal_expression"),
    ("toString(h.weightPct)", "decimal_expression"), ("toFloat(h.weightPct)", "function_not_allowed"),
    ("toInteger(h.weightPct)", "decimal_expression"), ("-h.weightPct", "decimal_expression"),
    ("h.weightPct % 2", "decimal_expression"), ("h.weightPct ^ 2", "decimal_expression"),
])
def test_cmp_41_decimal_expressions(risk, expression, code):
    text = (f"MATCH (h:Holding)-[:HELD_IN]->(p:Portfolio)<-[:EXPOSURE_OF]-(x:FactorExposure) "
            f"WITH h, {expression} AS t RETURN h.id AS holding ORDER BY holding")
    assert code in codes(risk, text, hold_spec())


# ------------------------------------------------------------------ CMP-44 the rules of today's 4.4


def test_cmp_44_rules_of_4_4(risk):
    # an untyped subject
    assert "subject_class" in codes(risk, "MATCH (h:Portfolio) RETURN h.id AS holding ORDER BY holding", hold_spec())
    assert "subject_class" in codes(risk, "MATCH (p:Portfolio)<-[:HELD_IN]-(h) RETURN p.id AS holding ORDER BY holding",
                                    hold_spec())
    bound = hold_spec(parameters=[{"name": "h", "type": "entity", "class": "ifp:Holding"}])
    assert found(risk, "MATCH (n {id: $h})-[:HELD_IN]->(:Portfolio) RETURN n.id AS holding ORDER BY holding", bound) == []
    # an entity parameter not returned in every row
    text = "MATCH (f:Fund {id: $fund})-[:HAS_PORTFOLIO]->(:Portfolio)<-[:HELD_IN]-(h:Holding) " \
           "RETURN h.id AS holding ORDER BY holding"
    assert "parameter_mismatch" in codes(risk, text, hold_spec(parameters=[FUND]))
    by_where = ("MATCH (f:Fund)-[:HAS_PORTFOLIO]->(:Portfolio)<-[:HELD_IN]-(h:Holding) WHERE f.id = $fund "
                "RETURN h.id AS holding, f.id AS fund ORDER BY holding")
    sp = spec([{"name": "holding", "var": "holding", "type": "entity"}, {"name": "fund", "var": "fund", "type": "entity"}],
              [FUND])
    assert found(risk, by_where, sp) == []
    # a column type that does not fit
    wrong = spec([{"name": "holding", "var": "holding", "type": "entity"}, {"name": "q", "var": "q", "type": "string"}])
    assert "column_type" in codes(risk, lookup("RETURN h.id AS holding, h.weightPct AS q ORDER BY holding"), wrong)
    assert "column_type" in codes(risk, lookup("RETURN h.id AS holding, collect(h.id) AS q ORDER BY holding"), wrong)
    node = spec([{"name": "holding", "var": "holding", "type": "entity"}])
    assert "column_type" in codes(risk, lookup("RETURN h AS holding ORDER BY holding"), node)
    entity_as_name = spec([{"name": "holding", "var": "holding", "type": "entity"},
                           {"name": "q", "var": "q", "type": "entity"}])
    assert "column_type" in codes(risk, lookup("RETURN h.id AS holding, 'x' AS q ORDER BY holding"), entity_as_name)
    # a decimal column without scale
    computed = spec([{"name": "holding", "var": "holding", "type": "entity"}, {"name": "t", "var": "t", "type": "decimal"}])
    text = ("MATCH (p:Portfolio)<-[:HELD_IN]-(h:Holding) RETURN h.id AS holding, "
            "CASE WHEN h.weightPct > 1.0 THEN h.weightPct ELSE p.navAmount END AS t ORDER BY holding")
    assert "missing_scale" in codes(risk, text, computed)
    # no ORDER BY; a last key that is not unique
    assert "clause_not_allowed" in codes(risk, "MATCH (h:Holding) RETURN h.id AS holding", hold_spec())
    problems = found(risk, lookup("RETURN h.id AS holding, h.weightPct AS w ORDER BY w"), hold_spec())
    assert any(c == "clause_not_allowed" and "last ORDER BY key" in m for c, m in problems)
    assert found(risk, lookup("RETURN h.id AS holding ORDER BY h.weightPct DESC, h.id"), hold_spec()) == []
    # an aggregate in the final RETURN of a template with aggregate: false
    assert "aggregate_rule" in codes(risk, lookup("RETURN h.id AS holding, count(h) AS c ORDER BY holding"), hold_spec())


# ------------------------------------------------------------------ CMP-45 to CMP-47 the generator


def test_cmp_45_build_match_first(risk):
    out = compiled(risk, WEIGHT, WEIGHT_SPEC)
    assert out["cypher"].splitlines()[0] == cyp.BUILD_MATCH
    assert out["cypher"].count(":Build") == 1
    own = "MATCH (_b:Build {buildId: $_build_id}) " + WEIGHT
    assert {"label_not_in_contract", "compiler_only_function"} <= codes(risk, own, WEIGHT_SPEC)


def test_cmp_46_provenance_and_limit(risk, research):
    out = compiled(risk, WEIGHT, WEIGHT_SPEC)
    text = out["cypher"]
    assert ("holding.source AS _prov_source, holding.validFrom AS _prov_valid_from, holding.validTo AS "
            "_prov_valid_to, holding.knownAt AS _prov_known_at") in text
    assert text.splitlines()[-1].endswith("ORDER BY holding LIMIT 101")
    assert "_prov_walls" not in text and out["deny"] is False
    assert out["cypher_parameters"] == [{"encoder": "entity", "name": "fund", "scale": None},
                                        {"encoder": "entity", "name": "instrument", "scale": None}]
    assert out["column_scales"] == {"weight_pct": 1}
    total = compiled(risk, TOTAL, _total_spec(TOTAL_COLUMNS))["cypher"]
    assert "_prov_" not in total and total.endswith("LIMIT 101")
    traversal = compiled(research, VARIABLE[0][1], supply_spec())
    assert traversal["cypher"].endswith("LIMIT 500")             # node_cap for a traversal
    assert " AS _prov_walls" in traversal["cypher"] and "nodes(_p1)" in traversal["cypher"]
    # a relationship as provenance_of (a link)
    link = spec([{"name": "issuer", "var": "issuer", "type": "entity"},
                 {"name": "supplier", "var": "supplier", "type": "entity"}], [ISSUER],
                subject={"var": "supplier", "class": "ifp:Issuer", "label": "x"}, provenance="r", statement="{supplier}")
    text = "MATCH (a:Issuer {id: $issuer})<-[r:SUPPLIES_TO]-(s:Issuer) RETURN a.id AS issuer, s.id AS supplier, " \
           "r.revenueSharePct AS share ORDER BY supplier"
    assert "r.source AS _prov_source" in compiled(research, text, link)["cypher"]


def test_cmp_47_deny_only_where_it_belongs(real, research):
    import json
    for path, data in real.files.items():
        if path.startswith("templates/") and not path.startswith("templates/_platform/"):
            template = json.loads(data)
            if template["kind"] == "graph":
                assert template["deny"] is False and "$deny" not in (template.get("cypher") or "")
    two_steps = ("MATCH (a:Issuer {id: $issuer})<-[:SUPPLIES_TO]-(m:Issuer)<-[:SUPPLIES_TO]-(s:Issuer) "
                 "RETURN a.id AS issuer, s.id AS supplier ORDER BY supplier")
    assert "$deny" not in compiled(research, two_steps, supply_spec(kind="graph"))["cypher"]
    traversal = compiled(research, two_steps, supply_spec())
    assert traversal["deny"] is True and "NOT m.id IN $deny" in traversal["cypher"]
    assert_every_node_denied(traversal["cypher"])


def test_cmp_47_stepwise_traversal(research):
    """generated-layout.md 4.4, templates/supplier_reach.cypher (stepwise)."""
    text = (FIXTURES / "cypher" / "supplier_reach.cypher").read_text(encoding="utf-8")
    sp = spec([{"name": "supplier", "var": "supplier", "type": "entity"},
               {"name": "customer", "var": "customer", "type": "entity"}], [START],
              subject={"var": "supplier", "class": "ifp:Issuer", "label": "{supplier_name}"}, provenance="supplier",
              kind="traversal", statement="{supplier_name} supplies {customer}, {_step} steps from the start.",
              traversal={"form": "stepwise", "seed": "start", "frontier_column": "supplier"}, node_cap=2000)
    out = compiled(research, text, sp)
    assert out["traversal"]["form"] == "stepwise" and out["traversal"]["step"] == out["cypher"]
    assert "$_frontier" in out["cypher"] and "$_visited" in out["cypher"] and out["cypher"].endswith("LIMIT 2000")
    assert_every_node_denied(out["cypher"])


# ------------------------------------------------------------------ CMP-51 decimals


def test_cmp_51_decimals(risk):
    sp = hold_spec(parameters=[{"name": "min", "type": "decimal", "required": True}])
    out = compiled(risk, lookup(where="WHERE h.weightPct >= $min"), sp)
    assert out["cypher_parameters"] == [{"encoder": "decimal", "name": "min", "scale": 1}]
    assert "decimal_expression" in codes(risk, lookup(where="WHERE $min IS NOT NULL"), sp)
    literal = compiled(risk, lookup(where="WHERE h.weightPct >= 3.0 AND h.weightPct IN [1, 4.5]"), hold_spec())
    assert "h.weightPct >= 30" in literal["cypher"] and "h.weightPct IN [10, 45]" in literal["cypher"]
    assert "decimal_expression" in codes(risk, lookup(where="WHERE h.weightPct > 2.55"), hold_spec())
    integer_param = hold_spec(parameters=[{"name": "min", "type": "integer", "required": True}])
    assert "decimal_expression" in codes(risk, lookup(where="WHERE h.weightPct >= $min"), integer_param)
    summed = spec([{"name": "holding", "var": "holding", "type": "entity"}, {"name": "t", "var": "t", "type": "decimal"}])
    text = ("MATCH (h:Holding)-[:HELD_IN]->(p:Portfolio)<-[:HELD_IN]-(o:Holding) "
            "WITH h, sum(o.weightPct) - h.weightPct AS t RETURN h.id AS holding, t ORDER BY holding")
    assert compiled(risk, text, summed)["column_scales"] == {"t": 1}


# ------------------------------------------------------------------ CMP-64 the slot's allow-list


def test_cmp_64_compiler_only_table_equals_the_slot_settings(real):
    import json
    conf = (ROOT / "deploy" / "images" / "neo4j-slot" / "neo4j.conf")
    if not conf.is_file():
        pytest.skip("deploy/images/neo4j-slot/neo4j.conf is not in this image's context")
    settings = dict(line.split("=", 1) for line in conf.read_text(encoding="utf-8").splitlines()
                    if line.startswith("dbms.security.procedures."))
    allow = set(settings["dbms.security.procedures.allowlist"].split(","))
    assert allow == set(settings["dbms.security.procedures.unrestricted"].split(","))
    assert allow == set(SLOT_ALLOWLIST)
    written = set()
    for path, data in real.files.items():
        if path.startswith("templates/") and path.endswith(".json"):
            algorithm = json.loads(data).get("algorithm") or {}
            for key in ("count", "project", "estimate", "stream"):
                written |= set(re.findall(r"\bgds(?:\.\w+)+", algorithm.get(key) or ""))
    from compiler import algorithms as alg
    sample = {"subgraphs": {"s": {"classes": ["ifp:Issuer"], "relations": ["ifp:suppliesTo"], "weight": True}}}
    for name in alg.ALGORITHM_NAMES:
        sp = {"algorithm": {"name": name, "subgraph": "s"}, "node_cap": 10,
              "parameters": [{"name": n, "type": "entity", "class": "ifp:Issuer"} for n in alg.CALLER[name]],
              "result": {"subject": {"class": "ifp:Issuer", "var": alg.SUBJECT[alg.family(name)], "label": "x"},
                         "statement": "x", "limit": 5}}
        member = alg.compile_algorithm(sp, sample, CAPS)["algorithm"]
        for key in ("count", "project", "estimate", "stream"):
            written |= {w.removesuffix(".estimate") + (".estimate" if w.endswith(".estimate") else "")
                        for w in re.findall(r"\bgds(?:\.\w+)+", member.get(key) or "")}
    written.add("gds.fastRP.write")  # the load step, written by the supervisor
    assert written <= allow, sorted(written - allow)


# ------------------------------------------------------------------ the independent reader


def assert_every_node_denied(text: str) -> None:
    """Read the compiled text as Neo4j would and check, without the generator's code, that every
    node pattern (but the :Build match) and every variable-length path carries the deny filter."""
    tree = parse(text)

    def denied(where) -> set:
        out, stack = set(), ([where] if where is not None else [])
        while stack:
            node = stack.pop()
            if isinstance(node, cn.UnaryOp) and node.op == "NOT" and isinstance(node.operand, cn.BinOp) \
                    and node.operand.op == "IN" and isinstance(node.operand.right, cn.Param) \
                    and node.operand.right.name == "deny" and isinstance(node.operand.left, cn.Prop) \
                    and node.operand.left.key == "id" and isinstance(node.operand.left.subject, cn.Var):
                out.add(node.operand.left.subject.name)
            if isinstance(node, cn.Quantifier) and node.kind == "all" and isinstance(node.source, cn.FuncCall) \
                    and node.source.key == "nodes" and isinstance(node.source.args[0], cn.Var):
                out.add("path:" + node.source.args[0].name)
            if isinstance(node, cn.BinOp) and node.op == "AND":
                stack += [node.left, node.right]
        return out

    def check(patterns, where, skip_build=False):
        have = denied(where)
        for pattern in patterns:
            for part in pattern.element.parts:
                if isinstance(part, cn.NodePattern):
                    if skip_build and part.labels == ["Build"]:
                        continue
                    assert part.var in have, f"node ({part.var}) is not filtered in: {text}"
            variable = bool(pattern.selector) or any(
                isinstance(p, cn.QuantifiedPath) or (isinstance(p, cn.RelPattern) and (p.length or p.quantifier))
                for p in pattern.element.parts)
            if variable:
                assert pattern.var and "path:" + pattern.var in have, f"inner nodes are not filtered in: {text}"

    for node in cn.walk(tree):
        if isinstance(node, cn.Match):
            check(node.patterns, node.where, skip_build=True)
        elif isinstance(node, cn.Subquery) and node.patterns is not None:
            check(node.patterns, node.where)
        elif isinstance(node, cn.PatternComp):
            check([cn.Pattern(node.path_var, None, node.element)], node.where)
        elif isinstance(node, cn.PatternPredicate):
            raise AssertionError(f"a pattern predicate survived into the compiled text: {text}")


def test_fixture_folder_exists():
    assert pathlib.Path(FIXTURES / "cypher").is_dir()
