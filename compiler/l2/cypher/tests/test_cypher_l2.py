"""The compiler's Cypher L2 cases (branch 43; docs/test-plans/schema-compiler.md).

CMP-54  the deny expansion of the Risk fixture (holding by instrument, instrument by issuer), run as
        the query API will run it (the steps in order, `rounds` times, each with every id found so
        far) on a fixture build schema: the restricted issuer ISS-GL-0042 expands to its instrument
        and every holding in that instrument, and nothing else.
CMP-63  an OPTIONAL MATCH traversal step whose neighbour is in $deny: the denied neighbour comes back
        null, never its id.
CMP-65  the neighbour lists of the compiled jaccard text keep each neighbour once, with a peer pair
        stored in both directions and a mutual supply pair (the score is 1/3, not 0.200 or 0.250).
And: every compiled team-Cypher text of the L1 conformance fixtures is accepted by Neo4j 5.26's own
parser (EXPLAIN), with the parameters the supervisor binds.
"""

from __future__ import annotations

import os
import pathlib

import httpx
import psycopg
import pytest

from compiler import algorithms as alg
from compiler import cypher_check as cyp
from compiler import graphmap as gm
from compiler import templates as tpl
from compiler.build import validate

ROOT = pathlib.Path(os.environ.get("IFP_REPO_ROOT", "/src"))
NEO4J = os.environ["NEO4J_URL"]
AUTH = ("neo4j", os.environ["NEO4J_PASSWORD"])
CAPS = {"chain_depth_cap": 4, "projection_max_nodes": 17728, "projection_max_relationships": 62520}
PLATFORM = {"_build_id": "b_" + "43" * 16, "_projection": "research", "_wall_scope": "eu-public", "_region": "EU"}


@pytest.fixture(scope="module")
def sources():
    return validate(ROOT)


def run(statement: str, parameters: dict | None = None) -> list:
    answer = httpx.post(f"{NEO4J}/db/neo4j/tx/commit", auth=AUTH, timeout=60,
                        json={"statements": [{"statement": statement, "parameters": parameters or {}}]}).json()
    assert not answer["errors"], (answer["errors"], statement)
    return [row["row"] for row in answer["results"][0]["data"]]


# ------------------------------------------------------------------ CMP-54 the deny expansion


def test_cmp_54_deny_expansion_on_a_build_schema():
    plan = gm.deny_expansion("risk", {"defining_relations": [
        {"relation": "ifp:holdsInstrument", "deny": "subject"}, {"relation": "ifp:issuedBy", "deny": "subject"}]})
    assert plan["rounds"] == 2
    # the platform's PostgreSQL image (role record): the owner role of its database makes the fixture schema
    with psycopg.connect(host=os.environ["STAGING_DB_HOST"], dbname="record", user="record_owner",
                         password=os.environ["IFP_PW_RECORD_OWNER"], autocommit=True) as db:
        db.execute("DROP SCHEMA IF EXISTS b_t43 CASCADE")
        db.execute("CREATE SCHEMA b_t43")
        db.execute("SET search_path = b_t43")
        db.execute("CREATE TABLE e_holds_instrument (src_id text, dst_id text, PRIMARY KEY (src_id, dst_id))")
        db.execute("CREATE TABLE e_issued_by (src_id text, dst_id text, PRIMARY KEY (src_id, dst_id))")
        db.execute("INSERT INTO e_issued_by VALUES ('INS-GL-0001', 'ISS-GL-0042'), ('INS-GL-0002', 'ISS-GL-0001')")
        db.execute("INSERT INTO e_holds_instrument VALUES ('HLD-1', 'INS-GL-0001'), ('HLD-2', 'INS-GL-0001'), "
                   "('HLD-3', 'INS-GL-0002')")
        found = {"ISS-GL-0042"}
        for _ in range(plan["rounds"]):
            before = set(found)
            for step in plan["steps"]:
                array = "{" + ",".join(f'"{i}"' for i in sorted(found)) + "}"
                result = db.pgconn.exec_params(step["sql"].encode(), [array.encode()])
                found |= {result.get_value(r, 0).decode() for r in range(result.ntuples)}
            if found == before:
                break
        db.execute("DROP SCHEMA b_t43 CASCADE")
    assert found == {"ISS-GL-0042", "INS-GL-0001", "HLD-1", "HLD-2"}


# ------------------------------------------------------------------ CMP-63 OPTIONAL MATCH and $deny

STEP = """
MATCH (customer:Issuer) WHERE customer.id IN $_frontier
OPTIONAL MATCH (customer)<-[:SUPPLIES_TO]-(supplier:Issuer) WHERE NOT supplier.id IN $_visited
RETURN customer.id AS customer, supplier.id AS supplier, supplier.name AS supplier_name
ORDER BY customer, supplier
"""
STEP_SPEC = {
    "operation": "op", "version": "1.0.0", "kind": "traversal", "summary": "s", "aggregate": False,
    "parameters": [{"name": "start", "type": "entity", "class": "ifp:Issuer", "required": True}],
    "traversal": {"form": "stepwise", "seed": "start", "frontier_column": "supplier"}, "node_cap": 100,
    "result": {"subject": {"var": "supplier", "class": "ifp:Issuer", "label": "{supplier_name}"},
               "columns": [{"name": "customer", "var": "customer", "type": "entity"},
                           {"name": "supplier", "var": "supplier", "type": "entity"}],
               "statement": "{supplier_name} supplies {customer}.", "provenance_of": "supplier"},
}


@pytest.fixture(scope="module")
def graph():
    run("MATCH (n) DETACH DELETE n")
    run("CREATE (:Build {buildId: $_build_id, projection: $_projection, wallScope: $_wall_scope, region: $_region, "
        "asOf: date('2026-12-24'), knownAt: datetime('2026-12-24T18:00:00Z')})", PLATFORM)
    run("""
    CREATE (a:Issuer {id: 'ISS-A', name: 'Alpha', walls: [], source: 'reference.issuers'}),
           (b:Issuer {id: 'ISS-B', name: 'Beta (restricted)', walls: [], source: 'reference.issuers'}),
           (c:Issuer {id: 'ISS-C', name: 'Gamma', walls: [], source: 'reference.issuers'}),
           (d:Issuer {id: 'ISS-D', name: 'Delta', walls: [], source: 'reference.issuers'}),
           (b)-[:SUPPLIES_TO {weight: 1.0, walls: [], source: 'alternative.supply'}]->(a),
           (c)-[:SUPPLIES_TO {weight: 1.0, walls: [], source: 'alternative.supply'}]->(a),
           (b)-[:SUPPLIES_TO {weight: 1.0, walls: [], source: 'alternative.supply'}]->(d)
    """)
    yield
    run("MATCH (n) DETACH DELETE n")


def test_cmp_63_optional_match_neighbour_in_deny(sources, graph):
    view = tpl.ContractView(sources.ontology, sources.agents["research"].contract["terms"])
    assert cyp.check(view, "op", STEP, STEP_SPEC, CAPS) == []
    text = cyp.compile_cypher(view, "op", STEP, STEP_SPEC, CAPS)["cypher"]
    rows = run(text, {**PLATFORM, "_frontier": ["ISS-A", "ISS-D"], "_visited": ["ISS-A", "ISS-D"],
                      "deny": ["ISS-B"]})
    pairs = [(r[0], r[1]) for r in rows]
    assert pairs == [("ISS-A", "ISS-C"), ("ISS-D", None)]                 # the denied neighbour is null
    assert not any("ISS-B" in str(r) for r in rows)
    assert run(text, {**PLATFORM, "_build_id": "b_" + "00" * 16, "_frontier": ["ISS-A"], "_visited": [],
                      "deny": []}) == []                                    # another build: nothing


# ------------------------------------------------------------------ the compiled texts on Neo4j's parser


def _l1_texts(sources):
    import test_cypher as l1
    research = tpl.ContractView(sources.ontology, sources.agents["research"].contract["terms"])
    risk = tpl.ContractView(sources.ontology, sources.agents["risk"].contract["terms"])
    out = [(risk, l1.WEIGHT, l1.WEIGHT_SPEC), (risk, l1.TOTAL, l1._total_spec(l1.TOTAL_COLUMNS))]
    sp = l1.hold_spec()
    out += [(risk, text, sp) for text in l1.ALLOWED]
    out += [(research, text, l1.supply_spec()) for _, text in l1.VARIABLE + l1.EXPRESSIONS]
    return out


def test_compiled_texts_parse_on_neo4j(sources):
    count = 0
    for view, text, sp in _l1_texts(sources):
        if cyp.check(view, "op", text, sp, CAPS):
            continue
        compiled = cyp.compile_cypher(view, "op", text, sp, CAPS)["cypher"]
        parameters = {**PLATFORM, "deny": [], "fund": "x", "instrument": "x", "issuer": "x", "n": 1}
        run("EXPLAIN " + compiled, parameters)
        count += 1
    assert count >= 25


# ------------------------------------------------------------------ CMP-65 each neighbour once


def test_cmp_65_jaccard_neighbours_each_once(sources):
    """A-B peers both ways, A-C supply both ways; D-C peers both ways, D supplies E. The neighbours of A
    are {B, C}, of D {C, E}: Jaccard(A, D) = 1/3. The stock image has no GDS, so the compiled text's
    gds.similarity.jaccard(na, nc) is replaced by the same set formula in plain Cypher: what is tested
    is the neighbour lists the compiler builds."""
    view = tpl.ContractView(sources.ontology, sources.agents["research"].contract["terms"])
    contract = {"subgraphs": {"issuer_network": {"classes": ["ifp:Issuer"], "relations": ["ifp:peerOf",
                                                                                       "ifp:suppliesTo"]}}}
    sp = {"operation": "op", "version": "1.0.0", "kind": "algorithm", "summary": "s", "aggregate": False,
          "parameters": [{"name": "node", "type": "entity", "class": "ifp:Issuer", "required": True}],
          "algorithm": {"name": "jaccard", "subgraph": "issuer_network", "parameters": {"k": 10}}, "node_cap": 100,
          "result": {"subject": {"var": "similar", "class": "ifp:Issuer", "label": "{similar_name}"},
                     "statement": "{similar}", "limit": 10}}
    assert alg.check(view, "op", sp, contract, CAPS) == []
    stream = alg.compile_algorithm(sp, contract, CAPS, view)["algorithm"]["stream"]
    plain = stream.replace("gds.similarity.jaccard(na, nc)",
                           "toFloat(size([v IN na WHERE v IN nc])) / size(na + [v IN nc WHERE NOT v IN na])")
    assert plain != stream
    run("MATCH (n) DETACH DELETE n")
    run("CREATE (:Build {buildId: $_build_id, projection: $_projection, wallScope: $_wall_scope, region: $_region})",
        PLATFORM)
    run("""
    CREATE (a:Issuer {id: 'ISS-A', name: 'Alpha', walls: []}), (b:Issuer {id: 'ISS-B', name: 'Beta', walls: []}),
           (c:Issuer {id: 'ISS-C', name: 'Gamma', walls: []}), (d:Issuer {id: 'ISS-D', name: 'Delta', walls: []}),
           (e:Issuer {id: 'ISS-E', name: 'Epsilon', walls: []}),
           (a)-[:PEER_OF]->(b), (b)-[:PEER_OF]->(a), (a)-[:SUPPLIES_TO]->(c), (c)-[:SUPPLIES_TO]->(a),
           (d)-[:PEER_OF]->(c), (c)-[:PEER_OF]->(d), (d)-[:SUPPLIES_TO]->(e)
    """)
    try:
        rows = run(plain, {**PLATFORM, "node": "ISS-A", "deny": []})
    finally:
        run("MATCH (n) DETACH DELETE n")
    assert [(r[0], r[1], r[2]) for r in rows] == [("ISS-A", "ISS-D", 333)]
