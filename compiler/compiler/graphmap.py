"""The ontology on Neo4j (generated-layout.md 7.13 and 7.6; drawing 07, "Ontology mapping"):
the label map, the export plan of each projection, and the deny expansion of each contract.

    class                -> node label            ifp:Holding -> :Holding
    object property      -> relationship type     ifp:holdsInstrument -> :HOLDS_INSTRUMENT
    ifp:Link             -> the relationship itself, its attributes, weight and provenance as properties
    datatype property    -> property              ifp:weightPct -> weightPct; a decimal as a scaled integer
    build-table tags     -> properties            walls, residency, validFrom, validTo, knownAt, source
    a build (ifp:Build)  -> one :Build node       buildId, projection, wallScope, region, asOf, knownAt
    d_<name>, score, reach_<chain>, chunk, tick_slice and the bookkeeping tables -> not imported

Files: generated/graph/label_map.json, generated/graph/deny/<contract>.json,
generated/builder/<projection>.export.json.
"""

from __future__ import annotations

import re

from .common import sha256_hex, snake, term_name

# Shape datatype -> the neo4j-admin import type of a CSV column. A decimal is a scaled integer.
NEO4J_TYPE = {"string": None, "integer": "long", "decimal": "long", "boolean": "boolean", "date": "date",
              "dateTime": "datetime"}
TAGS = [  # (staging column, property key, import type)
    ("walls", "walls", "string[]"), ("residency", "residency", None), ("valid_from", "validFrom", "date"),
    ("valid_to", "validTo", "date"), ("known_at", "knownAt", "datetime"), ("source", "source", None),
]
TAG_KEYS = frozenset(k for _, k, _ in TAGS)
BUILD_PROPERTIES = [  # (property key, build_identity column, import type)
    ("buildId", "build_id", None), ("projection", "projection", None), ("wallScope", "wall_scope", None),
    ("region", "region", None), ("asOf", "as_of", "date"), ("knownAt", "known_at", "datetime"),
]
BUILD_LABEL = "Build"
EMBEDDING_KEY = "_fastrp"
EMBEDDING_DIMENSION = 256
SEED = 42
NOT_IMPORTED = ["chunk", "d_*", "manifest", "reach_*", "score", "source_stamp", "tick_slice", "withheld_count"]
BOOKKEEPING = ["chunk", "manifest", "score", "source_stamp", "tick_slice", "withheld_count"]
PLAIN = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


def label(cls: str) -> str:
    return cls


def rel_type(relation: str) -> str:
    return snake(relation).upper()


def problems(onto) -> list[tuple[str, str]]:
    """Names that cannot be a label, type or key, or that two terms would share."""
    out = []
    seen: dict[str, str] = {}
    for cls in onto.classes:
        if not PLAIN.match(cls) or cls == BUILD_LABEL:
            out.append(("label_not_in_contract", f"ifp:{cls} cannot be a node label"))
    for relation in onto.relations:
        name = rel_type(relation)
        if name in seen:
            out.append(("label_not_in_contract", f"ifp:{relation} and ifp:{seen[name]} give one relationship type {name}"))
        seen[name] = relation
    for name in onto.properties:
        if name in TAG_KEYS or name in ("id", "weight") or name.startswith("_"):
            out.append(("label_not_in_contract", f"ifp:{name} would share its key with a property of every build"))
    return out


def _property(prop) -> dict:
    item = {"column": snake(prop.name), "property": prop.name, "type": prop.datatype}
    if prop.datatype == "decimal":
        item["scale"] = prop.scale
    return item


def label_map(onto) -> dict:
    classes = {f"ifp:{cls}": {"build_table": f"n_{snake(cls)}", "key": "id", "label": label(cls),
                              "properties": {f"ifp:{p.name}": _property(p) for p in onto.props(cls)}}
               for cls in sorted(onto.classes)}
    relations = {f"ifp:{name}": {"attributes": {f"ifp:{a.name}": _property(a) for a in relation.attributes},
                                 "build_table": f"e_{snake(name)}", "from": f"ifp:{relation.domain}",
                                 "to": f"ifp:{relation.range}", "type": rel_type(name)}
                 for name, relation in sorted(onto.relations.items())}
    tags = {column: key for column, key, _ in TAGS}
    tags["weight"] = "weight"
    return {
        "build": {"label": BUILD_LABEL, "properties": {k: c for k, c, _ in BUILD_PROPERTIES}},
        "classes": classes,
        "not_imported": NOT_IMPORTED,
        "ontology_version": onto.version,
        "platform_properties": {EMBEDDING_KEY: {"dimension": EMBEDDING_DIMENSION, "type": "float[]"}},
        "relations": relations,
        "tags": tags,
        "version": 1,
    }


# --- The export plan (7.6; used by the builder from branch 44) ------------------------------------


def _header(key: str, neo4j_type) -> str:
    return key if neo4j_type is None else f"{key}:{neo4j_type}"


def _column(column: str, key: str, neo4j_type, scale=None) -> dict:
    item = {"column": column, "header": _header(key, neo4j_type)}
    if scale is not None:
        item["scale"] = scale
    return item


def _tags() -> list:
    return [_column(column, key, kind) for column, key, kind in TAGS]


def export_plan(onto, view, projection: dict, label_map_bytes: bytes) -> dict:
    nodes, labels = [], []
    for entry in projection.get("nodes") or []:
        cls = term_name(entry["class"])
        columns = [_column("id", "id", "ID")]
        for prop in view.props(cls):
            columns.append(_column(snake(prop.name), prop.name, NEO4J_TYPE[prop.datatype],
                                   prop.scale if prop.datatype == "decimal" else None))
        nodes.append({"build_table": f"n_{snake(cls)}", "columns": columns + _tags(),
                      "file": f"nodes_{label(cls)}.csv", "label": label(cls), "order_by": ["id"]})
        labels.append(label(cls))
    relationships = []
    for entry in projection.get("edges") or []:
        name = term_name(entry["relation"])
        relation = onto.relations[name]
        columns = [_column("src_id", "", "START_ID"), _column("dst_id", "", "END_ID"),
                   _column("weight", "weight", "double")]
        for attribute in relation.attributes:
            columns.append(_column(snake(attribute.name), attribute.name, NEO4J_TYPE[attribute.datatype],
                                   attribute.scale if attribute.datatype == "decimal" else None))
        relationships.append({"build_table": f"e_{snake(name)}", "columns": columns + _tags(),
                              "file": f"rels_{rel_type(name)}.csv", "order_by": ["src_id", "dst_id"],
                              "type": rel_type(name)})
    not_exported = BOOKKEEPING + [f"d_{d['name']}" for d in projection.get("derived_edges") or []] \
        + [f"reach_{c['name']}" for c in projection.get("chains") or []]
    return {
        "build_node": {"build_table": "build_identity", "columns": [_column(c, k, t) for k, c, t in BUILD_PROPERTIES],
                       "file": "nodes_Build.csv", "label": BUILD_LABEL},
        "constraints": [{"kind": "unique", "label": lab, "property": "id"} for lab in sorted(labels)],
        "fastrp": {"concurrency": 1, "embedding_dimension": EMBEDDING_DIMENSION, "node_labels": "all",
                   "property": EMBEDDING_KEY, "random_seed": SEED, "relationship_types": "all"},
        "import": {"array_delimiter": ";", "id_type": "string", "ignore_empty_strings": True,
                   "max_off_heap_memory": "256m", "threads": 1},
        "label_map": "sha256:" + sha256_hex(label_map_bytes),
        "nodes": nodes,
        "not_exported": sorted(set(not_exported)),
        "projection": projection["projection"],
        "relationships": relationships,
        "version": str(projection.get("version", "1.0.0")),
    }


# --- The deny expansion (7.13; run by the query API from branch 45) --------------------------------


def deny_expansion(contract: str, contract_document: dict) -> dict:
    steps = []
    for item in contract_document.get("defining_relations") or []:
        relation = term_name(item["relation"])
        table = f"e_{snake(relation)}"
        pick, match = ("src_id", "dst_id") if item["deny"] == "subject" else ("dst_id", "src_id")
        steps.append({"deny": item["deny"], "relation": f"ifp:{relation}",
                      "sql": f"SELECT {pick} FROM {table} WHERE {match} = ANY($1::text[])"})
    return {"contract": contract, "rounds": len(steps), "steps": steps}
