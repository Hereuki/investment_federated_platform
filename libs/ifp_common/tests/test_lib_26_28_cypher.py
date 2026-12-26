"""LIB-26 to LIB-28: the shared Cypher parser `ifp_common.cypher` (branch 43; drawing 07).

LIB-26 the closed grammar accepts the read subset and gives a syntax tree.
LIB-27 everything else is refused, fail closed: every clause outside the list by name (one case per
       write clause, administration command and steward hostile command of drawing 07 and left-out
       item 24 (d)), and the forms the grammar leaves out.
LIB-28 render(parse(t)) is canonical: parsing it again gives the same text, names and strings are
       quoted and escaped, and parentheses follow the tree.
The module imports nothing but the standard library (it is imported on its own by branch 46).
"""

import ast
import pathlib
import re

import pytest

from ifp_common.cypher import (COMPILER_ONLY_FUNCTIONS, TEAM_FUNCTIONS, CypherError, CypherRefused, CypherSyntaxError,
                               function_refusal, parse, render, walk)
from ifp_common.cypher import nodes as n

# ------------------------------------------------------------------ LIB-26 the read subset

ACCEPTED = [
    "MATCH (:Fund {id: $fund})-[:HAS_PORTFOLIO]->()<-[:HELD_IN]-(h:Holding) RETURN h AS holding ORDER BY holding",
    "OPTIONAL MATCH (a)-[r:A|B]-(b) WHERE a.x >= 1 AND b:Issuer RETURN a, r, b",
    "MATCH p = (a)-[:SUPPLIES_TO*1..3]->(b) RETURN length(p) AS hops",
    "MATCH p = (a)-[*]->(b) RETURN p",
    "MATCH p = (a)-[*2]->(b) RETURN p",
    "MATCH p = (a)-[*..4]->(b) RETURN p",
    "MATCH p = shortestPath((a)-[:R*..5]-(b)) RETURN p",
    "MATCH p = allShortestPaths((a)-[:R*..5]-(b)) RETURN p",
    "MATCH (a) ((x)-[:R]->(y) WHERE x.v > 1){1,3} (b) RETURN a",
    "MATCH (a) ((x)-[:R]->(y))+ (b) RETURN a",
    "MATCH (a)-[:R]->{1,3}(b) RETURN a",
    "WITH 1 AS x UNWIND [1, 2] AS y WITH x, y ORDER BY y DESC SKIP 1 LIMIT 2 WHERE y > 0 RETURN DISTINCT x, y",
    "MATCH (a) RETURN [(a)-->(m) WHERE m.k <> 'q' | m.id] AS ids",
    "MATCH (a) RETURN COUNT { (a)--() } AS c, EXISTS { MATCH (a)-->(b) WHERE b.x = 1 } AS e",
    "MATCH (a) RETURN COLLECT { MATCH (a)-->(z) RETURN z.id } AS zs",
    "MATCH (a) WHERE (a)-[:R]->(:Issuer) RETURN a",
    "RETURN CASE WHEN 1 > 2 THEN 'a' WHEN 2 > 1 THEN 'b' ELSE 'c' END AS w, CASE 1 WHEN 1 THEN true END AS v",
    "RETURN [i IN [1, 2, 3] WHERE i > 1 | i * 2] AS l, reduce(s = 0, i IN [1, 2] | s + i) AS r",
    "RETURN all(q IN [1] WHERE q > 0) AS a, any(q IN [1] WHERE q > 0) AS b, none(q IN [1] WHERE q > 0) AS c, "
    "single(q IN [1] WHERE q > 0) AS d",
    "MATCH (n) RETURN n.x[1..2] AS s, n.y[0] AS i, n.z[..2] AS t, n.w[1..] AS u",
    "MATCH (n) WHERE n.name STARTS WITH 'A' OR n.name ENDS WITH 'B' XOR n.name CONTAINS 'C' OR n.name =~ 'D.*' "
    "RETURN n",
    "MATCH (n) WHERE n.x IS NULL OR n.y IS NOT NULL OR NOT n.z IN [1, 2] RETURN count(*) AS c, count(DISTINCT n) AS d",
    "RETURN {a: 1, `b c`: 'x', match: 2} AS m, $p AS p, $`odd name` AS q, -1 AS neg, 2 ^ 3 % 2 AS pow, 1.5e3 AS f",
    "MATCH (n) // a comment\nRETURN /* another */ n;",
    "MATCH (`odd var`:`Odd Label`) RETURN `odd var`",
]


@pytest.mark.parametrize("text", ACCEPTED)
def test_lib_26_accepted(text):
    tree = parse(text)
    assert isinstance(tree, n.Query)
    assert isinstance(tree.clauses[-1], n.Return)


def test_lib_26_tree_shape():
    tree = parse("MATCH p = (a:Issuer {id: $a})-[r:SUPPLIES_TO*1..3]->(b) WHERE b.x > 1 RETURN b.id AS id")
    match = tree.clauses[0]
    assert isinstance(match, n.Match) and not match.optional
    pattern = match.patterns[0]
    assert pattern.var == "p"
    node, rel, end = pattern.element.parts
    assert node.var == "a" and node.labels == ["Issuer"] and node.props.items[0][0] == "id"
    assert rel.types == ["SUPPLIES_TO"] and rel.length == (1, 3) and rel.direction == "out"
    assert end.var == "b"
    assert isinstance(match.where, n.BinOp) and match.where.op == ">"
    assert tree.clauses[1].items[0].alias == "id"
    kinds = {type(x).__name__ for x in walk(tree)}
    assert {"Query", "Match", "Pattern", "PathElement", "NodePattern", "RelPattern", "Param", "Prop", "Return"} <= kinds


def test_lib_26_precedence():
    tree = parse("RETURN 1 + 2 * 3 AS a, NOT true AND false AS b, 1 IN [1] = true AS c, 2 ^ 3 ^ 2 AS d")
    a, b, c, d = (i.expr for i in tree.clauses[0].items)
    assert a.op == "+" and a.right.op == "*"
    assert b.op == "AND" and isinstance(b.left, n.UnaryOp)
    assert c.op == "=" and c.left.op == "IN"
    assert d.op == "^" and d.left.op == "^"  # left-associative, as in Neo4j 5


def test_lib_26_variable_length_bounds():
    def length(text):
        return parse(f"MATCH p = (a)-[{text}]->(b) RETURN p").clauses[0].patterns[0].element.parts[1].length
    assert length("*") == (1, None)
    assert length("*3") == (3, 3)
    assert length("*..3") == (1, 3)
    assert length("*2..") == (2, None)
    assert length("*0..2") == (0, 2)


# ------------------------------------------------------------------ LIB-27 refused, fail closed

# One case per clause outside the list; the steward hostile commands of drawing 07 and
# left-out item 24 (d) by name (guard 1 is their only barrier on the steward instances).
REFUSED_CLAUSES = {
    "CREATE (n)": "CREATE",
    "MATCH (n) CREATE (m) RETURN m": "CREATE",
    "MERGE (n:Issuer {id: 'x'}) RETURN n": "MERGE",
    "MATCH (n) SET n.x = 1 RETURN n": "SET",
    "MATCH (n) DELETE n": "DELETE",
    "MATCH (n) DETACH DELETE n": "DETACH",
    "MATCH (n) REMOVE n.x RETURN n": "REMOVE",
    "MATCH (n) FOREACH (x IN [1] | SET n.a = x) RETURN n": "FOREACH",
    "LOAD CSV FROM 'http://x/y.csv' AS line RETURN line": "LOAD",
    "CALL dbms.listConfig()": "CALL",
    "CALL dbms.listConfig() YIELD name RETURN name": "CALL",
    "CALL db.labels()": "CALL",
    "CALL gds.graph.project('g', 'Issuer', 'SUPPLIES_TO')": "CALL",
    "CALL gds.graph.project.cypher('g', 'MATCH (n) RETURN id(n) AS id', 'MATCH ()-->() RETURN 1')": "CALL",
    "CALL gds.louvain.stream('g') YIELD nodeId RETURN nodeId": "CALL",
    "CALL gds.graph.list() YIELD graphName RETURN graphName": "CALL",
    "MATCH (n) CALL { WITH n RETURN 1 AS x } RETURN x": "CALL",
    "MATCH (n) CALL (n) { RETURN 1 AS x } RETURN x": "CALL",
    "MATCH (n) CALL { DELETE n } IN TRANSACTIONS RETURN 1": "CALL",
    "OPTIONAL CALL db.labels()": "OPTIONAL",
    "USE system MATCH (n) RETURN n": "USE",
    "USE neo4j SHOW USERS": "USE",
    "SHOW TRANSACTIONS": "SHOW",
    "SHOW TRANSACTIONS YIELD currentQuery RETURN currentQuery": "SHOW",
    "SHOW SETTINGS": "SHOW",
    "SHOW USERS": "SHOW",
    "SHOW DATABASES": "SHOW",
    "SHOW PROCEDURES": "SHOW",
    "TERMINATE TRANSACTIONS 'neo4j-transaction-1'": "TERMINATE",
    "CREATE USER x SET PASSWORD 'y'": "CREATE",
    "DROP USER neo4j": "DROP",
    "ALTER USER neo4j SET PASSWORD 'x'": "ALTER",
    "ALTER CURRENT USER SET PASSWORD FROM 'a' TO 'b'": "ALTER",
    "GRANT ROLE admin TO x": "GRANT",
    "DENY READ ON GRAPH * TO x": "DENY",
    "REVOKE ROLE admin FROM x": "REVOKE",
    "CREATE DATABASE x": "CREATE",
    "DROP DATABASE neo4j": "DROP",
    "START DATABASE neo4j": "START",
    "STOP DATABASE neo4j": "STOP",
    "ENABLE SERVER 'x'": "ENABLE",
    "RENAME USER a TO b": "RENAME",
    "EXPLAIN MATCH (n) RETURN n": "EXPLAIN",
    "PROFILE MATCH (n) RETURN n": "PROFILE",
    "CYPHER 5 MATCH (n) RETURN n": "CYPHER",
    "CYPHER runtime=slotted MATCH (n) RETURN n": "CYPHER",
    "MATCH (n) RETURN n UNION MATCH (m) RETURN m": "UNION",
    "MATCH (n) RETURN n UNION ALL MATCH (m) RETURN m": "UNION",
    "MATCH (n) FINISH": "FINISH",
    "MATCH (n) RETURN n; MATCH (m) RETURN m": "MATCH",
    "MATCH (n) RETURN n OFFSET 1": "OFFSET",
    "MATCH (n) INSERT (m) RETURN m": "INSERT",
    "MATCH (n) NODETACH DELETE n": "NODETACH",
    "MATCH SHORTEST 1 (a)-->+(b) RETURN a": "SHORTEST",
    "MATCH ANY (a)-->+(b) RETURN a": "ANY",
    "MATCH ALL SHORTEST (a)-->+(b) RETURN a": "ALL",
    "MATCH REPEATABLE ELEMENTS (a)-->(b) RETURN a": "REPEATABLE",
    "MATCH TRAIL (a)-->(b) RETURN a": "TRAIL",
    "MATCH (n) RETURN n {.x}": "map projection",
    "MATCH (n) RETURN n {.*}": "map projection",
    "MATCH (n) RETURN EXISTS { CALL db.labels() YIELD label RETURN label } AS x": "CALL",
}


@pytest.mark.parametrize("text,word", sorted(REFUSED_CLAUSES.items()))
def test_lib_27_clause_refused(text, word):
    with pytest.raises(CypherRefused) as caught:
        parse(text)
    # CALL followed by a procedure name is refused with procedure_not_allowed, every other with clause_not_allowed
    expected = "procedure_not_allowed" if re.search(r"CALL [a-z]", text) and word == "CALL" \
        else "clause_not_allowed"
    assert caught.value.code == expected
    assert word in caught.value.message


REFUSED_FORMS = [
    ":use system",                                     # a browser command
    "MATCH (n:A|B) RETURN n",                          # label expressions
    "MATCH (n:!A) RETURN n",
    "MATCH (n:A&B) RETURN n",
    "MATCH (n:%) RETURN n",
    "MATCH (n WHERE n.x = 1) RETURN n",                # inline WHERE
    "MATCH ()-[r WHERE r.x = 1]->() RETURN r",
    "MATCH (a)<-->(b) RETURN a",
    "MATCH (n) WHERE n.x != 1 RETURN n",
    "MATCH (n) WHERE 1 < n.x < 3 RETURN n",            # chained comparison
    "MATCH (n) RETURN n.x || 'a'",
    "MATCH (n) WHERE n.x IS :: INTEGER RETURN n",
    "MATCH (n) WHERE n.x IS NORMALIZED RETURN n",
    "RETURN 0x1F", "RETURN 017", "RETURN .5", "RETURN 1abc",
    "RETURN 'abc\\q'", "RETURN 'open", "RETURN `open", "RETURN ``", "RETURN $1", "RETURN $",
    "MATCH (n) RETURN n /* open",
    "MATCH (n)",                                        # no RETURN
    "", "   ", "RETURN",
    "RETURN 9223372036854775808",
    "RETURN shortestPath((a)-->(b))",
    "MATCH (n) RETURN sum(*)",
    "MATCH (n) WITH n.x RETURN 1",                       # an expression in WITH needs AS
    "MATCH (n {a: 1, a: 2}) RETURN n",
    "MATCH (n) RETURN n\u00a0",                         # no white space outside ASCII
    "MATCH (n) RETURN n ;;",
    "MATCH (é) RETURN é",
    "RETURN 1 # comment",
]


@pytest.mark.parametrize("text", REFUSED_FORMS)
def test_lib_27_form_refused(text):
    with pytest.raises(CypherError):
        parse(text)


def test_lib_27_depth_and_length_limits():
    with pytest.raises(CypherSyntaxError):
        parse("RETURN " + "(" * 500 + "1" + ")" * 500)
    with pytest.raises(CypherSyntaxError):
        parse("RETURN " + "NOT " * 500 + "true")
    with pytest.raises(CypherSyntaxError):
        parse("RETURN '" + "x" * 100_001 + "'")
    with pytest.raises(CypherSyntaxError):
        parse(None)


def test_lib_27_reserved_words_are_not_variables():
    for word in ("MATCH", "return", "Where", "CALL", "union", "exists", "count"):
        with pytest.raises(CypherError):
            parse(f"MATCH ({word}) RETURN 1")


def test_lib_27_function_lists():
    assert function_refusal(n.FuncCall("gds.util.asNode", [n.Literal(1, "integer")]))[0] == "compiler_only_function"
    assert function_refusal(n.FuncCall("gds.util.asNodes", [n.ListLit([])]))[0] == "compiler_only_function"
    assert function_refusal(n.FuncCall("gds.graph.project", []))[0] == "compiler_only_function"
    assert function_refusal(n.FuncCall("gds.graph.exists", []))[0] == "procedure_not_allowed"
    assert function_refusal(n.FuncCall("apoc.text.join", []))[0] == "function_not_allowed"
    assert function_refusal(n.FuncCall("db.nameFromElementId", []))[0] == "function_not_allowed"
    assert function_refusal(n.FuncCall("id", [n.Var("x")]))[0] == "function_not_allowed"
    assert function_refusal(n.FuncCall("elementId", [n.Var("x")]))[0] == "function_not_allowed"
    assert function_refusal(n.FuncCall("properties", [n.Var("x")]))[0] == "function_not_allowed"
    assert function_refusal(n.FuncCall("rand", []))[0] == "function_not_allowed"
    assert function_refusal(n.FuncCall("date", []))[0] == "function_not_allowed"
    assert function_refusal(n.FuncCall("date", [n.Param("d")]))[0] == "function_not_allowed"
    assert function_refusal(n.FuncCall("gds.louvain.stream", []))[0] == "procedure_not_allowed"
    assert function_refusal(n.FuncCall("toLower", [n.Var("x")])) is None
    assert function_refusal(n.FuncCall("COUNT", [n.Var("x")], distinct=True)) is None
    assert function_refusal(n.FuncCall("toLower", [n.Var("x")], distinct=True))[0] == "function_not_allowed"
    # the list is closed and written by name: no wildcard, nothing of gds, apoc, db or dbms
    assert not any(name.startswith(("gds.", "apoc.", "db.", "dbms.")) for name in TEAM_FUNCTIONS)
    assert all("*" not in name for name in TEAM_FUNCTIONS | COMPILER_ONLY_FUNCTIONS)


# ------------------------------------------------------------------ LIB-28 canonical text


@pytest.mark.parametrize("text", ACCEPTED)
def test_lib_28_render_is_canonical(text):
    once = render(parse(text))
    assert render(parse(once)) == once


def test_lib_28_render_quotes_and_parentheses():
    text = render(parse("MATCH (`a b`:`My Label` {`k-1`: 'x'}) RETURN (1 + 2) * 3 AS p, 1 - (2 - 3) AS q, "
                        "NOT (true OR false) AS r, -(1 + 2) AS s, 'a\\nb\\\\c\\'' AS t, `match` AS u"))
    assert "(`a b`:`My Label` {`k-1`: 'x'})" in text
    assert "(1 + 2) * 3 AS p" in text and "1 - (2 - 3) AS q" in text
    assert "NOT (true OR false) AS r" in text and "-(1 + 2) AS s" in text
    assert "'a\\nb\\\\c\\'' AS t" in text
    assert "`match` AS u" in text


def test_lib_28_rendered_text_hides_nothing():
    """A comment or a second statement in the input cannot survive into the rendered text."""
    text = render(parse("MATCH (n) /* CREATE (x) */ RETURN n // ; DROP DATABASE neo4j"))
    assert text == "MATCH (n)\nRETURN n"


def test_lib_26_module_imports_only_the_standard_library():
    folder = pathlib.Path(__file__).resolve().parents[1] / "ifp_common" / "cypher"
    if not folder.is_dir():  # the image's copy of the tests: the installed package
        import ifp_common.cypher as package
        folder = pathlib.Path(package.__file__).parent
    allowed = {"__future__", "dataclasses", "re"}
    for path in folder.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level:  # relative: inside the cypher package
                    continue
                names = [node.module]
            else:
                continue
            for name in names:
                assert name.split(".")[0] in allowed, f"{path.name} imports {name}"


# ------------------------------------------------------------------ clauses(): guard 1 of the steward route


def test_clauses_names_every_clause_nested_ones_included():
    from ifp_common.cypher import clauses

    assert clauses("MATCH (n) RETURN n") == ["MATCH", "RETURN"]
    assert clauses("MATCH (i:Issuer)-[:SUPPLIES_TO*1..4]->(j) OPTIONAL MATCH (j)<-[:ISSUED_BY]-(x) "
                   "WHERE i.id STARTS WITH 'I' WITH i, j, count(x) AS c WHERE c > 0 UNWIND [1] AS k "
                   "RETURN i.id, c ORDER BY c DESC SKIP 0 LIMIT 10") == [
        "MATCH", "OPTIONAL MATCH", "WHERE", "WITH", "WHERE", "UNWIND", "RETURN", "ORDER BY", "SKIP", "LIMIT"]
    assert clauses("MATCH (i) WHERE EXISTS { MATCH (i)-->() } "
                   "RETURN COUNT { (i)--() } AS d, COLLECT { MATCH (i)--(m) RETURN m.id } AS ms") == [
        "MATCH", "WHERE", "EXISTS {}", "MATCH", "RETURN", "COUNT {}", "COLLECT {}", "MATCH", "RETURN"]


@pytest.mark.parametrize("text", ["SHOW TRANSACTIONS", "TERMINATE TRANSACTIONS 'x'", "CALL dbms.listConfig()",
                                  "MATCH (n) CALL { RETURN 1 } RETURN n", "MATCH (n) RETURN n {.id}",
                                  "MATCH (n) RETURN n; MATCH (m) RETURN m"])
def test_clauses_refuses_what_parse_refuses(text):
    from ifp_common.cypher import clauses

    with pytest.raises(CypherError):
        clauses(text)
