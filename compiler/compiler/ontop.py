"""Ontop mappings (native .obda), the class hierarchy Ontop loads, and the steward lenses
(generated-layout.md, 7.3).

A per-contract mapping reads the build tables of the contract's projection: one node mapping
per class with the properties the contract has for it, the plain triple and the link node of
every relation, and the build identity. The token __BUILD_SCHEMA__ stands for the build's
schema. The steward mapping reads the record views of schema stw through the lenses of schema
stwl, which declare the keys the views cannot give.
"""

from __future__ import annotations

from .common import snake
from .records import record_tables

SCHEMA_TOKEN = '"__BUILD_SCHEMA__"'
PREFIXES = ("[PrefixDeclaration]\n"
            "ifp:    https://ifp.example/ontology#\n"
            "id:     https://ifp.example/id/\n"
            "xsd:    http://www.w3.org/2001/XMLSchema#\n")
PROV_TARGET = ("ifp:recSource {source}^^xsd:string ; ifp:recValidFrom {valid_from}^^xsd:date ; "
               "ifp:recKnownAt {known_at}^^xsd:dateTime")
PROV_COLUMNS = ["source", "valid_from", "known_at"]


def _block(mapping_id: str, target: str, source: str) -> str:
    return f"mappingId   {mapping_id}\ntarget      {target} .\nsource      {source}\n"


def _document(blocks: list[str]) -> str:
    return PREFIXES + "\n[MappingDeclaration] @collection [[\n" + "\n".join(blocks) + "]]\n"


def _node_blocks(cls: str, props: list, table: str) -> list[str]:
    t = snake(cls)
    target = f"id:{t}/{{id}} a ifp:{cls}"
    for prop in props:
        target += f" ; ifp:{prop.name} {{{snake(prop.name)}}}^^xsd:{prop.datatype}"
    columns = ", ".join(["id"] + [snake(p.name) for p in props] + PROV_COLUMNS)
    return [
        _block(f"n_{t}", f"{target} ; {PROV_TARGET}", f"SELECT {columns} FROM {table}"),
        _block(f"n_{t}_valid_to", f"id:{t}/{{id}} ifp:recValidTo {{valid_to}}^^xsd:date",
               f"SELECT id, valid_to FROM {table} WHERE valid_to IS NOT NULL"),
    ]


def _edge_blocks(prefix: str, onto, name: str, table: str, weight: bool) -> list[str]:
    relation = onto.relations[name]
    r = snake(name)
    src, dst = f"id:{snake(relation.domain)}/{{src_id}}", f"id:{snake(relation.range)}/{{dst_id}}"
    link = f"id:link/{r}/{{src_id}}/{{dst_id}}"
    weight_target = " ; ifp:weight {weight}^^xsd:double" if weight else ""
    weight_column = ", weight" if weight else ""
    blocks = [
        _block(f"{prefix}{r}", f"{src} ifp:{name} {dst}", f"SELECT src_id, dst_id FROM {table}"),
        _block(f"{prefix}{r}_link",
               f"{link} a ifp:Link ; ifp:linkRelation ifp:{name} ; ifp:linkFrom {src} ; ifp:linkTo {dst}"
               f"{weight_target} ; {PROV_TARGET}",
               f"SELECT src_id, dst_id{weight_column}, source, valid_from, known_at FROM {table}"),
    ]
    for attribute in relation.attributes:
        column = snake(attribute.name)
        blocks.append(_block(f"{prefix}{r}_link_{column}",
                             f"{link} ifp:{attribute.name} {{{column}}}^^xsd:{attribute.datatype}",
                             f"SELECT src_id, dst_id, {column} FROM {table} WHERE {column} IS NOT NULL"))
    blocks.append(_block(f"{prefix}{r}_link_valid_to", f"{link} ifp:recValidTo {{valid_to}}^^xsd:date",
                         f"SELECT src_id, dst_id, valid_to FROM {table} WHERE valid_to IS NOT NULL"))
    return blocks


def contract_mapping(view) -> str:
    """The mapping of one contract over the build tables of its projection."""
    blocks = [_block("build_identity",
                     "id:build/{build_id} a ifp:Build ; ifp:buildId {build_id}^^xsd:string ; "
                     "ifp:buildProjection {projection}^^xsd:string ; ifp:buildWallScope {wall_scope}^^xsd:string ; "
                     "ifp:buildRegion {region}^^xsd:string",
                     f'SELECT build_id, projection, wall_scope, region FROM {SCHEMA_TOKEN}."build_identity"')]
    for cls in view.classes:
        blocks += _node_blocks(cls, view.props(cls), f'{SCHEMA_TOKEN}."n_{snake(cls)}"')
    for name in view.relations:
        blocks += _edge_blocks("e_", view.onto, name, f'{SCHEMA_TOKEN}."e_{snake(name)}"', weight=True)
    return _document(blocks)


def steward_mapping(onto) -> str:
    """Every class and relation over the steward lenses (no build identity, no weight)."""
    blocks = []
    for cls in onto.classes:
        blocks += _node_blocks(cls, onto.props(cls), f'"stwl"."{snake(cls)}"')
    for name in onto.relations:
        blocks += _edge_blocks("rel_", onto, name, f'"stwl"."rel_{snake(name)}"', weight=False)
    return _document(blocks)


def steward_lenses(onto) -> dict:
    """One Ontop 5.5.0 BasicLens per stw view: `baseRelation` and `columns` are required by Ontop
    (it stops with a NullPointerException in JsonBasicLens without them); no column is added or hidden."""
    relations = []
    for table in record_tables(onto):
        not_null = list(table.keys) + [c for c, _, required in table.columns if required] + PROV_COLUMNS
        relations.append({
            "baseRelation": ['"stw"', f'"{table.short}"'],
            "columns": {"added": [], "hidden": []},
            "name": ['"stwl"', f'"{table.short}"'],
            "nonNullConstraints": {"added": [f'"{c}"' for c in not_null]},
            "type": "BasicLens",
            "uniqueConstraints": {"added": [{"determinants": [f'"{k}"' for k in table.keys],
                                             "name": f"{table.short}_uq"}]},
        })
    return {"relations": relations}


def ontology_ttl(onto, classes: list, relations: list, properties: set, attributes: set, build: bool) -> str:
    """The class hierarchy and the terms Ontop loads for one mapping."""
    lines = ["@prefix ifp: <https://ifp.example/ontology#> .",
             "@prefix owl: <http://www.w3.org/2002/07/owl#> .",
             "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .",
             "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .",
             "",
             "<https://ifp.example/ontology> a owl:Ontology ;",
             f'    owl:versionInfo "{onto.version}" .',
             ""]
    platform_classes = ["Build", "Link"] if build else ["Link"]
    for cls in sorted(set(classes) | set(platform_classes)):
        item = onto.classes.get(cls)
        parents = [p for p in (item.superclasses if item else []) if p in classes]
        extra = "".join(f" ;\n    rdfs:subClassOf ifp:{p}" for p in parents)
        lines.append(f"ifp:{cls} a owl:Class{extra} .")
    lines.append("")
    for name in sorted(relations):
        relation = onto.relations[name]
        lines.append(f"ifp:{name} a owl:ObjectProperty ; rdfs:domain ifp:{relation.domain} ; rdfs:range ifp:{relation.range} .")
    for name in ("linkFrom", "linkRelation", "linkTo"):
        lines.append(f"ifp:{name} a owl:ObjectProperty ; rdfs:domain ifp:Link .")
    lines.append("")
    platform = {"recKnownAt": "dateTime", "recSource": "string", "recValidFrom": "date", "recValidTo": "date"}
    if build:
        platform.update({"buildId": "string", "buildProjection": "string", "buildRegion": "string",
                         "buildWallScope": "string", "weight": "double"})
    datatypes = {name: onto.properties[name].datatype for name in properties}
    for name in attributes:
        datatypes[name] = onto.datatype_of(name)
    datatypes.update(platform)
    for name in sorted(datatypes):
        lines.append(f"ifp:{name} a owl:DatatypeProperty ; rdfs:range xsd:{datatypes[name]} .")
    return "\n".join(lines) + "\n"
