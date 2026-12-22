"""One agent contract: compiled templates (7.5), Ontop mapping (7.3), builder plan (7.6) and the
compiled contract (7.10)."""

from __future__ import annotations

import hashlib
import re

from rdflib.plugins.sparql.parser import parseQuery

from .model import SQL_TYPE, Agent, CompileError, Ontology, local, snake

PLATFORM_SLOTS = ["_build_id", "_projection", "_wall_scope", "_region"]
IDENTITY_LINE = ("?_build a ifp:Build ; ifp:buildId {{_build_id}} ; ifp:buildProjection {{_projection}} ; "
                 "ifp:buildWallScope {{_wall_scope}} ; ifp:buildRegion {{_region}} .")
PROV_VARS = "?_prov_source ?_prov_valid_from ?_prov_valid_to ?_prov_known_at"
XSD_PREFIX = "PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>"
LINK_TERMS = {"Link", "linkRelation", "linkFrom", "linkTo", "weight", "Build", "buildId", "buildProjection",
              "buildWallScope", "buildRegion", "recSource", "recValidFrom", "recValidTo", "recKnownAt"}
FORBIDDEN = [(re.compile(r"\bLIMIT\b|\bOFFSET\b", re.I), "LIMIT or OFFSET"),
             (re.compile(r"\bSERVICE\b", re.I), "SERVICE"), (re.compile(r"\bFROM\b", re.I), "FROM"),
             (re.compile(r"\bGRAPH\b", re.I), "GRAPH"), (re.compile(r"SELECT\s+(DISTINCT\s+)?\*", re.I), "SELECT *"),
             (re.compile(r"\b(INSERT|DELETE|LOAD|CLEAR|DROP|CREATE)\b", re.I), "an update"),
             (re.compile(r"[\w>)]\s*[*+]\s*[\s;.]"), "a path of unknown length")]


class ContractView:
    """The terms of one contract: classes, relations, and the properties of each class."""

    def __init__(self, onto: Ontology, contract: dict):
        self.onto = onto
        terms = contract["terms"]
        self.classes = sorted(local(c) for c in terms["classes"])
        self.relations = sorted(local(r) for r in terms["relations"])
        narrowed = {local(k): [local(p) for p in v] for k, v in (terms.get("properties") or {}).items()}
        self.narrowed = narrowed
        for term in self.classes:
            if term not in onto.classes:
                raise CompileError("contract", "unknown_term", f"ifp:{term} is not a class of the ontology")
        for term in self.relations:
            if term not in onto.relations:
                raise CompileError("contract", "unknown_term", f"ifp:{term} is not a relation of the ontology")

    def props(self, cls: str) -> list:
        allowed = self.narrowed.get(cls)
        return [p for p in self.onto.class_props(cls) if allowed is None or p.name in allowed]

    def all_props(self) -> set:
        return {p.name for cls in self.classes for p in self.props(cls)}

    def attributes(self) -> set:
        return {a.name for r in self.relations for a in self.onto.relations[r].attributes}


# --------------------------------------------------------------------------- templates (7.5)

def _strip_comments(text: str) -> list:
    return [line for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]


def _normalise(lines: list) -> list:
    """Collapse white space, join continued triples (a line ending with ; or ,), indent by depth."""
    joined, current = [], ""
    for raw in lines:
        line = " ".join(raw.split())
        current = f"{current} {line}" if current else line
        if not current.endswith((";", ",")):
            joined.append(current)
            current = ""
    if current:
        joined.append(current)
    out, depth = [], 0
    for line in joined:
        if line.startswith("}"):
            depth -= 1
        out.append("  " * max(depth, 0) + line)
        depth += line.count("{") - line.count("}") + (1 if line.startswith("}") else 0)
    return out


def compile_template(view: ContractView, contract: str, version: str, tpl) -> dict:
    spec = tpl.spec
    src = f"agents/{contract}/templates/{tpl.operation}"
    try:
        parseQuery(tpl.rq)
    except Exception as exc:
        raise CompileError(src + ".rq", "forbidden_sparql", f"the query does not parse ({type(exc).__name__})")
    body = "\n".join(_strip_comments(tpl.rq))
    for pattern, what in FORBIDDEN:
        if pattern.search(body):
            raise CompileError(src + ".rq", "forbidden_sparql", f"the template uses {what}")
    allowed = set(view.classes) | set(view.relations) | view.all_props() | view.attributes() | LINK_TERMS
    for term in sorted(set(re.findall(r"\bifp:(\w+)", body))):
        if term not in allowed:
            raise CompileError(src + ".rq", "term_outside_contract", f"ifp:{term} is not a term of the contract")
    params = spec.get("parameters") or []
    names = {p["name"] for p in params}
    used = set(re.findall(r"\?_p_(\w+)", body))
    if names != used:
        raise CompileError(src + ".yaml", "parameter_mismatch", "declared parameters and ?_p_ variables differ")
    aggregate = bool(spec.get("aggregate"))
    result = spec["result"]
    if not aggregate and not re.search(r"ORDER BY", body):
        raise CompileError(src + ".rq", "forbidden_sparql", "a SELECT template ends with an ORDER BY")

    lines = _normalise(_strip_comments(tpl.rq))
    lines = [re.sub(r"\?_p_(\w+)", r"{{\1}}", line) for line in lines]
    if not any(line.startswith("PREFIX xsd:") for line in lines):
        at = max(i for i, line in enumerate(lines) if line.startswith("PREFIX"))
        lines.insert(at + 1, XSD_PREFIX)
    where = next(i for i, line in enumerate(lines) if line.lstrip().startswith("WHERE") and line.endswith("{"))
    depth, close = 0, None
    for i in range(where, len(lines)):
        depth += lines[i].count("{") - lines[i].count("}")
        if depth == 0:
            close = i
            break
    prov = result.get("provenance_of")
    if prov and not aggregate:
        sel = next(i for i, line in enumerate(lines) if line.startswith("SELECT"))
        lines[sel] = lines[sel] + " " + PROV_VARS
        lines[close:close] = [f"  ?{prov} ifp:recSource ?_prov_source ; ifp:recValidFrom ?_prov_valid_from ; "
                              f"ifp:recKnownAt ?_prov_known_at .",
                              f"  OPTIONAL {{ ?{prov} ifp:recValidTo ?_prov_valid_to }}"]
    lines.insert(where + 1, "  " + IDENTITY_LINE)
    lines.append(f"LIMIT {int(result['limit']) + 1}")

    columns = []
    for col in result["columns"]:
        item = {"name": col["name"], "var": col["var"], "type": col["type"]}
        if col["type"] == "decimal":
            scale = col.get("scale")
            if scale is None:
                bound = re.findall(r"ifp:(\w+)\s+\?" + re.escape(col["var"]) + r"\b", body)
                scales = {view.onto.scale_of(term) for term in bound} - {None}
                if len(scales) != 1:
                    raise CompileError(src + ".yaml", "missing_scale", f"the decimal column {col['name']} has no scale")
                scale = scales.pop()
            item["scale"] = int(scale)
        if col["type"] == "enum" and "values" in col:
            item["values"] = list(col["values"])
        columns.append(item)
    subject = result["subject"]
    out_params = []
    for p in params:
        item = {"name": p["name"], "encoder": p["type"], "required": bool(p.get("required", False))}
        if p["type"] == "entity":
            item["class"] = snake(local(p["class"]))
        for key in ("values", "max_length", "minimum", "maximum"):
            if key in p:
                item[key] = p[key]
        out_params.append(item)
    return {
        "contract": contract,
        "operation": tpl.operation,
        "version": str(spec.get("version", version)),
        "kind": "graph",
        "aggregate": aggregate,
        "identity_check": True,
        "parameters": out_params,
        "platform_slots": PLATFORM_SLOTS,
        "sparql": "\n".join(lines),
        "result": {
            "subject": {"var": None if aggregate else subject.get("var"),
                        "class": None if aggregate else subject.get("class"),
                        "label": subject.get("label")},
            "columns": columns,
            "statement": result["statement"],
            "limit": int(result["limit"]),
        },
        "source_sha256": "sha256:" + hashlib.sha256(tpl.source_bytes).hexdigest(),
    }


IDENTITY_PROBE = {
    "operation": "_identity_probe",
    "platform_slots": PLATFORM_SLOTS,
    "sparql": "PREFIX ifp: <https://ifp.example/ontology#>\nASK { " + IDENTITY_LINE + " }",
    "sql": "SELECT build_id, projection, wall_scope, region FROM build_identity",
}


# --------------------------------------------------------------------------- Ontop mapping (7.3)

PREFIXES = ("[PrefixDeclaration]\n"
            "ifp:    https://ifp.example/ontology#\n"
            "id:     https://ifp.example/id/\n"
            "xsd:    http://www.w3.org/2001/XMLSchema#\n")
PROV_TARGET = ("ifp:recSource {source}^^xsd:string ; ifp:recValidFrom {valid_from}^^xsd:date ; "
               "ifp:recKnownAt {known_at}^^xsd:dateTime")


def _mapping(mid: str, target: str, source: str) -> str:
    return f"mappingId   {mid}\ntarget      {target} .\nsource      {source}\n"


def ontop_mapping(view: ContractView) -> str:
    schema = '"__BUILD_SCHEMA__"'
    blocks = [_mapping("build_identity",
                       "id:build/{build_id} a ifp:Build ; ifp:buildId {build_id}^^xsd:string ; "
                       "ifp:buildProjection {projection}^^xsd:string ; ifp:buildWallScope {wall_scope}^^xsd:string ; "
                       "ifp:buildRegion {region}^^xsd:string",
                       f'SELECT build_id, projection, wall_scope, region FROM {schema}."build_identity"')]
    for cls in view.classes:
        t = snake(cls)
        table = f'{schema}."n_{t}"'
        props = view.props(cls)
        required = [p for p in props if p.required]
        target = f"id:{t}/{{id}} a ifp:{cls}"
        for p in required:
            target += f" ; ifp:{p.name} {{{snake(p.name)}}}^^xsd:{p.datatype}"
        cols = ", ".join(["id"] + [snake(p.name) for p in required] + ["source", "valid_from", "known_at"])
        blocks.append(_mapping(f"n_{t}", f"{target} ; {PROV_TARGET}", f"SELECT {cols} FROM {table}"))
        for p in [p for p in props if not p.required] + [None]:
            col, term, dt = ("valid_to", "recValidTo", "date") if p is None else (snake(p.name), p.name, p.datatype)
            blocks.append(_mapping(f"n_{t}_{col}", f"id:{t}/{{id}} ifp:{term} {{{col}}}^^xsd:{dt}",
                                   f"SELECT id, {col} FROM {table} WHERE {col} IS NOT NULL"))
    for name in view.relations:
        rel = view.onto.relations[name]
        r = snake(name)
        table = f'{schema}."e_{r}"'
        src, dst = f"id:{snake(rel.domain)}/{{src_id}}", f"id:{snake(rel.range)}/{{dst_id}}"
        link = f"id:link/{r}/{{src_id}}/{{dst_id}}"
        blocks.append(_mapping(f"e_{r}", f"{src} ifp:{name} {dst}", f"SELECT src_id, dst_id FROM {table}"))
        blocks.append(_mapping(
            f"e_{r}_link",
            f"{link} a ifp:Link ; ifp:linkRelation ifp:{name} ; ifp:linkFrom {src} ; ifp:linkTo {dst} ; "
            f"ifp:weight {{weight}}^^xsd:double ; {PROV_TARGET}",
            f"SELECT src_id, dst_id, weight, source, valid_from, known_at FROM {table}"))
        for a in rel.attributes:
            col = snake(a.name)
            blocks.append(_mapping(f"e_{r}_link_{col}", f"{link} ifp:{a.name} {{{col}}}^^xsd:{a.datatype}",
                                   f"SELECT src_id, dst_id, {col} FROM {table} WHERE {col} IS NOT NULL"))
        blocks.append(_mapping(f"e_{r}_link_valid_to", f"{link} ifp:recValidTo {{valid_to}}^^xsd:date",
                               f"SELECT src_id, dst_id, valid_to FROM {table} WHERE valid_to IS NOT NULL"))
    return PREFIXES + "\n[MappingDeclaration] @collection [[\n" + "\n".join(blocks) + "]]\n"


def ontop_ontology(view: ContractView) -> str:
    lines = ["@prefix ifp: <https://ifp.example/ontology#> .",
             "@prefix owl: <http://www.w3.org/2002/07/owl#> .",
             "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .", "",
             "<https://ifp.example/ontology> a owl:Ontology .", ""]
    classes = sorted(set(view.classes) | {"Build", "Link"})
    objects = sorted(set(view.relations) | {"linkRelation", "linkFrom", "linkTo"})
    data = sorted(view.all_props() | view.attributes() |
                  {"buildId", "buildProjection", "buildWallScope", "buildRegion", "weight",
                   "recSource", "recValidFrom", "recValidTo", "recKnownAt"})
    lines += [f"ifp:{c} a owl:Class ." for c in classes]
    for name in objects:
        rel = view.onto.relations.get(name)
        extra = f" ; rdfs:domain ifp:{rel.domain} ; rdfs:range ifp:{rel.range}" if rel else ""
        lines.append(f"ifp:{name} a owl:ObjectProperty{extra} .")
    lines += [f"ifp:{d} a owl:DatatypeProperty ." for d in data]
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- builder plan (7.6)

def _col(p) -> dict:
    item = {"name": snake(p.name), "type": SQL_TYPE[p.datatype]}
    if p.datatype == "decimal":
        item["scale"] = p.scale
    return item


def _step(view: ContractView, term: str) -> dict:
    reverse = term.startswith("^")
    name = local(term.lstrip("^"))
    if name not in view.relations:
        raise CompileError("projection", "chain_rule", f"{term} is not a relation of the projection")
    return {"edge": f"e_{snake(name)}", "reverse": reverse}


def builder_plan(view: ContractView, projection: dict, products: list, caps: dict) -> dict:
    if int(projection["row_cap"]) > int(caps["build_row_cap"]):
        raise CompileError("projection", "row_cap_too_high", "row_cap is above caps.build_row_cap")
    tables = set()
    nodes = []
    for entry in projection["nodes"]:
        cls = local(entry["class"])
        if cls not in view.classes:
            raise CompileError("projection", "term_outside_contract", f"ifp:{cls} is not in the contract")
        tables.add(f"rec.{snake(cls)}")
        nodes.append({"class": f"ifp:{cls}", "record_table": f"rec.{snake(cls)}", "build_table": f"n_{snake(cls)}",
                      "columns": [_col(p) for p in view.props(cls)]})
    edges = []
    for entry in projection["edges"]:
        name = local(entry["relation"])
        if name not in view.relations:
            raise CompileError("projection", "term_outside_contract", f"ifp:{name} is not in the contract")
        rel = view.onto.relations[name]
        tables.add(f"rec.rel_{snake(name)}")
        weight = dict(entry["weight"])
        if weight["kind"] == "attribute":
            owner, prop = weight["source"].split(".")
            owner_table = f"n_{snake(owner)}" if owner[0].isupper() else f"e_{snake(name)}"
            weight = {"kind": "attribute", "table": owner_table, "column": snake(prop), "scale": str(weight["scale"])}
        edge = {"relation": f"ifp:{name}", "record_table": f"rec.rel_{snake(name)}", "build_table": f"e_{snake(name)}",
                "from": f"n_{snake(rel.domain)}", "to": f"n_{snake(rel.range)}", "weight": weight}
        if rel.attributes:
            edge["attributes"] = [_col(a) for a in rel.attributes]
        edges.append(edge)
    chains = []
    for chain in projection.get("chains") or []:
        steps = [_step(view, term) for term in chain["path"]]
        depth = int(chain["depth"])
        if not 1 <= depth <= min(len(steps), int(caps["chain_depth_cap"])) or \
                chain["combine"] not in ("product", "min", "max", "sum"):
            raise CompileError("projection", "chain_rule", f"chain {chain['name']} breaks the chain rule")
        chains.append({"name": chain["name"], "table": f"reach_{chain['name']}", "depth": depth,
                       "combine": chain["combine"], "steps": steps})
    derived = [{"name": d["name"], "table": f"d_{d['name']}", "algorithm": d["algorithm"],
                "between": f"n_{snake(local(d['between']))}", "via": f"reach_{d['via']}", "top_k": int(d["top_k"])}
               for d in projection.get("derived_edges") or []]
    scores = [{"metric": s["metric"], "nodes": [f"n_{snake(local(n))}" for n in s["nodes"]],
               "edges": [f"e_{snake(local(e))}" for e in s["edges"]]} for s in projection.get("scores") or []]
    chunks = []
    for chunk in projection.get("chunks") or []:
        refs = []
        for rel_name in re.findall(r"\{(\w+)\.\w+\}", chunk["text"]):
            refs.append([_step(view, rel_name)])
        for path in chunk.get("refs") or []:
            refs.append([_step(view, term) for term in path])
        chunks.append({"profile": chunk["profile"], "subject": f"n_{snake(local(chunk['subject']))}",
                       "text": chunk["text"], "refs": refs})
    series = []
    kinds = set()
    for s in projection.get("series") or []:
        if s["kind"] not in ("eod_close", "factor_return", "macro_value"):
            raise CompileError("projection", "stream_source_in_plan", f"series kind {s['kind']} is not allowed")
        kinds.add(s["kind"])
        series.append({"kind": s["kind"], "subject_table": f"n_{snake(local(s['subjects']))}",
                       "window_days": int(s["window_days"])})
    sources = set()
    for product in products:
        if product.product["ingest"]["mode"] != "batch":
            continue
        for obj in (product.mapping.get("objects") or {}).values():
            for ent in obj.get("entities") or []:
                if f"rec.{snake(local(ent['class']))}" in tables:
                    sources.add(product.id)
            for rel in obj.get("relations") or []:
                if f"rec.rel_{snake(local(rel['relation']))}" in tables:
                    sources.add(product.id)
            for s in obj.get("series") or []:
                if s["kind"] in kinds:
                    sources.add(product.id)
    return {"projection": projection["projection"], "version": str(projection["version"]),
            "row_cap": int(projection["row_cap"]), "sources": sorted(sources), "nodes": nodes, "edges": edges,
            "chains": chains, "derived_edges": derived, "scores": scores, "chunks": chunks, "series": series,
            "extraction": {"enabled": bool((projection.get("extraction") or {}).get("enabled", False))}}


# --------------------------------------------------------------------------- compiled contract (7.10)

def compiled_contract(agent: Agent, view: ContractView, templates: list) -> dict:
    c = agent.contract
    declared = sorted(c["operations"])
    found = sorted(t.operation for t in agent.templates)
    if declared != found:
        raise CompileError(f"agents/{agent.name}/contract.yaml", "unknown_operation",
                           "the operations and the templates of the contract differ")
    return {
        "agent": c["caller"].get("agent"),
        "caller": dict(c["caller"]),
        "contract": c["contract"],
        "description": agent.agent.get("description"),
        "display_name": agent.agent.get("display_name"),
        "guarantees": {"max_build_age_hours": int(c["guarantees"]["max_build_age_hours"]),
                       "min_quality_score": str(c["guarantees"]["min_quality_score"])},
        "max_steps": agent.agent.get("max_steps"),
        "operations": sorted(({"aggregate": bool(t.spec.get("aggregate")), "name": t.operation,
                               "summary": t.spec.get("summary")} for t in agent.templates), key=lambda o: o["name"]),
        "owner": c["owner"],
        "platform_operations": sorted(c.get("platform_operations") or []),
        "projection": c["projection"],
        "purpose": c["purpose"],
        "surface": c["surface"],
        "terms": {"classes": [f"ifp:{x}" for x in view.classes],
                  "properties": {f"ifp:{k}": sorted(f"ifp:{p}" for p in v) for k, v in sorted(view.narrowed.items())},
                  "relations": [f"ifp:{x}" for x in view.relations]},
        "version": str(c["version"]),
    }
