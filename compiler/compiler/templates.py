"""Query templates: check them against their contract and compile them (generated-layout.md,
sections 4.4 and 7.5).

The compiler inserts the build-identity check and the provenance pattern itself. A template
that writes either of them is refused (code forbidden_sparql); so is a template whose own
identity check differs from the compiler's, and the compiled form always carries the
compiler's (fix D1).
"""

from __future__ import annotations

import re

from rdflib import Literal, URIRef, Variable
from rdflib.namespace import RDF, XSD

from . import sparql
from .common import COLUMN_TYPE, IFP_NS, snake, term_name
from .ontology import Ontology

PLATFORM_SLOTS = ["_build_id", "_projection", "_wall_scope", "_region"]
IDENTITY_LINE = ("?_build a ifp:Build ; ifp:buildId {{_build_id}} ; ifp:buildProjection {{_projection}} ; "
                 "ifp:buildWallScope {{_wall_scope}} ; ifp:buildRegion {{_region}} .")
PROV_VARS = ["_prov_source", "_prov_valid_from", "_prov_valid_to", "_prov_known_at"]
XSD_PREFIX = "PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>"
IDENTITY_PROBE = {
    "operation": "_identity_probe",
    "platform_slots": PLATFORM_SLOTS,
    "sparql": "PREFIX ifp: <https://ifp.example/ontology#>\nASK { " + IDENTITY_LINE + " }",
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

LINK_TERMS = {"Link", "linkRelation", "linkFrom", "linkTo", "weight"}
COMPILER_TERMS = {"Build", "buildId", "buildProjection", "buildWallScope", "buildRegion",
                  "recSource", "recValidFrom", "recValidTo", "recKnownAt"}
PARAMETER_TYPES = ("entity", "string", "integer", "decimal", "date", "dateTime", "boolean", "enum")
COLUMN_TYPES = ("entity", "string", "integer", "decimal", "date", "dateTime", "boolean", "enum")
TOTAL_COLUMN_TYPES = ("integer", "decimal", "boolean", "enum")
PLACEHOLDER_RE = re.compile(r"\{([^{}]*)\}")
XSD_BY_LITERAL = {XSD.string: "string", XSD.integer: "integer", XSD.decimal: "decimal", XSD.boolean: "boolean",
                  XSD.date: "date", XSD.dateTime: "dateTime"}


def ifp(name: str) -> URIRef:
    return URIRef(IFP_NS + name)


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


# --- Types read off a query ---------------------------------------------------------------------


def _value_types(onto: Ontology) -> dict:
    """Term name of a value property or attribute -> the column types it can give."""
    out = {}
    for cls in onto.classes:
        for prop in onto.props(cls):
            out.setdefault(prop.name, set()).add(COLUMN_TYPE[prop.datatype])
    for relation in onto.relations.values():
        for attribute in relation.attributes:
            out.setdefault(attribute.name, set()).add(COLUMN_TYPE[attribute.datatype])
    return out


def _address_name(address) -> str | None:
    text = str(address)
    return text[len(IFP_NS):] if text.startswith(IFP_NS) else None


def variable_types(onto: Ontology, query: sparql.Query, spec: dict) -> dict:
    out: dict[str, set] = {}
    value_types = _value_types(onto)

    def add(name, kinds):
        before = len(out.setdefault(name, set()))
        out[name] |= set(kinds)
        return len(out[name]) != before

    for parameter in spec.get("parameters") or []:
        add(f"_p_{parameter.get('name')}", {parameter.get("type")})
    for subject, predicate, value in query.triples:
        if isinstance(subject, Variable):
            add(str(subject), {"entity"})
        if not isinstance(value, Variable):
            continue
        name = _address_name(predicate)
        if name in onto.relations or name in ("linkFrom", "linkTo"):
            add(str(value), {"entity"})
        elif name in value_types:
            add(str(value), value_types[name])
    for name in query.counts:
        add(name, {"integer"})
    changed = True
    while changed:
        changed = False
        for name, source in query.binds:
            if isinstance(source, Variable) and str(source) in out:
                changed = add(name, out[str(source)]) or changed
            elif isinstance(source, Literal) and source.datatype in XSD_BY_LITERAL:
                changed = add(name, {XSD_BY_LITERAL[source.datatype]}) or changed
            elif isinstance(source, Literal) and source.datatype is None and source.language is None:
                changed = add(name, {"string", "enum"}) or changed
    return out


def variable_scales(onto: Ontology, query: sparql.Query) -> dict:
    out: dict[str, set] = {}
    for _, predicate, value in query.triples:
        name = _address_name(predicate)
        if isinstance(value, Variable) and name is not None and onto.scale_of(name) is not None:
            out.setdefault(str(value), set()).add(onto.scale_of(name))
    changed = True
    while changed:
        changed = False
        for name, source in query.binds:
            if isinstance(source, Variable) and str(source) in out:
                before = len(out.setdefault(name, set()))
                out[name] |= out[str(source)]
                changed = changed or len(out[name]) != before
    return out


def column_scale(onto: Ontology, query: sparql.Query, column: dict) -> int | None:
    if "scale" in column:
        return int(column["scale"])
    found = variable_scales(onto, query).get(column.get("var"), set())
    return next(iter(found)) if len(found) == 1 else None


def subject_classes(query: sparql.Query, spec: dict, name: str) -> set:
    found = {_address_name(v) for s, p, v in query.triples if p == RDF.type and s == Variable(name)}
    blanks = {f"_p_{p.get('name')}": term_name(p.get("class")) for p in spec.get("parameters") or []
              if p.get("type") == "entity"}
    if name in blanks:
        found.add(blanks[name])
    for variable, source in query.binds:
        if variable == name and isinstance(source, Variable) and str(source) in blanks:
            found.add(blanks[str(source)])
    return found - {None}


def typed_classes(query: sparql.Query, spec: dict) -> dict:
    out: dict[str, set] = {}
    for subject, predicate, value in query.triples:
        if predicate == RDF.type and isinstance(subject, Variable) and isinstance(value, URIRef):
            out.setdefault(str(subject), set()).add(_address_name(value))
    for parameter in spec.get("parameters") or []:
        if parameter.get("type") == "entity" and term_name(parameter.get("class")):
            out.setdefault(f"_p_{parameter['name']}", set()).add(term_name(parameter["class"]))
    return out


# --- Checks ------------------------------------------------------------------------------------


def _query_terms(view: ContractView, query: sparql.Query) -> list:
    out = []
    onto = view.onto
    attribute_names = onto.attribute_names()
    for address in sorted(query.addresses, key=str):
        if address == RDF.type or str(address).startswith(str(XSD)):
            continue
        name = _address_name(address)
        if name is None:
            out.append(("term_outside_contract", f"<{address}> is not a term of the contract"))
        elif name in COMPILER_TERMS:
            out.append(("forbidden_sparql", f"ifp:{name}: a hand-written build-identity check or provenance pattern "
                                            "differs from the compiler's, which inserts both itself"))
        elif name in LINK_TERMS or view.holds(name):
            continue
        elif name in onto.classes or name in onto.relations or name in onto.properties or name in attribute_names:
            out.append(("term_outside_contract", f"ifp:{name} is not a term of the contract"))
        else:
            out.append(("unknown_term", f"ifp:{name} is not in the ontology"))
    return out


def _property_reads(view: ContractView, query: sparql.Query, spec: dict) -> list:
    out = []
    types = typed_classes(query, spec)
    seen = set()
    for subject, predicate, _ in query.triples:
        name = _address_name(predicate)
        if not isinstance(subject, Variable) or name not in view.onto.properties:
            continue
        found = types.get(str(subject), set()) - {"Link", None}
        if not found or (str(subject), name) in seen:
            continue
        seen.add((str(subject), name))
        if not any(name in view.has(cls) for cls in found):
            shown = " or ".join(sorted(f"ifp:{c}" for c in found))
            out.append(("term_outside_contract", f"?{subject} is a {shown}; the contract has no ifp:{name} for that class"))
    return out


def check(view: ContractView, operation: str, text: str, spec: dict) -> list[tuple[str, str]]:
    """Every rule for one template: the .rq file, the .yaml file and how they fit."""
    out = []
    onto = view.onto
    if spec.get("operation") != operation:
        out.append(("parameter_mismatch", f"operation is {spec.get('operation')!r}, the file is {operation}.yaml"))
    if operation.endswith("__other_region"):
        out.append(("aggregate_rule", "an operation name must not end in __other_region"))
    for key in ("summary", "result", "parameters", "aggregate"):
        if key not in spec:
            out.append(("parameter_mismatch", f"the .yaml file needs the key {key}"))
    if "cross_region" in spec and (spec.get("cross_region") is not False or not spec.get("aggregate")):
        # generated-layout.md 4.4 (branch 39): a total that stays in its cell says cross_region: false
        out.append(("aggregate_rule", "cross_region is only written as false, and only on a total (aggregate: true)"))
    if out:
        return out
    params = spec.get("parameters") or []
    for parameter in params:
        if parameter.get("type") not in PARAMETER_TYPES:
            out.append(("parameter_mismatch", f"parameter {parameter.get('name')}: the type {parameter.get('type')!r} "
                                              f"is not one of {', '.join(PARAMETER_TYPES)} (a blank needs a declared type)"))
        if parameter.get("type") == "enum" and not parameter.get("values"):
            out.append(("parameter_mismatch", f"parameter {parameter.get('name')}: an enum states its values"))
    for column in spec["result"].get("columns") or []:
        if column.get("type") not in COLUMN_TYPES:
            out.append(("column_type", f"column {column.get('name')}: the type {column.get('type')!r} is unknown"))
    if out:
        return out

    query, findings = sparql.parse(text)
    out += findings
    if query is None:
        return out
    out += sparql.form_findings(query)
    out += _query_terms(view, query)
    out += _property_reads(view, query, spec)
    total = bool(spec["aggregate"])
    if not total and query.outer_total:
        out.append(("forbidden_sparql", "a template with aggregate: false has no GROUP BY and no aggregate "
                                        "function outside the sub-query"))

    declared = [p.get("name") for p in params]
    blanks = {name[3:] for name in query.variables if name.startswith("_p_")}
    if len(set(declared)) != len(declared):
        out.append(("parameter_mismatch", "a parameter is declared twice"))
    for name in sorted(blanks - set(declared)):
        out.append(("parameter_mismatch", f"?_p_{name} is not a declared parameter (a blank needs a declared type)"))
    for name in sorted(set(declared) - blanks):
        out.append(("parameter_mismatch", f"the parameter {name} is not used in the query"))
    for parameter in params:
        if parameter.get("type") == "entity" and term_name(parameter.get("class")) not in view.classes:
            out.append(("term_outside_contract",
                        f"parameter {parameter.get('name')}: {parameter.get('class')} is not a class of the contract"))

    result = spec["result"]
    subject = result.get("subject") or {}
    subject_var = subject.get("var")
    provenance_var = result.get("provenance_of")
    if total:
        if "var" in subject or "class" in subject:
            out.append(("aggregate_rule", "a total names no entity: result.subject has a label only"))
        if provenance_var is not None:
            out.append(("aggregate_rule", "a total has no provenance_of: it is not the fact of one record"))
    else:
        if "var" not in subject or "class" not in subject:
            out.append(("subject_class", "result.subject needs var and class"))
        if provenance_var is None:
            out.append(("parameter_mismatch", "result.provenance_of is missing"))
    if "class" in subject and term_name(subject["class"]) not in view.classes:
        out.append(("term_outside_contract", f"result.subject: {subject['class']} is not a class of the contract"))
    if "label" not in subject or "statement" not in result or "limit" not in result:
        out.append(("parameter_mismatch", "result needs subject.label, statement and limit"))
        return out

    columns = result.get("columns") or []
    if query.form == "SelectQuery" and query.selected:
        selected = set(query.selected)
        if len(selected) != len(query.selected):
            out.append(("parameter_mismatch", "a variable is selected twice"))
        wanted = []
        if subject_var is not None:
            wanted.append(("result.subject.var", subject_var))
        if provenance_var is not None:
            wanted.append(("result.provenance_of", provenance_var))
        anchors = len(wanted)
        wanted += [(f"column {c.get('name')}", c.get("var")) for c in columns]
        for where, name in wanted:
            if name not in selected:
                out.append(("parameter_mismatch", f"{where}: ?{name} is not selected by the query"))
        for where, name in wanted[:anchors]:
            if name in selected and name not in query.required:
                out.append(("parameter_mismatch", f"{where}: ?{name} is bound only inside OPTIONAL"))
        for where, sentence in (("result.statement", result["statement"]), ("result.subject.label", subject["label"])):
            for name in PLACEHOLDER_RE.findall(sentence):
                if name not in selected:
                    out.append(("parameter_mismatch", f"{where}: {{{name}}} is not selected by the query"))
        types = variable_types(onto, query, spec) if not findings else {}
        for column in columns:
            found = types.get(column.get("var"))
            if found and column["type"] not in found:
                out.append(("column_type", f"column {column['name']}: declared {column['type']}, but "
                                           f"?{column['var']} holds {' or '.join(sorted(found))}"))
            computed = not found and column.get("var") in selected and column.get("var") in {n for n, _ in query.binds}
            if column["type"] == "decimal" and column_scale(onto, query, column) is None and (
                    "decimal" in (found or ()) or computed):
                out.append(("missing_scale", f"column {column['name']}: ?{column['var']} is computed or bound to "
                                             "more than one property; state its scale"))
        if not findings and subject_var in selected and "class" in subject:
            if term_name(subject["class"]) not in subject_classes(query, spec, subject_var):
                out.append(("subject_class", f"result.subject: the query does not say that ?{subject_var} is a "
                                             f"{subject['class']} (write ?{subject_var} a {subject['class']}, or bind "
                                             "an entity parameter of that class)"))
        if not findings:
            entity_columns = {c.get("var") for c in columns if c.get("type") == "entity"}
            for parameter in params:
                if parameter.get("type") != "entity" or parameter.get("name") not in blanks:
                    continue
                shown = sparql.bound_from(query, f"_p_{parameter['name']}") & selected
                if not shown & (entity_columns | {subject_var}):
                    out.append(("parameter_mismatch", f"the entity parameter {parameter['name']} is not returned as "
                                                      "an entity column or as the subject"))
    names = [c.get("name") for c in columns]
    if len(set(names)) != len(names):
        out.append(("parameter_mismatch", "two columns have the same name"))
    for column in columns:
        if "values" in column and column["type"] != "enum":
            out.append(("column_type", f"column {column['name']}: only an enum column states values"))
        if "scale" in column and column["type"] != "decimal":
            out.append(("column_type", f"column {column['name']}: only a decimal column states a scale"))

    if total:
        group_size = [c for c in columns if c.get("name") == "group_size"]
        if not group_size or group_size[0].get("type") != "integer":
            out.append(("aggregate_rule", "an aggregate needs a column group_size of type integer"))
        for parameter in params:
            if parameter.get("type") not in ("enum", "boolean"):
                out.append(("aggregate_rule", f"an aggregate takes only enum or boolean parameters; "
                                              f"{parameter.get('name')} is {parameter.get('type')}"))
        if "GroupClause" not in query.names:
            out.append(("aggregate_rule", "an aggregate must group its rows (GROUP BY)"))
        for column in columns:
            if column.get("type") not in TOTAL_COLUMN_TYPES:
                out.append(("aggregate_rule", f"a total carries no record and no free text: column {column.get('name')} "
                                              f"is {column.get('type')}, not one of {', '.join(TOTAL_COLUMN_TYPES)}"))
            elif column.get("type") == "enum" and not column.get("values"):
                out.append(("aggregate_rule", f"a total states the values of an enum column: {column.get('name')} has none"))
        column_vars = {c.get("var") for c in columns}
        if query.form == "SelectQuery" and query.selected and set(query.selected) != column_vars:
            extra = sorted(set(query.selected) - column_vars)
            if extra:
                out.append(("aggregate_rule", f"a total returns exactly the variables of its columns; also selected: {extra}"))
        enum_vars = {c.get("var") for c in columns if c.get("type") == "enum"}
        for name in PLACEHOLDER_RE.findall(subject.get("label", "")):
            if name not in enum_vars:
                out.append(("aggregate_rule", f"the label of a total names enum columns only; {{{name}}} is not one"))
        for name in PLACEHOLDER_RE.findall(result.get("statement", "")):
            if name not in column_vars:
                out.append(("aggregate_rule", f"the statement of a total names columns only; {{{name}}} is not one"))
    elif any(c.get("name") == "group_size" for c in columns):
        out.append(("aggregate_rule", "a column group_size belongs to an aggregate only"))
    return out


# --- Compiling ---------------------------------------------------------------------------------


def _strip_comment(line: str) -> str:
    """A line without its comment: # at the start or after white space, outside a string."""
    in_string = None
    for index, char in enumerate(line):
        if in_string:
            if char == "\\":
                continue
            if char == in_string and line[index - 1] != "\\":
                in_string = None
        elif char in ('"', "'"):
            in_string = char
        elif char == "#" and (index == 0 or line[index - 1].isspace()):
            return line[:index]
    return line


def _collapse(line: str) -> str:
    """White space runs outside strings become one space."""
    out, in_string, space = [], None, False
    for index, char in enumerate(line.strip()):
        if in_string:
            out.append(char)
            if char == in_string and (index == 0 or line.strip()[index - 1] != "\\"):
                in_string = None
            continue
        if char in ('"', "'"):
            in_string = char
        if char.isspace():
            if not space:
                out.append(" ")
            space = True
            continue
        space = False
        out.append(char)
    return "".join(out)


def _braces(text: str):
    """(index, char) of every { and } outside strings and addresses."""
    in_string = None
    in_iri = False
    for index, char in enumerate(text):
        if in_string:
            if char == in_string and text[index - 1] != "\\":
                in_string = None
            continue
        if in_iri:
            if char == ">":
                in_iri = False
            continue
        if char in ('"', "'"):
            in_string = char
        elif char == "<" and index + 1 < len(text) and not text[index + 1].isspace() and text[index + 1] != "=":
            in_iri = True
        elif char in "{}":
            yield index, char


def _logical_lines(text: str) -> list[str]:
    raw = [_collapse(_strip_comment(line)) for line in text.splitlines()]
    raw = [line for line in raw if line]
    joined, current, in_select = [], "", False
    for line in raw:
        starts_select = line.upper().startswith("SELECT")
        if current and in_select and line.upper().startswith("WHERE"):
            joined.append(current)
            current, in_select = "", False
        if starts_select:
            in_select = True
        current = f"{current} {line}" if current else line
        if in_select:
            continue
        if not current.endswith((";", ",")):
            joined.append(current)
            current = ""
    if current:
        joined.append(current)
    return joined


def _indent(lines: list[str]) -> list[str]:
    out, depth = [], 0
    for line in lines:
        text = line.strip()
        if text.startswith("}"):
            depth -= 1
        out.append("  " * max(depth, 0) + text)
        opened = sum(1 for _, c in _braces(text) if c == "{")
        closed = sum(1 for _, c in _braces(text) if c == "}")
        depth += opened - closed + (1 if text.startswith("}") else 0)
    return out


def _outer_group(text: str) -> tuple[int, int]:
    """The positions of the { and } of the outermost WHERE group."""
    depth, start = 0, None
    for index, char in _braces(text):
        if char == "{":
            if depth == 0 and start is None:
                start = index
            depth += 1
        else:
            depth -= 1
            if depth == 0 and start is not None:
                return start, index
    raise ValueError("the query has no WHERE group")


def compile_sparql(text: str, spec: dict) -> str:
    """The compiled SPARQL of a template that passed check()."""
    result = spec["result"]
    total = bool(spec.get("aggregate"))
    body = "\n".join(_logical_lines(text))
    body = sparql.BLANK_RE.sub(lambda m: "{{" + m.group(1) + "}}", body)
    start, end = _outer_group(body)
    provenance = ""
    prov = result.get("provenance_of")
    if prov and not total:
        provenance = (f"\n?{prov} ifp:recSource ?_prov_source ; ifp:recValidFrom ?_prov_valid_from ; "
                      f"ifp:recKnownAt ?_prov_known_at .\nOPTIONAL {{ ?{prov} ifp:recValidTo ?_prov_valid_to }}")
    body = (body[:start + 1] + "\n" + IDENTITY_LINE + "\n" + body[start + 1:end].strip() + provenance + "\n"
            + body[end:])
    lines = [line.strip() for line in body.split("\n") if line.strip()]
    lines = _indent(lines)
    if not any(line.startswith("PREFIX xsd:") for line in lines):
        at = max(i for i, line in enumerate(lines) if line.startswith("PREFIX"))
        lines.insert(at + 1, XSD_PREFIX)
    if prov and not total:
        select = next(i for i, line in enumerate(lines) if line.upper().startswith("SELECT"))
        lines[select] = lines[select] + " " + " ".join(f"?{v}" for v in PROV_VARS)
    if any(line.upper().startswith("SELECT") for line in lines):
        lines.append(f"LIMIT {int(result['limit']) + 1}")
    return "\n".join(lines)


def compile_template(view: ContractView, contract: str, operation: str, text: str, spec: dict,
                     source_bytes: bytes) -> dict:
    from .common import sha256_hex

    query, _ = sparql.parse(text)
    total = bool(spec.get("aggregate"))
    result = spec["result"]
    columns = []
    for column in result.get("columns") or []:
        item = {"name": column["name"], "var": column["var"], "type": column["type"]}
        if column["type"] == "decimal":
            item["scale"] = column_scale(view.onto, query, column)
        if column["type"] == "enum" and "values" in column:
            item["values"] = list(column["values"])
        columns.append(item)
    parameters = []
    for parameter in spec.get("parameters") or []:
        item = {"name": parameter["name"], "encoder": parameter["type"],
                "required": bool(parameter.get("required", False))}
        if parameter["type"] == "entity":
            item["class"] = snake(term_name(parameter["class"]))
        for key in ("values", "max_length", "minimum", "maximum"):
            if key in parameter:
                item[key] = parameter[key]
        parameters.append(item)
    subject = result.get("subject") or {}
    stays = {"cross_region": False} if total and spec.get("cross_region") is False else {}
    return {
        **stays,
        "aggregate": total,
        "contract": contract,
        "identity_check": True,
        "kind": "graph",
        "operation": operation,
        "parameters": parameters,
        "platform_slots": list(PLATFORM_SLOTS),
        "result": {
            "columns": columns,
            "limit": int(result["limit"]),
            "statement": result["statement"],
            "subject": {"class": None if total else subject.get("class"),
                        "label": subject.get("label"),
                        "var": None if total else subject.get("var")},
        },
        "source_sha256": "sha256:" + sha256_hex(source_bytes),
        "sparql": compile_sparql(text, spec),
        "version": str(spec.get("version", "1.0.0")),
    }


def identity_check_of(compiled_sparql: str) -> bool:
    """The compiled SPARQL holds the compiler's identity check, in its exact form, once."""
    return compiled_sparql.count(IDENTITY_LINE) == 1
