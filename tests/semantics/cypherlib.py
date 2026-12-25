"""Helpers of the checks on the Cypher form of the agents' templates (phase H, drawing 07).

During the migration an agent's template is three files: <operation>.rq (SPARQL, until branch
54), <operation>.yaml and <operation>.cypher, the parameterised Cypher the switch branches write
(delivery-plan.md, phase H, the switch procedure, step 1). This module holds:

- the label map: an ontology class is a node label (its local name), an object property a
  relationship type (its local name in upper snake case: ifp:holdsInstrument -> HOLDS_INSTRUMENT),
  a datatype property a property of the same local name, the entity id the property `id`;
- `lint`, the rules a look-up template must meet before the compiler's checker (branch 43)
  exists. They are the rules of drawing 07 and of generated-layout.md 4.4 that can be read off
  the text: the closed clause list, no LIMIT, no procedure, labels, types and properties from
  the label map of the contract, parameters only, the RETURN names of the .rq, the unique last
  ORDER BY key, the aggregate rules, decimals as scaled integers. The compiler's checker is the
  real barrier; this is the team-side check that the rewrite keeps the .rq's meaning;
- the scaled-integer rule (a decimal is stored as value x 10^scale) and the property graph of a
  build, as a slot holds it;
- `expected`, the parity expectations of a contract: every operation of its test questions,
  run on the builds of the generated demo data (generatedworld), with every row in order, both
  as the slot returns it (ids, scaled integers) and as the query API returns it (decimals
  restored). tests/parity/make_expected.py writes them; tests/parity/l2/ runs the Cypher on
  Neo4j against them.

Nothing here writes a file or talks to a network.
"""

from __future__ import annotations

import decimal
import json
import re
from typing import NamedTuple

from rdflib import Literal, URIRef
from rdflib.namespace import RDF, XSD

import agentlib
import semlib
from semlib import IFP, ROOT

# --- The label map ---------------------------------------------------------------------------


def label(cls) -> str:
    """ifp:Holding -> Holding."""
    return semlib.local(cls)


def rel_type(relation) -> str:
    """ifp:holdsInstrument -> HOLDS_INSTRUMENT."""
    name = semlib.local(relation)
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).upper()


def scaled(value, scale: int) -> int:
    """A decimal as the slot stores it: value x 10^scale, which must be a whole number."""
    number = decimal.Decimal(str(value)).scaleb(scale)
    if number != number.to_integral_value():
        raise ValueError(f"{value} has more than {scale} decimals")
    return int(number)


def restored(number: int, scale: int) -> str:
    """A scaled integer back in the written form of its scale (generated-layout.md 2.4)."""
    return agentlib.fixed(decimal.Decimal(number).scaleb(-scale), scale)


# --- Reading a Cypher text -------------------------------------------------------------------

CLAUSES = ("OPTIONAL MATCH", "MATCH", "WHERE", "WITH", "UNWIND", "RETURN", "ORDER BY", "SKIP")
# Words that may stand in a look-up besides the clauses.
ALLOWED_WORDS = frozenset(
    "MATCH OPTIONAL WHERE WITH UNWIND RETURN ORDER BY SKIP AND OR XOR NOT IS NULL AS DESC ASC "
    "DESCENDING ASCENDING CASE WHEN THEN ELSE END DISTINCT IN TRUE FALSE STARTS ENDS CONTAINS".split()
)
# Words of Cypher that a team template never holds: write clauses, CALL and procedures,
# subqueries and unions, LIMIT (the compiler adds limit + 1), administration and the prefixes.
FORBIDDEN_WORDS = frozenset(
    "LIMIT CALL YIELD UNION USE CREATE MERGE SET DELETE DETACH REMOVE FOREACH LOAD CSV SHOW TERMINATE "
    "EXPLAIN PROFILE CYPHER DROP ALTER GRANT DENY REVOKE START STOP ENABLE RENAME DATABASE DATABASES "
    "USER USERS ROLE ROLES INDEX CONSTRAINT TRANSACTION TRANSACTIONS FINISH EXISTS COLLECT".split()
)
# The functions a look-up may call (kind graph). Everything else, and every name with a dot
# (procedures and namespaced functions: gds.*, db.*, dbms.*, apoc.*), is refused.
ALLOWED_FUNCTIONS = frozenset({"abs", "count", "sum", "min", "max", "coalesce"})
AGGREGATES = frozenset({"count", "sum", "min", "max", "avg", "collect"})
NODE = re.compile(r"\(\s*(?P<var>[A-Za-z_]\w*)?\s*(?::\s*(?P<label>[A-Za-z_]\w*))?\s*(?P<map>\{[^{}]*\})?\s*\)")
REL = re.compile(
    r"(?P<left><)?-\[\s*(?P<var>[A-Za-z_]\w*)?\s*(?::\s*(?P<type>[A-Za-z_]\w*))?\s*(?P<length>\*[^\]]*)?"
    r"(?P<map>\{[^{}]*\})?\s*\]-(?P<right>>)?"
)
BARE_REL = re.compile(r"<?--?>?")


class Finding(NamedTuple):
    code: str
    message: str


def strip(text: str, keep_strings: bool = False) -> str:
    """The text without comments, every string literal replaced by '' (kept with keep_strings)."""
    out = []
    i = 0
    while i < len(text):
        char = text[i]
        if text.startswith("//", i):
            while i < len(text) and text[i] != "\n":
                i += 1
            continue
        if text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = len(text) if end < 0 else end + 2
            out.append(" ")
            continue
        if char in "'\"":
            end = i + 1
            while end < len(text) and text[end] != char:
                end += 2 if text[end] == "\\" else 1
            out.append(text[i:end + 1] if keep_strings else "''")
            i = end + 1
            continue
        out.append(char)
        i += 1
    return "".join(out)


def literals(text: str) -> list[str]:
    """The string literals of a text, comments left out."""
    found = []
    i = 0
    while i < len(text):
        if text.startswith("//", i):
            while i < len(text) and text[i] != "\n":
                i += 1
            continue
        if text[i] in "'\"":
            quote, end = text[i], i + 1
            while end < len(text) and text[end] != quote:
                end += 2 if text[end] == "\\" else 1
            found.append(text[i + 1:end])
            i = end + 1
            continue
        i += 1
    return found


def clauses(stripped: str) -> list[tuple[str, str]]:
    """(clause, its text) in order. Text before the first clause is a clause named ''."""
    pattern = re.compile(r"\b(OPTIONAL\s+MATCH|MATCH|WHERE|WITH|UNWIND|RETURN|ORDER\s+BY|SKIP)\b", re.IGNORECASE)
    out = []
    last, name = 0, ""
    for found in pattern.finditer(stripped):
        out.append((name, stripped[last:found.start()]))
        name, last = re.sub(r"\s+", " ", found.group(1).upper()), found.end()
    out.append((name, stripped[last:]))
    return [(clause, body.strip()) for clause, body in out if clause or body.strip()]


def split_top(text: str) -> list[str]:
    """Split at commas outside brackets."""
    parts, depth, current = [], 0, []
    for char in text:
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
        if char == "," and depth == 0:
            parts.append("".join(current).strip())
            current = []
        else:
            current.append(char)
    parts.append("".join(current).strip())
    return [part for part in parts if part]


class Pattern(NamedTuple):
    nodes: list  # (var, label, map text)
    rels: list  # (var, type, direction '>' or '<', length, map text, left node index)


def patterns(body: str) -> tuple[list[Pattern], list[str]]:
    """The path patterns of a MATCH clause. Returns the patterns and what could not be read."""
    out, problems = [], []
    for part in split_top(body):
        nodes, rels, pos = [], [], 0
        text = part.strip()
        if re.match(r"[A-Za-z_]\w*\s*=", text):
            problems.append(f"a named path is not a look-up: {text}")
            continue
        while True:
            node = NODE.match(text, pos)
            if not node:
                problems.append(f"no node pattern at: {text[pos:pos + 40]!r}")
                break
            nodes.append((node.group("var"), node.group("label"), node.group("map")))
            pos = node.end()
            while pos < len(text) and text[pos].isspace():
                pos += 1
            if pos >= len(text):
                break
            rel = REL.match(text, pos)
            if not rel:
                problems.append(f"no typed relationship at: {text[pos:pos + 40]!r}")
                break
            if rel.group("left") and rel.group("right"):
                problems.append(f"a relationship has one direction: {rel.group(0)}")
            if not rel.group("left") and not rel.group("right"):
                problems.append(f"a relationship states its direction: {rel.group(0)}")
            rels.append((rel.group("var"), rel.group("type"), "<" if rel.group("left") else ">",
                         rel.group("length"), rel.group("map"), len(nodes) - 1))
            pos = rel.end()
            while pos < len(text) and text[pos].isspace():
                pos += 1
        out.append(Pattern(nodes, rels))
    return out, problems


def return_items(body: str) -> list[tuple[str, str]]:
    """(expression, name) of each RETURN item; a bare variable is its own name."""
    body = re.sub(r"^\s*DISTINCT\b", "", body, flags=re.IGNORECASE)
    items = []
    for part in split_top(body):
        found = re.fullmatch(r"(?s)(.+?)\s+AS\s+([A-Za-z_]\w*)", part, flags=re.IGNORECASE)
        items.append((found.group(1).strip(), found.group(2)) if found else (part, part))
    return items


def order_keys(body: str) -> list[tuple[str, str]]:
    """(expression, direction) of each ORDER BY key."""
    keys = []
    for part in split_top(body):
        found = re.fullmatch(r"(?s)(.+?)\s+(ASC|DESC|ASCENDING|DESCENDING)", part, flags=re.IGNORECASE)
        direction = "DESC" if found and found.group(2).upper().startswith("DESC") else "ASC"
        keys.append((found.group(1).strip(), direction) if found else (part.strip(), "ASC"))
    return keys


def rq_selected(text: str) -> list[str]:
    query, _ = agentlib.parse(text)
    return [str(name) for name in query.selected]


def rq_last_order_key(text: str) -> str | None:
    found = re.search(r"ORDER\s+BY\s+(.+?)\s*$", re.sub(r"#[^\n]*", "", text), flags=re.DOTALL | re.IGNORECASE)
    if not found:
        return None
    names = re.findall(r"\?([A-Za-z_]\w*)", found.group(1))
    return names[-1] if names else None


# --- The rules -------------------------------------------------------------------------------


def _relations_by_type(words) -> dict:
    return {rel_type(relation): relation for relation in words.relations}


def _allowed_properties(cls, contract_document: dict) -> set:
    narrowed = agentlib.contract_properties(contract_document)
    props = set(agentlib.class_properties(cls))
    if cls in narrowed:
        props &= set(narrowed[cls])
    return {semlib.local(prop) for prop in props}


def lint(operation: str, cypher: str, rq: str, spec: dict, contract_document: dict) -> list[Finding]:
    """Every rule of the module docstring for one template. [] when the template passes."""
    out: list[Finding] = []
    words = agentlib.vocabulary(contract_document)
    labels = {label(cls): cls for cls in words.classes}
    types = _relations_by_type(words)
    stripped = strip(cypher)
    result = spec["result"]
    columns = {column["var"]: column for column in result["columns"]}
    aggregate = bool(spec.get("aggregate"))

    if spec.get("kind", "graph") != "graph":
        out.append(Finding("kind", f"{operation}: these rules cover look-ups (kind graph) only"))

    # The closed list of words and clauses.
    for word in sorted({w.upper() for w in re.findall(r"\b[A-Za-z_]\w*\b", stripped)}):
        if word in FORBIDDEN_WORDS:
            out.append(Finding("forbidden_cypher", f"{operation}: {word} is not allowed in a team template"))
    parts = clauses(stripped)
    if not parts or parts[0][0] not in ("MATCH", "OPTIONAL MATCH"):
        out.append(Finding("forbidden_cypher", f"{operation}: a template starts with MATCH"))
    if any(name == "" for name, _ in parts):
        out.append(Finding("forbidden_cypher", f"{operation}: text outside the allowed clauses"))
    if [name for name, _ in parts].count("RETURN") != 1 or parts[-1][0] not in ("ORDER BY", "SKIP"):
        out.append(Finding("forbidden_cypher", f"{operation}: one RETURN, then ORDER BY as the last clause"))
    if re.search(r"\bshortestPath\b|\ballShortestPaths\b", stripped, flags=re.IGNORECASE):
        out.append(Finding("forbidden_cypher", f"{operation}: shortestPath is a traversal, not a look-up"))
    if "/" in stripped:
        out.append(Finding("forbidden_cypher", f"{operation}: no division (computed decimals: sum, + and - only)"))
    for name in re.findall(r"([A-Za-z_][\w.]*)\s*\(", stripped):
        if name.upper() in ALLOWED_WORDS:
            continue
        if "." in name or name.lower() not in ALLOWED_FUNCTIONS or name != name.lower():
            out.append(Finding("forbidden_cypher", f"{operation}: the function {name} is not on the list"))

    # Parameters only, and exactly the template's.
    used = set(re.findall(r"\$([A-Za-z_]\w*)", stripped))
    declared = {parameter["name"] for parameter in spec.get("parameters") or []}
    for name in sorted(used - declared):
        out.append(Finding("parameter_mismatch", f"{operation}: ${name} is not a parameter of the template"))
    for name in sorted(declared - used):
        out.append(Finding("parameter_mismatch", f"{operation}: the parameter {name} is not used"))

    # Patterns: labels, types, directions and the class of every variable.
    var_class: dict[str, object] = {}
    rel_vars: dict[str, object] = {}
    required_vars: set[str] = set()
    for clause, body in parts:
        if clause not in ("MATCH", "OPTIONAL MATCH"):
            continue
        found, problems = patterns(body)
        for problem in problems:
            out.append(Finding("forbidden_cypher", f"{operation}: {problem}"))
        for pattern in found:
            for var, name, mapping in pattern.nodes:
                if name is not None:
                    if name not in labels:
                        out.append(Finding("term_outside_contract", f"{operation}: the label {name} is not a class of the contract"))
                    elif var:
                        if var in var_class and var_class[var] != labels[name]:
                            out.append(Finding("subject_class", f"{operation}: {var} has two classes"))
                        var_class[var] = labels[name]
                if mapping:
                    for key, value in re.findall(r"([A-Za-z_]\w*)\s*:\s*([^,}]+)", mapping):
                        if not value.strip().startswith("$"):
                            out.append(Finding("forbidden_cypher", f"{operation}: a value in a node pattern is a parameter"))
                        if key != "id":
                            out.append(Finding("forbidden_cypher", f"{operation}: a node pattern matches the id only ({key})"))
                if var and clause == "MATCH":
                    required_vars.add(var)
            for var, name, direction, length, mapping, left in pattern.rels:
                if length:
                    out.append(Finding("forbidden_cypher", f"{operation}: a variable-length pattern is a traversal, not a look-up"))
                if mapping:
                    out.append(Finding("forbidden_cypher", f"{operation}: a relationship pattern has no property map"))
                if name not in types:
                    out.append(Finding("term_outside_contract", f"{operation}: the type {name} is not a relation of the contract"))
                    continue
                relation = types[name]
                source, target = agentlib.relation_ends(relation)
                if left + 1 >= len(pattern.nodes):
                    continue
                a, b = pattern.nodes[left][0], pattern.nodes[left + 1][0]
                start, end = (a, b) if direction == ">" else (b, a)
                for node_var, cls in ((start, source), (end, target)):
                    if not node_var:
                        continue
                    if node_var in var_class and var_class[node_var] != cls:
                        out.append(Finding("subject_class", f"{operation}: {node_var} is a {label(var_class[node_var])}, "
                                                            f"but {name} ends at a {label(cls)} there"))
                    var_class.setdefault(node_var, cls)
                if var:
                    rel_vars[var] = relation
                    if clause == "MATCH":
                        required_vars.add(var)
    for var, name in re.findall(r"\b([a-z_]\w*):([A-Za-z_]\w*)\b", " ".join(b for c, b in parts if c == "WHERE")):
        if name not in labels:
            out.append(Finding("term_outside_contract", f"{operation}: the label {name} is not a class of the contract"))
        elif var in var_class and var_class[var] != labels[name]:
            out.append(Finding("subject_class", f"{operation}: {var} is a {label(var_class[var])}, not a {name}"))

    # Properties from the label map, the narrowed ones of the contract only.
    for var, prop in re.findall(r"(?<![\w$.])([A-Za-z_]\w*)\.([A-Za-z_]\w*)", stripped):
        if var in rel_vars:
            allowed = {semlib.local(a) for a in agentlib.relation_attributes(rel_vars[var])}
        elif var in var_class:
            allowed = _allowed_properties(var_class[var], contract_document) | {"id"}
        else:
            out.append(Finding("unknown_term", f"{operation}: {var}.{prop} reads a variable of no known class"))
            continue
        if prop not in allowed:
            out.append(Finding("term_outside_contract", f"{operation}: {var}.{prop} is not a property the contract has"))

    # RETURN: the names of the .rq, entity columns as <var>.id AS <var>.
    returns = next((body for name, body in parts if name == "RETURN"), "")
    items = return_items(returns)
    names = [name for _, name in items]
    link_vars = {result["provenance_of"]} & set(rel_vars) if "provenance_of" in result else set()
    selected = [name for name in rq_selected(rq) if name not in link_vars]
    if names != selected:
        out.append(Finding("column_type", f"{operation}: RETURN gives {names}, the .rq selects {selected}"))
    expressions = dict((name, expression) for expression, name in items)
    entity_vars = {var for var, column in columns.items() if column["type"] == "entity"}
    if result["subject"].get("var"):
        entity_vars.add(result["subject"]["var"])
    for var in sorted(entity_vars):
        if expressions.get(var) != f"{var}.id" or var not in var_class:
            out.append(Finding("column_type", f"{operation}: the entity {var} is returned as {var}.id AS {var} "
                                              f"of the node variable {var}"))
    for var, expression in expressions.items():
        if expression.endswith(".id") and var not in entity_vars:
            out.append(Finding("column_type", f"{operation}: {var} returns an id but is no entity column"))
    if result["subject"].get("class") and result["subject"].get("var"):
        found = var_class.get(result["subject"]["var"])
        if found is not None and found != agentlib.term(result["subject"]["class"]):
            out.append(Finding("subject_class", f"{operation}: the subject is a {label(found)}, the template says "
                                                f"{result['subject']['class']}"))
    for var, column in columns.items():
        expression = expressions.get(var, "")
        if column["type"] == "decimal":
            found = re.fullmatch(r"([A-Za-z_]\w*)\.([A-Za-z_]\w*)", expression)
            if not (found and agentlib.term(f"ifp:{found.group(2)}") in agentlib.scales()) and "scale" not in column:
                out.append(Finding("missing_scale", f"{operation}: the decimal {var} is no scaled property"))
        if column["type"] == "integer" and not re.fullmatch(r"count\((DISTINCT\s+)?\w+\)", expression, re.IGNORECASE) \
                and expression != var:
            out.append(Finding("column_type", f"{operation}: the integer {var} is not a count"))
        if column["type"] == "enum":
            texts = set(literals(cypher_clause(cypher, "WITH", var) or ""))
            parameter = re.fullmatch(r"\$([A-Za-z_]\w*)", expression)
            if parameter:
                spec_parameter = next(p for p in spec["parameters"] if p["name"] == parameter.group(1))
                if spec_parameter["type"] != "enum" or set(spec_parameter["values"]) != set(column.get("values", [])):
                    out.append(Finding("column_type", f"{operation}: the enum {var} is bound to a parameter of other values"))
            elif expression == var and texts and not texts <= set(column.get("values") or []):
                out.append(Finding("column_type", f"{operation}: the enum {var} can hold {sorted(texts)}"))
    in_return = {name.lower() for name in re.findall(r"([A-Za-z_]\w*)\s*\(", returns)}
    if aggregate:
        if "group_size" not in names:
            out.append(Finding("aggregate_rule", f"{operation}: a total returns group_size"))
        if any(expression.endswith(".id") for expression, _ in items) or result["subject"].get("var"):
            out.append(Finding("aggregate_rule", f"{operation}: a total names no entity"))
        if any(parameter["type"] not in ("enum", "boolean") for parameter in spec.get("parameters") or []):
            out.append(Finding("aggregate_rule", f"{operation}: a total takes enum and boolean parameters only"))
    elif in_return & AGGREGATES:
        out.append(Finding("aggregate_rule", f"{operation}: an aggregate function in the RETURN of a template "
                                             f"that is no total (count in a WITH, as in a sub-query)"))
    if "avg" in {name.lower() for name in re.findall(r"([A-Za-z_]\w*)\s*\(", stripped)}:
        out.append(Finding("forbidden_cypher", f"{operation}: avg is refused for decimals"))

    # provenance_of: a variable of a MATCH (not OPTIONAL): a node, or the relationship of a link.
    if "provenance_of" in result and result["provenance_of"] not in required_vars:
        out.append(Finding("column_type", f"{operation}: provenance_of {result['provenance_of']} is no variable of a MATCH"))

    # ORDER BY: on returned names only, the last key the .rq's.
    keys = order_keys(next((body for name, body in parts if name == "ORDER BY"), ""))
    if not keys:
        out.append(Finding("unordered", f"{operation}: a template ends with ORDER BY"))
    for expression, _ in keys:
        if "." in expression or not set(re.findall(r"\b([a-z_]\w*)\b(?!\s*\()", expression)) <= set(names):
            out.append(Finding("unordered", f"{operation}: ORDER BY reads returned names only ({expression})"))
    if keys and keys[-1][0] != rq_last_order_key(rq):
        out.append(Finding("unordered", f"{operation}: the last ORDER BY key is {keys[-1][0]}, the .rq's is "
                                        f"{rq_last_order_key(rq)}"))

    # Decimal literals only where they meet a scaled property, and whole at its scale.
    compared = set()
    for var, prop, _, number in re.findall(r"\b([A-Za-z_]\w*)\.([A-Za-z_]\w*)\s*(>=|<=|<>|=|<|>)\s*(-?\d+\.\d+)", stripped):
        scale = agentlib.scales().get(agentlib.term(f"ifp:{prop}"))
        compared.add(number)
        if scale is None:
            out.append(Finding("missing_scale", f"{operation}: {number} is compared with {var}.{prop}, which has no scale"))
            continue
        try:
            scaled(number, scale)
        except ValueError:
            out.append(Finding("missing_scale", f"{operation}: {number} has more decimals than {prop} (scale {scale})"))
    for number in re.findall(r"(?<![\w.])-?\d+\.\d+", stripped):
        if number not in compared:
            out.append(Finding("missing_scale", f"{operation}: the decimal {number} is not compared with a scaled property"))
    return out


def cypher_clause(cypher: str, clause: str, var: str) -> str | None:
    """The text of the clause that names `var` with AS, for the literals that fill it."""
    stripped_parts = clauses(strip(cypher, keep_strings=True))
    for name, body in stripped_parts:
        if name == clause and re.search(rf"\bAS\s+{var}\b", body):
            return body
    return None


def literal_scaling(cypher: str, scales_by_property: dict) -> str:
    """A decimal literal compared with a scaled property, written as a scaled integer.

    What the compiler does for such a literal (and for a decimal parameter): the value at the
    scale of the property it is compared with (drawing 07, ontology mapping)."""
    def one(found):
        prop, number = found.group(2), found.group(4)
        return f"{found.group(1)}.{prop} {found.group(3)} {scaled(number, scales_by_property[prop])}"
    return re.sub(r"\b([A-Za-z_]\w*)\.([A-Za-z_]\w*)\s*(>=|<=|<>|=|<|>)\s*(-?\d+\.\d+)", one, cypher)


# --- The property graph of a build, as a slot holds it ---------------------------------------

PROVENANCE_PROPERTIES = {"data_product": "source", "valid_from": "valid_from", "valid_to": "valid_to",
                         "known_at": "known_at"}


def _value(literal: Literal, prop: str):
    datatype = literal.datatype
    if datatype == XSD.decimal:
        scale = agentlib.scales().get(IFP[prop])
        if scale is None:
            raise ValueError(f"the decimal {prop} has no scale")
        return scaled(str(literal), scale)
    if datatype == XSD.integer:
        return int(str(literal))
    if datatype == XSD.boolean:
        return str(literal).lower() == "true"
    if datatype == XSD.date:
        return {"date": str(literal)}
    if datatype == XSD.dateTime:
        return {"datetime": str(literal)}
    return str(literal)


def property_graph(build) -> dict:
    """{"nodes": {label: [properties]}, "rels": [[type, from label, from id, to label, to id, properties]]}.

    The build's walls are not carried: one build per slot, as drawing 07 has it, and the look-ups
    do not read them. Provenance is carried as source, valid_from, valid_to and known_at, the
    properties the compiler reads for the provenance columns. The edge weight is left out: no
    look-up reads it."""
    graph = build.graph
    kinds = {}
    for subject, cls in graph.subject_objects(RDF.type):
        kinds[subject] = cls
    nodes: dict[str, list] = {}
    rels = []
    links = {}
    for subject, cls in sorted(kinds.items()):
        if cls == IFP.Link:
            relation = graph.value(subject, IFP.linkRelation)
            start, end = graph.value(subject, IFP.linkFrom), graph.value(subject, IFP.linkTo)
            props = {}
            for predicate, value in graph.predicate_objects(subject):
                if isinstance(value, Literal) and predicate != IFP.weight:
                    props[semlib.local(predicate)] = _value(value, semlib.local(predicate))
            for key, value in build.provenance.get(subject, {}).items():
                props[PROVENANCE_PROPERTIES[key]] = value
            links[(start, relation, end)] = props
            continue
        props = {"id": agentlib.entity_id(subject)}
        for predicate, value in graph.predicate_objects(subject):
            if isinstance(value, Literal):
                props[semlib.local(predicate)] = _value(value, semlib.local(predicate))
        for key, value in build.provenance.get(subject, {}).items():
            props[PROVENANCE_PROPERTIES[key]] = value
        nodes.setdefault(label(cls), []).append(props)
    for start, relation, end in sorted(graph.triples((None, None, None))):
        if not isinstance(end, URIRef) or relation == RDF.type or start not in kinds or end not in kinds:
            continue
        if kinds[start] == IFP.Link or kinds[end] == IFP.Link:
            continue
        rels.append([rel_type(relation), label(kinds[start]), agentlib.entity_id(start), label(kinds[end]),
                     agentlib.entity_id(end), links.get((start, relation, end), {})])
    return {"nodes": nodes, "rels": rels}


# --- The parity expectations -----------------------------------------------------------------

# Which agent's templates and builds a contract uses, the scope its sessions have (systems: the
# public scope only, session-service.md 5.5) and the query API instances that run it.
def contract_source(contract: str) -> dict:
    if contract.startswith("sys-"):
        document = agentlib.load(ROOT / "systems" / contract[len("sys-"):] / "contract.yaml")
        return {"agent": document["projection"], "operations": list(document["operations"]),
                "scopes": ["public"], "run_by": {op: ["systems-query"] for op in document["operations"]}}
    document = agentlib.contract(contract)
    run_by = {op: ["query-api"] for op in document["operations"]}
    for op in document["operations"]:
        spec = agentlib.template_spec(contract, op)
        if spec.get("aggregate") and spec.get("cross_region", True) is not False:
            run_by[op].append("xregion-query")
    return {"agent": contract, "operations": list(document["operations"]), "scopes": None, "run_by": run_by}


def _slot_value(value, scale):
    if value is None:
        return None
    if isinstance(value, URIRef):
        return agentlib.entity_id(value)
    if isinstance(value, Literal):
        if value.datatype == XSD.decimal:
            return scaled(str(value), scale)
        if value.datatype == XSD.integer:
            return int(str(value))
        if value.datatype == XSD.boolean:
            return str(value).lower() == "true"
    return str(value)


def _api_value(column: dict, text):
    """A column value as the query API returns it: a number as a number, a decimal as its text."""
    if text is None:
        return None
    if column["type"] == "integer":
        return int(text)
    if column["type"] == "boolean":
        return text == "true"
    return text


def run_rows(agent: str, operation: str, cell: str, scope: str, parameters: dict) -> dict:
    """The rows of one template on one build of the generated data, every returned name kept."""
    import generatedworld
    import sampleworld

    found = generatedworld.build(agent, cell, scope)
    spec = agentlib.template_spec(agent, operation)
    text = agentlib.template_text(agent, operation)
    result = spec["result"]
    query, _ = agentlib.parse(text)
    var_scales = {name: next(iter(found_scales)) for name, found_scales in agentlib.variable_scales(query).items()
                  if len(found_scales) == 1}
    for column in result["columns"]:
        if column["type"] == "decimal":
            var_scales[column["var"]] = agentlib.column_scale(query, column)
    link_vars = set()
    answer = found.graph.query(agentlib.fill(text, spec, parameters))
    rows = []
    for row in answer:
        raw = {str(var): row[var] for var in answer.vars}
        provenance_var = result.get("provenance_of")
        if provenance_var and isinstance(raw.get(provenance_var), URIRef) and "/link/" in str(raw[provenance_var]):
            link_vars.add(provenance_var)
        slot = {name: _slot_value(value, var_scales.get(name)) for name, value in raw.items() if name not in link_vars}
        bound = {}
        for name, value in raw.items():
            text_value = sampleworld.as_text(value)
            if text_value is not None and var_scales.get(name) is not None:
                text_value = agentlib.fixed(text_value, var_scales[name])
            bound[name] = text_value
        fill_in = {name: ("" if value is None else value) for name, value in bound.items()}
        source = raw.get(provenance_var) if provenance_var else None
        provenance = {PROVENANCE_PROPERTIES[key]: value for key, value in found.provenance.get(source, {}).items()}
        entry = {"slot": slot,
                 "values": {column["name"]: _api_value(column, bound.get(column["var"])) for column in result["columns"]}}
        if result["subject"].get("var"):
            entry["subject"] = bound.get(result["subject"]["var"])
        entry["label"] = result["subject"]["label"].format(**fill_in)
        entry["statement"] = result["statement"].format(**fill_in)
        if provenance_var:
            entry["provenance"] = provenance
        rows.append(entry)
    limit = result["limit"]
    return {"rows": rows[:limit], "truncated": len(rows) > limit}


def slot_parameters(spec: dict, parameters: dict) -> dict:
    """The parameters as the supervisor binds them: an id, a text, a number; a decimal scaled."""
    out = {}
    for parameter in spec.get("parameters") or []:
        if parameter["name"] not in parameters:
            continue
        value = parameters[parameter["name"]]
        if parameter["type"] == "decimal":
            raise ValueError("no template of these agents takes a decimal parameter; its scale is the compared property's")
        out[parameter["name"]] = value
    return out


def expected(contract: str) -> dict:
    """The parity expectations of one contract (tests/parity/expected/<contract>.yaml)."""
    source = contract_source(contract)
    agent = source["agent"]
    operations = {}
    for operation in source["operations"]:
        spec = agentlib.template_spec(agent, operation)
        rq = agentlib.template_text(agent, operation)
        query, _ = agentlib.parse(rq)
        decimals = {column["name"]: agentlib.column_scale(query, column)
                    for column in spec["result"]["columns"] if column["type"] == "decimal"}
        operations[operation] = {
            "run_by": source["run_by"][operation],
            "aggregate": bool(spec.get("aggregate")),
            "limit": spec["result"]["limit"],
            "provenance_of": spec["result"].get("provenance_of"),
            "decimals": decimals,
            "cases": [],
        }
    seen = {}
    for question in agentlib.questions(agent)["questions"]:
        if question["expect"]["operation"] not in operations:
            continue
        for cell in agentlib.question_cells(question):
            expect = agentlib.for_cell(question["expect"], cell)
            for scope in question["scopes"]:
                if source["scopes"] and scope not in source["scopes"]:
                    continue
                key = (expect["operation"], cell, scope, json.dumps(expect["parameters"], sort_keys=True))
                if key in seen:
                    seen[key]["questions"].append(question["id"])
                    continue
                spec = agentlib.template_spec(agent, expect["operation"])
                found = run_rows(agent, expect["operation"], cell, scope, expect["parameters"])
                case = {"questions": [question["id"]], "cell": cell, "scope": scope,
                        "parameters": dict(expect["parameters"]),
                        "slot_parameters": slot_parameters(spec, expect["parameters"]),
                        "truncated": found["truncated"], "row_count": len(found["rows"]), "rows": found["rows"]}
                seen[key] = case
                operations[expect["operation"]]["cases"].append(case)
    for entry in operations.values():
        entry["cases"].sort(key=lambda case: (case["cell"], case["scope"], case["questions"][0]))
    used = set()
    for operation in operations:
        used |= set(re.findall(r"\.([A-Za-z_]\w*)", strip(cypher_text(agent, operation))))
    scales_by_property = {semlib.local(term): scale for term, scale in agentlib.scales().items()
                          if semlib.local(term) in used}
    return {"contract": contract, "agent": agent, "projection": agentlib.projection(agent)["projection"],
            "property_scales": dict(sorted(scales_by_property.items())), "operations": operations}


def cypher_text(agent: str, operation: str) -> str:
    return (agentlib.agent_dir(agent) / "templates" / f"{operation}.cypher").read_text(encoding="utf-8")


def cypher_names(agent: str) -> list[str]:
    folder = agentlib.agent_dir(agent) / "templates"
    return sorted(path.stem for path in folder.glob("*.cypher"))
