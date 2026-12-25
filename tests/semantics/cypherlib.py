"""Helpers of the checks on the Cypher form of the agents' templates (phase H, drawing 07).

During the migration an agent's template is three files: <operation>.rq (SPARQL, until branch
54), <operation>.yaml and <operation>.cypher, the parameterised Cypher the switch branches write
(delivery-plan.md, phase H, the switch procedure, step 1). This module holds:

- the label map: an ontology class is a node label (its local name), an object property a
  relationship type (its local name in upper snake case: ifp:holdsInstrument -> HOLDS_INSTRUMENT),
  a datatype property a property of the same local name, the entity id the property `id`;
- `lint`, the rules a look-up template must meet, read off the text before the compiler's checker
  (branch 43) exists: the closed allow-list of generated-layout.md 4.4 (clauses, expressions and
  functions by name), the refusal codes of its section 8 (clause_not_allowed, function_not_allowed,
  procedure_not_allowed, compiler_only_function, pattern_kind, limit_in_template,
  label_not_in_contract, decimal_expression, and the carried-over term_outside_contract,
  parameter_mismatch, subject_class, column_type, missing_scale, aggregate_rule), plus two rules
  of the team's own for parity with the .rq (`unordered`, and `not_checked_here` for allowed forms
  this lint does not read). The compiler's checker is the real barrier; this is the team-side
  check that the rewrite keeps the .rq's meaning;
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
#
# The names below follow generated-layout.md 4.4 ("The closed allow-list", branch 41) and the
# refusal codes of its section 8. Two codes are this lint's own, for rules the contract leaves to
# the team: `unordered` (ORDER BY reads returned names and ends with the .rq's last key, so that
# both engines cut at the same row) and `not_checked_here` (a form the contract allows but this
# text-level lint does not read: subquery expressions, comprehensions, UNWIND, paths; the
# compiler's checker of branch 43 judges them).

CLAUSES = ("OPTIONAL MATCH", "MATCH", "WHERE", "WITH", "UNWIND", "RETURN", "ORDER BY", "SKIP")
# Keywords that may stand before "(" in a look-up without being a function.
ALLOWED_WORDS = frozenset(
    "MATCH OPTIONAL WHERE WITH UNWIND RETURN ORDER BY SKIP AND OR XOR NOT IS NULL AS DESC ASC "
    "DESCENDING ASCENDING CASE WHEN THEN ELSE END DISTINCT IN TRUE FALSE STARTS ENDS CONTAINS".split()
)
# Clauses and words of the closed list marked "no" (clause_not_allowed); LIMIT has its own code.
CLAUSE_NOT_ALLOWED = frozenset(
    "CALL YIELD UNION USE CREATE INSERT MERGE SET DELETE DETACH NODETACH REMOVE FOREACH LOAD CSV FINISH "
    "SHOW TERMINATE EXPLAIN PROFILE CYPHER DROP ALTER GRANT DENY REVOKE START STOP ENABLE RENAME DATABASE "
    "DATABASES USER USERS ROLE ROLES ALIAS SERVER INDEX CONSTRAINT TRANSACTION TRANSACTIONS SHORTEST WALK "
    "TRAIL ACYCLIC".split()
)
NOT_CHECKED_HERE = frozenset({"EXISTS", "UNWIND", "REDUCE"})
# The function table of 4.4: the functions allowed in team text, by name (Cypher function names
# are case-insensitive). The quantifiers all, any, none, single are expressions of the list.
TEAM_FUNCTIONS = frozenset(
    "coalesce tostring tointeger toboolean tolower toupper trim ltrim rtrim replace substring left right split "
    "reverse size isempty head last tail nodes relationships length type count sum min max collect abs sign "
    "all any none single".split()
)
# Written only by the compiler (compiler_only_function when a team text names one).
COMPILER_ONLY_FUNCTIONS = frozenset({"gds.graph.project", "gds.util.asnode", "gds.util.asnodes",
                                     "gds.similarity.jaccard", "gds.similarity.cosine"})
AGGREGATES = frozenset({"count", "sum", "min", "max", "avg", "collect"})
# Properties every node and relationship has (4.4), and those team text never names.
COMMON_PROPERTIES = frozenset({"id", "source", "validFrom", "validTo", "knownAt"})
PLATFORM_PROPERTIES = frozenset({"walls", "residency"})
NODE = re.compile(r"\(\s*(?P<var>[A-Za-z_]\w*)?\s*(?::\s*(?P<label>[A-Za-z_]\w*))?\s*(?P<map>\{[^{}]*\})?\s*\)")
REL = re.compile(
    r"(?P<left><)?-\[\s*(?P<var>[A-Za-z_]\w*)?\s*(?::\s*(?P<type>[A-Za-z_]\w*))?\s*(?P<length>\*[^\]]*)?"
    r"(?P<map>\{[^{}]*\})?\s*\]-(?P<right>>)?"
)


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


def _scaled_property(prop: str) -> int | None:
    return agentlib.scales().get(agentlib.term(f"ifp:{prop}"))


def lint(operation: str, cypher: str, rq: str, spec: dict, contract_document: dict) -> list[Finding]:
    """Every rule of the module docstring for one look-up. [] when the template passes."""
    out: list[Finding] = []

    def add(code: str, message: str):
        out.append(Finding(code, f"{operation}: {message}"))

    words = agentlib.vocabulary(contract_document)
    labels = {label(cls): cls for cls in words.classes}
    types = _relations_by_type(words)
    stripped = strip(cypher)
    result = spec["result"]
    columns = {column["var"]: column for column in result["columns"]}
    aggregate = bool(spec.get("aggregate"))
    parameters = {parameter["name"]: parameter for parameter in spec.get("parameters") or []}

    if spec.get("kind", "graph") != "graph":
        add("not_checked_here", "these rules cover look-ups (kind graph) only")

    # The closed list of clauses.
    for word in sorted({w.upper() for w in re.findall(r"\b[A-Za-z_]\w*\b", stripped)}):
        if word == "LIMIT":
            add("limit_in_template", "no LIMIT in team text (the compiler adds limit + 1)")
        elif word in CLAUSE_NOT_ALLOWED:
            add("clause_not_allowed", f"{word} is not in the closed list of 4.4")
        elif word in NOT_CHECKED_HERE:
            add("not_checked_here", f"{word} is not read by this lint")
    if re.search(r"\b(COUNT|COLLECT)\s*\{", stripped, flags=re.IGNORECASE) or re.search(r"\[[^\]]*\|", stripped):
        add("not_checked_here", "subquery expressions and comprehensions are not read by this lint")
    for name in re.findall(r"\bCALL\s+([A-Za-z_][\w.]*)", stripped, flags=re.IGNORECASE):
        add("procedure_not_allowed", f"the procedure {name}: no procedure in team text")
    if re.search(r"\b(RETURN|WITH)\s+(DISTINCT\s+)?\*", stripped, flags=re.IGNORECASE):
        add("clause_not_allowed", "RETURN * and WITH * are refused")
    if re.search(r"[A-Za-z_]\w*\s*\{\s*(\.|\*)", stripped):
        add("clause_not_allowed", "a map projection is refused")
    if "=~" in stripped:
        add("clause_not_allowed", "a regular expression is refused")
    parts = clauses(stripped)
    if not parts or parts[0][0] not in ("MATCH", "OPTIONAL MATCH"):
        add("clause_not_allowed", "a template starts with MATCH")
    if any(name == "" for name, _ in parts):
        add("clause_not_allowed", "text outside the allowed clauses")
    if [name for name, _ in parts].count("RETURN") != 1 or parts[-1][0] not in ("ORDER BY", "SKIP"):
        add("clause_not_allowed", "one final RETURN, followed by ORDER BY")
    if re.search(r"\bshortestPath\b|\ballShortestPaths\b", stripped, flags=re.IGNORECASE):
        add("pattern_kind", "a shortest-path pattern is for kind traversal only")

    # Functions, by name.
    for name in re.findall(r"([A-Za-z_][\w.]*)\s*\(", stripped):
        lowered = name.lower()
        if name.upper() in ALLOWED_WORDS or name.upper() == "CALL" or \
                re.search(rf"\bCALL\s+{re.escape(name)}\s*\(", stripped, flags=re.IGNORECASE):
            continue
        if lowered in COMPILER_ONLY_FUNCTIONS:
            add("compiler_only_function", f"{name} is written by the compiler only")
        elif lowered.startswith("gds."):
            add("procedure_not_allowed", f"{name}: no GDS name in team text")
        elif lowered not in TEAM_FUNCTIONS:
            add("function_not_allowed", f"the function {name} is not allowed in team text")

    # Parameters only, the declared ones; $deny and $_<name> are the platform's.
    used = set(re.findall(r"\$([A-Za-z_]\w*)", stripped))
    for name in sorted(used):
        if name == "deny" or name.startswith("_"):
            add("compiler_only_function", f"${name} is the platform's")
    used = {name for name in used if name != "deny" and not name.startswith("_")}
    for name in sorted(used - set(parameters)):
        add("parameter_mismatch", f"${name} is not a parameter of the template")
    for name in sorted(set(parameters) - used):
        add("parameter_mismatch", f"the parameter {name} is not used")

    # Patterns: labels, types, directions, the class of every variable.
    var_class: dict[str, object] = {}
    rel_vars: dict[str, object] = {}
    required_vars: set[str] = set()
    bound: set[str] = set()
    for clause, body in parts:
        if clause not in ("MATCH", "OPTIONAL MATCH"):
            continue
        found, problems = patterns(body)
        for problem in problems:
            add("clause_not_allowed", problem)
        for pattern in found:
            for position, (var, name, mapping) in enumerate(pattern.nodes):
                between = 0 < position < len(pattern.nodes) - 1
                if name is None and not between and not (var and var in bound):
                    add("clause_not_allowed", f"the node {var or '()'} has no label and is not between two typed "
                                              f"relationships")
                if name is not None:
                    if name not in labels:
                        add("label_not_in_contract", f"the label {name} is not a class of the contract")
                    elif var:
                        if var in var_class and var_class[var] != labels[name]:
                            add("subject_class", f"{var} has two classes")
                        var_class[var] = labels[name]
                if mapping:
                    for key, value in re.findall(r"([A-Za-z_]\w*)\s*:\s*([^,}]+)", mapping):
                        value = value.strip()
                        if not (value.startswith("$") or value == "''" or re.fullmatch(r"-?\d+|true|false|null",
                                                                                       value, re.IGNORECASE)):
                            add("clause_not_allowed", f"{key}: {value} is no parameter or literal")
                        cls = labels.get(name) if name else var_class.get(var)
                        if cls is not None and key not in _allowed_properties(cls, contract_document) | COMMON_PROPERTIES:
                            add("term_outside_contract", f"{key} is not a property the contract has for {name}")
                if var and clause == "MATCH":
                    required_vars.add(var)
            for var, name, direction, length, mapping, left in pattern.rels:
                if length:
                    add("pattern_kind", "a variable-length pattern is for kind traversal only")
                if mapping:
                    add("clause_not_allowed", "a relationship pattern has no property map here")
                if name is None:
                    add("clause_not_allowed", "a relationship states its type")
                    continue
                if name not in types:
                    add("label_not_in_contract", f"the type {name} is not a relation of the contract")
                    continue
                if left + 1 >= len(pattern.nodes):
                    continue
                relation = types[name]
                source, target = agentlib.relation_ends(relation)
                a, b = pattern.nodes[left][0], pattern.nodes[left + 1][0]
                start, end = (a, b) if direction == ">" else (b, a)
                for node_var, cls in ((start, source), (end, target)):
                    if not node_var:
                        continue
                    if node_var in var_class and var_class[node_var] != cls:
                        add("subject_class", f"{node_var} is a {label(var_class[node_var])}, but {name} ends at a "
                                             f"{label(cls)} there")
                    var_class.setdefault(node_var, cls)
                if var:
                    rel_vars[var] = relation
                    if clause == "MATCH":
                        required_vars.add(var)
            bound |= {var for var, _, _ in pattern.nodes if var}
    for var, name in re.findall(r"\b([a-z_]\w*):([A-Za-z_]\w*)\b", " ".join(b for c, b in parts if c == "WHERE")):
        if name not in labels:
            add("label_not_in_contract", f"the label {name} is not a class of the contract")
        elif var in var_class and var_class[var] != labels[name]:
            add("subject_class", f"{var} is a {label(var_class[var])}, not a {name}")

    # Properties from the label map: the contract's for the class, and the common ones.
    for var, prop in re.findall(r"(?<![\w$.])([A-Za-z_]\w*)\.([A-Za-z_]\w*)", stripped):
        if prop in PLATFORM_PROPERTIES or prop.startswith("_"):
            add("label_not_in_contract", f"{var}.{prop} is a platform property")
            continue
        if var in rel_vars:
            # relation_attributes() keys are the attribute names themselves (ifp:name), not addresses.
            allowed = {str(a) for a in agentlib.relation_attributes(rel_vars[var])} | COMMON_PROPERTIES
        elif var in var_class:
            allowed = _allowed_properties(var_class[var], contract_document) | COMMON_PROPERTIES
        else:
            add("unknown_term", f"{var}.{prop} reads a variable of no known class")
            continue
        if prop not in allowed:
            add("term_outside_contract", f"{var}.{prop} is not a property the contract has")

    # RETURN: the names of the .rq; an entity is the id of a labelled node or an entity parameter.
    returns = next((body for name, body in parts if name == "RETURN"), "")
    items = return_items(returns)
    names = [name for _, name in items]
    link_vars = {result["provenance_of"]} & set(rel_vars) if "provenance_of" in result else set()
    selected = [name for name in rq_selected(rq) if name not in link_vars]
    if names != selected:
        add("column_type", f"RETURN gives {names}, the .rq selects {selected}")
    expressions = {name: expression for expression, name in items}
    entity_vars = {var for var, column in columns.items() if column["type"] == "entity"}
    if result["subject"].get("var"):
        entity_vars.add(result["subject"]["var"])
    entity_parameters = {f"${n}" for n, p in parameters.items() if p["type"] == "entity"}
    for var in sorted(entity_vars):
        expression = expressions.get(var, "")
        node = re.fullmatch(r"([A-Za-z_]\w*)\.id", expression)
        if not ((node and node.group(1) in var_class) or expression in entity_parameters):
            add("column_type", f"the entity {var} is the id of a labelled node or an entity parameter")
    for var, expression in expressions.items():
        if expression.endswith(".id") and var not in entity_vars:
            add("column_type", f"{var} returns an id but is no entity column")
    if result["subject"].get("class") and result["subject"].get("var"):
        node = re.fullmatch(r"([A-Za-z_]\w*)\.id", expressions.get(result["subject"]["var"], ""))
        found = var_class.get(node.group(1)) if node else None
        if found is not None and found != agentlib.term(result["subject"]["class"]):
            add("subject_class", f"the subject is a {label(found)}, the template says {result['subject']['class']}")
    for var, column in columns.items():
        expression = expressions.get(var, "")
        if column["type"] == "decimal":
            found = re.fullmatch(r"([A-Za-z_]\w*)\.([A-Za-z_]\w*)", expression)
            if not (found and _scaled_property(found.group(2)) is not None) and "scale" not in column:
                add("missing_scale", f"the decimal {var} is no scaled property")
        if column["type"] == "integer" and not re.fullmatch(r"count\((DISTINCT\s+)?\w+\)", expression, re.IGNORECASE) \
                and expression != var:
            add("column_type", f"the integer {var} is not a count")
        if column["type"] == "enum":
            texts = set(literals(cypher_clause(cypher, "WITH", var) or ""))
            parameter = re.fullmatch(r"\$([A-Za-z_]\w*)", expression)
            if parameter and parameter.group(1) in parameters:
                spec_parameter = parameters[parameter.group(1)]
                if spec_parameter["type"] != "enum" or set(spec_parameter["values"]) != set(column.get("values", [])):
                    add("column_type", f"the enum {var} is bound to a parameter of other values")
            elif expression == var and texts and not texts <= set(column.get("values") or []):
                add("column_type", f"the enum {var} can hold {sorted(texts)}")
    in_return = {name.lower() for name in re.findall(r"([A-Za-z_]\w*)\s*\(", returns)}
    if aggregate:
        if not re.fullmatch(r"count\((DISTINCT\s+)?\w+\)", expressions.get("group_size", ""), re.IGNORECASE):
            add("aggregate_rule", "a total returns group_size as a count(...) in the final RETURN")
        if any(expression.endswith(".id") for expression, _ in items) or result["subject"].get("var"):
            add("aggregate_rule", "a total names no entity")
        if any(parameter["type"] not in ("enum", "boolean") for parameter in parameters.values()):
            add("aggregate_rule", "a total takes enum and boolean parameters only")
        if set(names) != set(columns):
            add("aggregate_rule", "the final RETURN of a total returns exactly the columns")
    elif in_return & AGGREGATES:
        add("aggregate_rule", "an aggregate function in the final RETURN of a template that is no total "
                              "(aggregate in a WITH before it)")

    # provenance_of: a variable of a MATCH (not OPTIONAL): a node, or the relationship of a link.
    if "provenance_of" in result and result["provenance_of"] not in required_vars:
        add("column_type", f"provenance_of {result['provenance_of']} is no variable of a MATCH")

    # ORDER BY (lint's own rule `unordered`): returned names only, the .rq's last key.
    keys = order_keys(next((body for name, body in parts if name == "ORDER BY"), ""))
    for expression, _ in keys:
        if "." in expression or not set(re.findall(r"\b([a-z_]\w*)\b(?!\s*\()", expression)) <= set(names):
            add("unordered", f"ORDER BY reads returned names only ({expression})")
    if keys and keys[-1][0] != rq_last_order_key(rq):
        add("unordered", f"the last ORDER BY key is {keys[-1][0]}, the .rq's is {rq_last_order_key(rq)}")

    # Decimals (decimal_expression): compared, added, subtracted or summed only; a float literal
    # only where it meets a scaled property, and whole at its scale.
    for var, prop in re.findall(r"(?<![\w$.])([A-Za-z_]\w*)\.([A-Za-z_]\w*)", stripped):
        if _scaled_property(prop) is None:
            continue
        access = re.escape(f"{var}.{prop}")
        if re.search(rf"[*/%^]\s*{access}\b|{access}\s*[*/%^]", stripped):
            add("decimal_expression", f"{var}.{prop} is a decimal: compare, add, subtract or sum only")
        if re.search(rf"\b(toString|toInteger|toFloat|avg)\s*\(\s*{access}\b", stripped, flags=re.IGNORECASE):
            add("decimal_expression", f"{var}.{prop} is a decimal: no conversion and no avg")
    compared = set()
    for var, prop, _, number in re.findall(r"\b([A-Za-z_]\w*)\.([A-Za-z_]\w*)\s*(>=|<=|<>|=|<|>)\s*(-?\d+\.\d+)", stripped):
        scale = _scaled_property(prop)
        compared.add(number)
        if scale is None:
            add("decimal_expression", f"{number} is compared with {var}.{prop}, which is no decimal")
            continue
        try:
            scaled(number, scale)
        except ValueError:
            add("decimal_expression", f"{number} has more decimals than {prop} (scale {scale})")
    for number in re.findall(r"(?<![\w.])-?\d+\.\d+", stripped):
        if number not in compared:
            add("decimal_expression", f"the float literal {number} is not compared with a decimal property")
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

# A provenance key of the generated data -> the suffix of the compiler's column _prov_<suffix>
# (7.5), which the expectations use; and that suffix -> the property of the label map (7.13).
PROVENANCE_COLUMNS = {"data_product": "source", "valid_from": "valid_from", "valid_to": "valid_to",
                      "known_at": "known_at"}
PROVENANCE_PROPERTIES = {"source": "source", "valid_from": "validFrom", "valid_to": "validTo", "known_at": "knownAt"}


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
    do not read them. Provenance is carried as source, validFrom, validTo and knownAt (the label
    map's tag properties, 7.13), which the compiler reads for the provenance columns. The edge weight is left out: no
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
                props[PROVENANCE_PROPERTIES[PROVENANCE_COLUMNS[key]]] = value
            links[(start, relation, end)] = props
            continue
        props = {"id": agentlib.entity_id(subject)}
        for predicate, value in graph.predicate_objects(subject):
            if isinstance(value, Literal):
                props[semlib.local(predicate)] = _value(value, semlib.local(predicate))
        for key, value in build.provenance.get(subject, {}).items():
            props[PROVENANCE_PROPERTIES[PROVENANCE_COLUMNS[key]]] = value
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
        provenance = {PROVENANCE_COLUMNS[key]: value for key, value in found.provenance.get(source, {}).items()}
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
