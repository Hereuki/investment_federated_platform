"""The one engine of the query API instances: Neo4j (drawing 07; since branch 54 the only one).

    POST /v1/run on the build's Neo4j slot supervisor (template id and bound parameters, never
    Cypher text); the SQL identity probe on the staging schema only.

The start refuses (exit code 2) a served template that has no Cypher form (`engines` without
"neo4j"): generated-layout.md 7.5, api/query-api.md 3.
"""

from __future__ import annotations

ENGINE = "neo4j"
NEO4J_ONLY_KINDS = ("traversal", "algorithm")


class EngineProblem(Exception):
    """A template cannot run on the engine. `code` is the exit code (2)."""

    def __init__(self, message: str, code: int = 2):
        super().__init__(message)
        self.code = code


def check_templates(templates: dict[tuple[str, str], dict]) -> None:
    """Every served template has its Cypher form."""
    for (contract, operation), template in sorted(templates.items()):
        if ENGINE not in (template.get("engines") or []):
            raise EngineProblem(f"the template {contract}/{operation} has no Cypher form", code=2)
