"""What every query template shares (generated-layout.md, sections 4.4 and 7.5): the contract's
terms (ContractView), the platform slots, the identity probe and the platform's Neo4j templates.

The Cypher checker (cypher_check.py) checks and compiles the team templates; the compiler inserts
the :Build match itself, so a compiled text always carries the compiler's (fix D1).
"""

from __future__ import annotations

import re

from .common import term_name
from .ontology import Ontology

PLATFORM_SLOTS = ["_build_id", "_projection", "_wall_scope", "_region"]
IDENTITY_PROBE = {
    "operation": "_identity_probe",
    "platform_slots": PLATFORM_SLOTS,
    "sql": "SELECT build_id, projection, wall_scope, region FROM build_identity",
}

# The platform's Neo4j templates (generated-layout.md 7.5, "The platform's Neo4j templates";
# api/projection-builder.md 7, S1n to S8n; api/neo4j-supervisor.md 6.1). Written by the compiler
# for every build, outside the team checker: they read `walls` and `residency`, which team text may
# not name. Each holds the :Build match, so a slot serving another build answers no row. The
# supervisor admits `build_node` to every caller of the slot and the others only with a
# `build_test` session (projection-builder's). Columns: build_node the six values in this order
# (the supervisor's load step 6 reads them by position); publish_counts one row per label and per
# relationship type, `kind` ("label" or "type"), `name`, `n`, the :Build node included;
# publish_walls and publish_residency one row, one column `outside` (0 on a sound copy).
CYPHER_BUILD = ("MATCH (_b:Build {buildId: $_build_id, projection: $_projection, wallScope: $_wall_scope, "
                "region: $_region})")
_PLATFORM_CYPHER = {
    "build_node": (CYPHER_BUILD + "\nRETURN _b.buildId AS buildId, _b.projection AS projection, "
                   "_b.wallScope AS wallScope, _b.region AS region, _b.asOf AS asOf, _b.knownAt AS knownAt", []),
    "publish_counts": ("\n".join([
        CYPHER_BUILD, "MATCH (n) UNWIND labels(n) AS name",
        "RETURN 'label' AS kind, name, count(*) AS n",
        "UNION ALL",
        CYPHER_BUILD, "MATCH ()-[r]->()",
        "RETURN 'type' AS kind, type(r) AS name, count(*) AS n"]), []),
    "publish_walls": ("\n".join([
        CYPHER_BUILD,
        "OPTIONAL MATCH (n) WHERE NOT n:Build AND any(w IN coalesce(n.walls, []) WHERE NOT w IN $walls)",
        "WITH count(n) AS nodes",
        "OPTIONAL MATCH ()-[r]->() WHERE any(w IN coalesce(r.walls, []) WHERE NOT w IN $walls)",
        "WITH nodes, count(r) AS relationships",
        "RETURN nodes + relationships AS outside"]), [{"name": "walls", "encoder": "string", "scale": None}]),
    # A missing residency is neither GLOBAL nor the region: counted (staging has it NOT NULL).
    "publish_residency": ("\n".join([
        CYPHER_BUILD,
        "OPTIONAL MATCH (n) WHERE NOT n:Build AND NOT coalesce(n.residency, '') IN ['GLOBAL', $region]",
        "WITH count(n) AS nodes",
        "OPTIONAL MATCH ()-[r]->() WHERE NOT coalesce(r.residency, '') IN ['GLOBAL', $region]",
        "WITH nodes, count(r) AS relationships",
        "RETURN nodes + relationships AS outside"]), [{"name": "region", "encoder": "string", "scale": None}]),
    # The only compiled text with a write clause: the read-only database must refuse it.
    "write_probe": (CYPHER_BUILD + "\nCREATE (:IfpWriteProbe {at: 1})", []),
}
PLATFORM_NEO4J = {
    name: {"contract": "_platform", "operation": name, "version": "1.0.0", "kind": "graph", "engines": ["neo4j"],
           "cypher": text, "cypher_parameters": params, "platform_slots": PLATFORM_SLOTS, "deny": False,
           "node_cap": None, "size_rule": None, "traversal": None, "algorithm": None}
    for name, (text, params) in _PLATFORM_CYPHER.items()
}

PARAMETER_TYPES = ("entity", "string", "integer", "decimal", "date", "dateTime", "boolean", "enum")
COLUMN_TYPES = ("entity", "string", "integer", "decimal", "date", "dateTime", "boolean", "enum")
TOTAL_COLUMN_TYPES = ("integer", "decimal", "boolean", "enum")
PLACEHOLDER_RE = re.compile(r"\{([^{}]*)\}")


class ContractView:
    """The terms of one contract (4.2): its classes, relations and the properties of each class."""

    def __init__(self, onto: Ontology, terms: dict):
        self.onto = onto
        terms = terms or {}
        self.classes = sorted({term_name(c) or str(c) for c in terms.get("classes") or []})
        self.relations = sorted({term_name(r) or str(r) for r in terms.get("relations") or []})
        self.narrowed = {}
        for cls, listed in sorted((terms.get("properties") or {}).items()):
            self.narrowed[term_name(cls) or str(cls)] = sorted({term_name(p) or str(p) for p in listed or []})

    def problems(self) -> list[tuple[str, str]]:
        out = []
        for name in self.classes:
            if name not in self.onto.classes:
                out.append(("unknown_term", f"terms.classes: ifp:{name} is not a class of the ontology"))
        for name in self.relations:
            relation = self.onto.relations.get(name)
            if relation is None:
                out.append(("unknown_term", f"terms.relations: ifp:{name} is not a relation of the ontology"))
                continue
            for end in (relation.domain, relation.range):
                if end not in self.classes:
                    out.append(("term_outside_contract",
                                f"terms.relations: ifp:{name} ends at ifp:{end}, which is not a class of the contract"))
        for cls, listed in self.narrowed.items():
            if cls not in self.classes:
                out.append(("unknown_term", f"terms.properties: ifp:{cls} is not a class of the contract"))
                continue
            known = {p.name for p in self.onto.props(cls)}
            for name in listed:
                if name not in known:
                    out.append(("unknown_term", f"terms.properties: ifp:{cls} has no property ifp:{name}"))
        return out

    def props(self, cls: str) -> list:
        allowed = self.narrowed.get(cls)
        return [p for p in self.onto.props(cls) if allowed is None or p.name in allowed]

    def has(self, cls: str) -> set:
        return {p.name for p in self.props(cls)}

    def all_props(self) -> set:
        return {p.name for cls in self.classes for p in self.props(cls)}

    def attributes(self) -> set:
        return {a.name for r in self.relations if r in self.onto.relations for a in self.onto.relations[r].attributes}

    def holds(self, name: str) -> bool:
        return name in self.classes or name in self.relations or name in self.all_props() or name in self.attributes()

    def terms_document(self) -> dict:
        return {
            "classes": [f"ifp:{c}" for c in self.classes],
            "properties": {f"ifp:{k}": [f"ifp:{p}" for p in v] for k, v in self.narrowed.items()},
            "relations": [f"ifp:{r}" for r in self.relations],
        }
