"""The engine switch per contract (drawing 07, migration 4; branch 45).

    QUERY_ENGINE_<CONTRACT> = ontop | neo4j        default ontop

<CONTRACT> is the contract name in capitals with every character that is not a letter or a
digit written as "_": QUERY_ENGINE_RISK, QUERY_ENGINE_SYS_SAMPLE_DASHBOARD. The setting is read
once at start, like every other. A switch is made at run time by changing the setting in the
rendered cell files and restarting the instance; it is undone by reverting that commit (the
setting and the Ontop slots come back together). The whole switch goes in branch 54, when every
contract is on Neo4j.

    ontop   the compiled SPARQL on the build's Ontop slot (or, with QUERY_ENGINE=translated_sql,
            the template's stored SQL: the reserved fall-back of the Ontop engine)
    neo4j   POST /v1/run on the build's Neo4j slot supervisor (template id and bound parameters,
            never Cypher text); the SQL identity probe on the staging schema only

The start refuses (exit code 2) a contract set to neo4j with a template that has no Cypher form
(`engines` without "neo4j"), and a contract left on ontop that has a traversal or algorithm
template (those kinds exist only on Neo4j). A wrong value stops the start (exit code 1). A
setting that names a contract this instance does not serve is logged and has no effect: the
cell file may set the same variable on every instance of the image.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

ENGINES = ("ontop", "neo4j")
DEFAULT_ENGINE = "ontop"
PREFIX = "QUERY_ENGINE_"
NEO4J_ONLY_KINDS = ("traversal", "algorithm")
# The steward route's own switch (branch 46) has the same prefix: it is not a contract.
RESERVED = frozenset({"STEWARD"})


class EngineProblem(Exception):
    """The engine settings cannot be used. `code` is the exit code (1 a wrong value, 2 a template
    that cannot run on the chosen engine)."""

    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


def variable(contract: str) -> str:
    """The name of the setting of one contract: risk -> QUERY_ENGINE_RISK."""
    return PREFIX + re.sub(r"[^A-Z0-9]", "_", contract.upper())


def read_engines(environ: Mapping[str, str], contracts) -> tuple[dict[str, str], list[str]]:
    """The engine of every contract in `contracts`, and the names of the settings that name no
    contract of this instance (unused). Raises EngineProblem on a value that is not an engine."""
    by_variable = {variable(contract): contract for contract in contracts}
    engines = {contract: DEFAULT_ENGINE for contract in contracts}
    unused = []
    for name in sorted(environ):
        if not name.startswith(PREFIX):
            continue
        value = environ[name].strip()
        if value not in ENGINES:
            raise EngineProblem(f"{name} must be one of {', '.join(ENGINES)}")
        if name[len(PREFIX):] in RESERVED:
            continue
        contract = by_variable.get(name)
        if contract is None:
            unused.append(name)
            continue
        engines[contract] = value
    return engines, unused


def check_templates(engines: dict[str, str], templates: dict[tuple[str, str], dict]) -> None:
    """Every template of a contract can run on that contract's engine (see the module text)."""
    for (contract, operation), template in sorted(templates.items()):
        engine = engines.get(contract)
        if engine is None:
            continue
        kind = template.get("kind", "graph")
        if engine == "neo4j" and "neo4j" not in (template.get("engines") or []):
            raise EngineProblem(f"{variable(contract)} is neo4j, but the template {contract}/{operation} has no "
                                "Cypher form", code=2)
        if engine == "ontop" and kind in NEO4J_ONLY_KINDS:
            raise EngineProblem(f"the template {contract}/{operation} is of the kind {kind}, which runs on Neo4j "
                                f"only; set {variable(contract)}=neo4j", code=2)
