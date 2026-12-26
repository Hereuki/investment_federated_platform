"""The closed allow-lists that go with the grammar (generated-layout.md 4.4, "The closed allow-list").

Clauses: the grammar itself is the list (parser.py); the compiler's checker narrows it further
for team text (no LIMIT, ORDER BY and SKIP after the final RETURN only). Functions: by name, lower
case, no wildcard. A function that is not named here is refused in team text
(`function_not_allowed`); the compiler-only names are refused with `compiler_only_function`,
the procedure names of GDS used as functions with `procedure_not_allowed`. Procedures cannot be
written at all: CALL is not in the grammar (`procedure_not_allowed` when a name follows it).
"""

from __future__ import annotations

from . import nodes as n

# The clauses a team may write. LIMIT is in the grammar (the steward route uses it) but never in
# team text: the compiler adds limit + 1.
TEAM_CLAUSES = ("MATCH", "OPTIONAL MATCH", "WHERE", "WITH", "UNWIND", "RETURN", "ORDER BY", "SKIP")
STEWARD_CLAUSES = TEAM_CLAUSES + ("LIMIT",)

AGGREGATES = frozenset({"count", "sum", "min", "max", "collect"})

# generated-layout.md 4.4, "The closed allow-list: functions", the rows "yes".
TEAM_FUNCTIONS = frozenset(AGGREGATES | {
    "coalesce", "tostring", "tointeger", "toboolean", "tolower", "toupper", "trim", "ltrim", "rtrim", "replace",
    "substring", "left", "right", "split", "reverse", "size", "isempty", "head", "last", "tail", "nodes",
    "relationships", "length", "type", "abs", "sign",
})
# Of a path variable only.
PATH_FUNCTIONS = frozenset({"nodes", "relationships", "length"})

# generated-layout.md 4.4, "Compiler-only functions and procedures": the functions, refused in
# team text by name (with gds.util.asNodes, refused by name as well).
COMPILER_ONLY_FUNCTIONS = frozenset({"gds.graph.project", "gds.util.asnode", "gds.util.asnodes",
                                     "gds.similarity.jaccard", "gds.similarity.cosine"})

# The slot's procedure allow-list, exactly the compiler-only table of 4.4
# (deploy/images/neo4j-slot/neo4j.conf, dbms.security.procedures.allowlist).
GDS_PROCEDURES = ("gds.graph.project", "gds.graph.drop", "gds.graph.exists", "gds.fastRP.write",
                  "gds.louvain.stream", "gds.louvain.stream.estimate", "gds.leiden.stream",
                  "gds.leiden.stream.estimate", "gds.wcc.stream", "gds.wcc.stream.estimate", "gds.bfs.stream",
                  "gds.bfs.stream.estimate", "gds.shortestPath.dijkstra.stream",
                  "gds.shortestPath.dijkstra.stream.estimate", "gds.shortestPath.yens.stream",
                  "gds.shortestPath.yens.stream.estimate")
GDS_FUNCTIONS = ("gds.graph.project", "gds.similarity.jaccard", "gds.similarity.cosine", "gds.util.asNode")
SLOT_ALLOWLIST = tuple(dict.fromkeys(GDS_PROCEDURES + GDS_FUNCTIONS))


def function_refusal(call: n.FuncCall) -> tuple[str, str] | None:
    """(code, reason) when team text may not call this function; None when it may."""
    key = call.key
    if key in COMPILER_ONLY_FUNCTIONS:
        return ("compiler_only_function", f"{call.name} is written by the compiler only, never in team text")
    if key in {p.lower() for p in GDS_PROCEDURES} or key.startswith("gds.graph."):
        return ("procedure_not_allowed", f"{call.name} is a procedure the supervisor or the compiler writes; "
                                         "no procedure in team text")
    if key not in TEAM_FUNCTIONS:
        return ("function_not_allowed", f"{call.name} is not on the closed function list")
    if call.distinct and key not in AGGREGATES:
        return ("function_not_allowed", f"DISTINCT is written in an aggregate only, not in {call.name}")
    return None


def functions_used(tree: n.Node) -> list[n.FuncCall]:
    return [node for node in n.walk(tree) if isinstance(node, n.FuncCall)]
