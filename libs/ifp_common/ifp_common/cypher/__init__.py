"""The shared Cypher parser: a syntax tree for the closed read-only subset of Neo4j 5 Cypher.

Used by the schema compiler's checker (branch 43) and by the steward-mode supervisor (guard 1,
branch 46). It imports nothing but the standard library and nothing else of `ifp_common`, so it
can be imported on its own:

    from ifp_common.cypher import parse, render, CypherError
    tree = parse("MATCH (i:Issuer {id: $issuer}) RETURN i.name AS name")
    text = render(tree)               # the canonical text, as checked
    names = clauses("MATCH (n) RETURN n")   # ["MATCH", "RETURN"]: guard 1 of the steward route

Grammar source: written here from the openCypher 9 grammar (openCypher Implementers Group,
Apache License 2.0) and the Neo4j 5 Cypher Manual for the forms openCypher 9 lacks (COUNT {},
EXISTS {}, COLLECT {}, quantified path patterns); no code or grammar file is copied. The code is
the platform's own (licence of the repository).
"""

from .allow import (AGGREGATES, COMPILER_ONLY_FUNCTIONS, GDS_FUNCTIONS, GDS_PROCEDURES, PATH_FUNCTIONS,
                    SLOT_ALLOWLIST, STEWARD_CLAUSES, TEAM_CLAUSES, TEAM_FUNCTIONS, function_refusal, functions_used)
from .errors import CypherError, CypherRefused, CypherSyntaxError
from .nodes import walk
from .outline import clauses
from .parser import RESERVED, parse
from .render import render

__all__ = [
    "AGGREGATES", "COMPILER_ONLY_FUNCTIONS", "clauses", "CypherError", "CypherRefused", "CypherSyntaxError", "GDS_FUNCTIONS",
    "GDS_PROCEDURES", "PATH_FUNCTIONS", "RESERVED", "SLOT_ALLOWLIST", "STEWARD_CLAUSES", "TEAM_CLAUSES",
    "TEAM_FUNCTIONS", "function_refusal", "functions_used", "parse", "render", "walk",
]
