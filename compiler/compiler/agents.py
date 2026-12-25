"""Agents and systems: check the contracts, projection specs, templates, test questions and
instructions; write the compiled contracts (7.10), builder plans (7.6), compiled templates
(7.5), the two forms of the test questions (4.5) and the copies of the instructions.
"""

from __future__ import annotations

import datetime
import re

from . import algorithms as alg
from . import compiled as cmp
from . import cypher_check as cyp
from . import templates as tpl
from .common import (
    BATCH_SERIES_KINDS,
    CELLS,
    DECIMAL_PATTERN,
    ENTITY_ID_RE,
    PLATFORM_OPERATIONS,
    SQL_TYPE,
    STREAM_SERIES_KINDS,
    local,
    snake,
    term_name,
)

MAX_INSTRUCTION_CHARACTERS = 2500
COMBINE = ("product", "min", "max", "sum")
ALGORITHMS = ("jaccard", "cosine", "shared_neighbours")
METRICS = ("pagerank", "degree", "community")
USES = ("publish_test", "routing", "suggestion")
ROUTING_KEYS = ("id", "question", "scopes", "cells", "time", "use")
CHUNK_PLACEHOLDER_RE = re.compile(r"^(?:(\^?)([a-z][A-Za-z0-9]*)\.)?([a-z][A-Za-z0-9]*)$")
STEP_RE = re.compile(r"^(\^?)ifp:([a-z][A-Za-z0-9]*)$")
CELL_PLACEHOLDER_RE = re.compile(r"\{(?!cell\}|CELL\})")
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")

# Source files are declarative (generated-layout.md, section 1): no SQL and no program code.
SQL_RE = re.compile(
    r"\bselect\b[^.;]*\bfrom\b|\binsert\s+into\b|\bdelete\s+from\b|\bupdate\s+\w+\s+set\b|"
    r"\b(create|drop|alter|truncate)\s+(table|view|index|schema)\b|\bjoin\s+\w+(\s+\w+)?\s+on\b|"
    r"\bgroup\s+by\b|\border\s+by\b|\bunion\s+all\b|\bwhere\s+\w+\s*(=|<|>|\bin\b|\blike\b)",
    re.IGNORECASE,
)
CODE_RE = re.compile(
    r"\bimport\s+[a-z_]+|\bdef\s+\w+\s*\(|\blambda\b|\beval\s*\(|\bexec\s*\(|__\w+__|\bos\.\w+|"
    r"\bsubprocess\b|\$\{|\{\{|\}\}|<script|\bfunction\s*\(|=>|!!python|\$\(|`[^`]*\$[^`]*`",
    re.IGNORECASE,
)


def walk_values(document, path=""):
    if isinstance(document, dict):
        for key, value in document.items():
            yield from walk_values(value, f"{path}/{key}")
    elif isinstance(document, list):
        for index, value in enumerate(document):
            yield from walk_values(value, f"{path}/{index}")
    else:
        yield path, document


def code_findings(document) -> list[tuple[str, str]]:
    """SQL or program code in the text values of a declarative file."""
    out = []
    for path, value in walk_values(document):
        if not isinstance(value, str):
            continue
        found = SQL_RE.search(value)
        if found:
            out.append(("sql_in_spec", f"{path or '/'}: looks like SQL ({found.group(0)!r}); the file is declarative"))
        found = CODE_RE.search(value)
        if found:
            out.append(("code_in_spec", f"{path or '/'}: looks like program code ({found.group(0)!r}); the file is "
                                        "declarative"))
    return out


def for_cell(value, cell: str):
    if isinstance(value, str):
        return value.replace("{cell}", cell).replace("{CELL}", cell.upper())
    if isinstance(value, dict):
        return {key: for_cell(item, cell) for key, item in value.items()}
    if isinstance(value, list):
        return [for_cell(item, cell) for item in value]
    return value


def question_cells(question: dict) -> list:
    return list(question.get("cells") or CELLS)


# --- Encoders (the table of 4.4), used to check the parameters of test questions -------------


def encode_problem(parameter: dict, value) -> str | None:
    kind = parameter.get("type")
    if kind == "entity":
        return None if isinstance(value, str) and ENTITY_ID_RE.match(value) else f"{value!r} is not an entity id"
    if kind in ("string", "enum"):
        if not isinstance(value, str) or any(ord(c) < 0x20 and c != "\t" for c in value):
            return f"{value!r} is not a text"
        if kind == "enum" and value not in (parameter.get("values") or []):
            return f"{value!r} is not one of {parameter.get('values')}"
        if kind == "string" and len(value) > int(parameter.get("max_length", 200)):
            return "the text is too long"
        return None
    if kind == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            return f"{value!r} is not a whole number"
        if "minimum" in parameter and value < parameter["minimum"]:
            return f"{value} is below the minimum"
        if "maximum" in parameter and value > parameter["maximum"]:
            return f"{value} is above the maximum"
        return None
    if kind == "decimal":
        return None if isinstance(value, str) and re.match(DECIMAL_PATTERN, value) else f"{value!r} is not a decimal"
    if kind == "date":
        try:
            datetime.date.fromisoformat(str(value))
        except ValueError:
            return f"{value!r} is not a real date"
        return None if re.match(r"^\d{4}-\d{2}-\d{2}$", str(value)) else f"{value!r} is not a date"
    if kind == "dateTime":
        ok = isinstance(value, str) and re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$", value)
        return None if ok else f"{value!r} is not a UTC time with Z"
    if kind == "boolean":
        return None if isinstance(value, bool) else f"{value!r} is not true or false"
    return f"unknown parameter type {kind!r}"


# --- Contracts ---------------------------------------------------------------------------------


def check_contract(sources, name: str, agent) -> list[tuple[str, str]]:
    document = agent.contract
    out = []
    for key in ("contract", "version", "owner", "caller", "projection", "surface", "purpose", "terms", "operations",
                "platform_operations", "guarantees"):
        if key not in document:
            out.append(("syntax", f"contract.yaml needs the key {key}"))
    if out:
        return out
    if document["contract"] != name or document["projection"] != name:
        out.append(("wrong_name", f"contract and projection are named after the folder agents/{name}/"))
    if document["caller"] != {"kind": "agent", "agent": name}:
        out.append(("wrong_name", f"caller must be {{kind: agent, agent: {name}}}"))
    if document["surface"] not in ("rest", "mcp"):
        out.append(("syntax", "surface is rest or mcp"))
    if not VERSION_RE.match(str(document["version"])):
        out.append(("syntax", "version is MAJOR.MINOR.PATCH"))
    out += _purpose_problems(sources, document["purpose"], {"agent": name})
    view = tpl.ContractView(sources.ontology, document["terms"])
    out += view.problems()
    out += alg.check_defining_relations(view, document)  # the deny expansion (4.2, 7.13)
    listed = list(document["operations"] or [])
    if len(set(listed)) != len(listed):
        out.append(("unknown_operation", "operations: a name is listed twice"))
    for operation in listed:
        if operation not in agent.templates:
            out.append(("unknown_operation", f"operation {operation}: templates/{operation}.rq and .yaml are missing"))
        if operation in PLATFORM_OPERATIONS:
            out.append(("unknown_operation", f"operation {operation} has the name of a platform operation"))
        if str(operation).endswith("__other_region"):
            out.append(("aggregate_rule", f"operation {operation}: a name must not end in __other_region"))
    for operation in sorted(set(agent.templates) - set(listed)):
        out.append(("unknown_operation", f"templates/{operation}.* exists, but the contract does not list {operation}"))
    for operation in document["platform_operations"] or []:
        if operation not in PLATFORM_OPERATIONS:
            out.append(("unknown_operation", f"platform_operations: {operation} is not one of {list(PLATFORM_OPERATIONS)}"))
    guarantees = document["guarantees"] or {}
    if not isinstance(guarantees.get("max_build_age_hours"), int) or not re.match(
            r"^[01]\.\d{3}$", str(guarantees.get("min_quality_score", ""))):
        out.append(("syntax", "guarantees: max_build_age_hours is a whole number, min_quality_score a text like \"0.900\""))
    return out


def _purpose_problems(sources, purpose: str, wanted: dict) -> list:
    purposes = {p.get("id"): p.get("for") or {} for p in (sources.policy.documents["purposes.yaml"].get("purposes") or [])}
    if purpose not in purposes:
        return [("wrong_name", f"purpose {purpose} is not a purpose of the policy")]
    if any(purposes[purpose].get(k) != v for k, v in wanted.items()):
        return [("wrong_name", f"purpose {purpose} is for {purposes[purpose]}, not for {wanted}")]
    return []


def check_settings(name: str, agent) -> list:
    out = []
    settings = agent.settings
    if settings.get("agent") != name:
        out.append(("wrong_name", f"agent.yaml: agent is {settings.get('agent')!r}, the folder is {name!r}"))
    for key in ("display_name", "description"):
        if not isinstance(settings.get(key), str) or not settings.get(key):
            out.append(("syntax", f"agent.yaml needs {key}"))
    if not isinstance(settings.get("max_steps"), int) or settings["max_steps"] < 1:
        out.append(("syntax", "agent.yaml: max_steps is a whole number of at least 1"))
    text = agent.instructions.decode("utf-8", errors="replace")
    if not text.strip():
        out.append(("instructions_rule", "instructions.md is empty"))
    elif len(text) > MAX_INSTRUCTION_CHARACTERS:
        out.append(("instructions_rule", f"instructions.md has {len(text)} characters, at most "
                                         f"{MAX_INSTRUCTION_CHARACTERS}"))
    return out


# --- Projection specs --------------------------------------------------------------------------


def _ends(onto, relation: str, against: bool):
    rel_ = onto.relations[relation]
    return (rel_.range, rel_.domain) if against else (rel_.domain, rel_.range)


def walk_path(onto, path: list, start: str, edges: set) -> tuple[str | None, list, list]:
    """Follow a path of relations from a class: (class it ends at, the steps, problems)."""
    here, steps = start, []
    for number, step in enumerate(path, 1):
        match = STEP_RE.match(str(step))
        relation = match.group(2) if match else None
        if relation not in onto.relations:
            return None, steps, [f"step {number} ({step}) is not a relation of the ontology"]
        if relation not in edges:
            return None, steps, [f"step {number} ({step}) is not an edge of this projection"]
        source, target = _ends(onto, relation, bool(match.group(1)))
        if here is not None and source != here:
            return None, steps, [f"step {number} ({step}) starts at ifp:{source}, not at ifp:{here}"]
        here = target
        steps.append({"edge": f"e_{snake(relation)}", "reverse": bool(match.group(1))})
    return here, steps, []


def chunk_placeholder(onto, view, placeholder: str, subject: str, edges: set):
    """((relation, against, class read, property), None) or (None, why not)."""
    match = CHUNK_PLACEHOLDER_RE.match(placeholder)
    if not match:
        return None, f"{{{placeholder}}} is not {{property}}, {{relation.property}} or {{^relation.property}}"
    against, first, name = match.groups()
    if first is None:
        if onto.prop(subject, name) is None:
            return None, f"ifp:{subject} has no property {name}"
        return (None, False, subject, name), None
    if first not in edges:
        return None, f"{first} is not an edge of this projection"
    source, target = _ends(onto, first, bool(against))
    if source != subject:
        return None, f"{'^' if against else ''}{first} does not start at ifp:{subject}"
    if onto.prop(target, name) is None:
        return None, f"the class at the end of {first} has no property {name}"
    return (first, bool(against), target, name), None


def check_projection(sources, name: str, agent, caps: dict) -> list:
    onto = sources.ontology
    spec = agent.projection
    view = tpl.ContractView(onto, agent.contract.get("terms"))
    out = list(code_findings(spec))
    for key in ("projection", "version", "row_cap", "nodes", "edges"):
        if key not in spec:
            out.append(("syntax", f"projection.yaml needs the key {key}"))
    if out:
        return out
    if spec["projection"] != name:
        out.append(("wrong_name", f"projection is {spec['projection']!r}, the folder is {name!r}"))
    if not isinstance(spec["row_cap"], int) or spec["row_cap"] > int(caps.get("build_row_cap", 0)):
        out.append(("row_cap_too_high", f"row_cap {spec['row_cap']} is above the platform cap "
                                        f"{caps.get('build_row_cap')} (policy/caps.yaml)"))
    nodes = []
    for node in spec["nodes"] or []:
        cls = term_name(node.get("class"))
        if cls not in onto.classes:
            out.append(("unknown_term", f"nodes: {node.get('class')} is not a class of the ontology"))
        elif cls not in view.classes:
            out.append(("term_outside_contract", f"nodes: {node.get('class')} is not a class of the contract"))
        if cls in nodes:
            out.append(("term_outside_contract", f"nodes: {node.get('class')} is listed twice"))
        nodes.append(cls)
    node_set = set(nodes)
    edges = []
    for edge in spec["edges"] or []:
        relation = term_name(edge.get("relation"))
        if relation not in onto.relations:
            out.append(("unknown_term", f"edges: {edge.get('relation')} is not a relation of the ontology"))
            continue
        if relation not in view.relations:
            out.append(("term_outside_contract", f"edges: {edge.get('relation')} is not a relation of the contract"))
        if relation in edges:
            out.append(("term_outside_contract", f"edges: {edge.get('relation')} is listed twice"))
        edges.append(relation)
        for end in _ends(onto, relation, False):
            if end not in node_set:
                out.append(("term_outside_contract", f"edges: {edge.get('relation')} ends at ifp:{end}, which is not a node"))
        out += _weight_problems(onto, view, relation, edge.get("weight") or {})
    edge_set = set(edges)
    for cls in view.classes:
        if cls not in node_set:
            out.append(("term_outside_contract", f"the contract has ifp:{cls}; the projection has no such node"))
    for relation in view.relations:
        if relation not in edge_set:
            out.append(("term_outside_contract", f"the contract has ifp:{relation}; the projection has no such edge"))

    chains = {}
    for chain in spec.get("chains") or []:
        cname = chain.get("name")
        path = chain.get("path") or []
        first = STEP_RE.match(str(path[0])) if path else None
        start = _ends(onto, first.group(2), bool(first.group(1)))[0] if first and first.group(2) in onto.relations else None
        _, _, problems = walk_path(onto, path, start, edge_set)
        out += [("chain_rule", f"chains: {cname}: {p}") for p in problems]
        depth = chain.get("depth")
        if not isinstance(depth, int) or not 1 <= depth <= len(path):
            out.append(("chain_rule", f"chains: {cname}: depth {depth} must be from 1 to the {len(path)} steps of the path"))
        elif depth > int(caps.get("chain_depth_cap", 0)):
            out.append(("chain_rule", f"chains: {cname}: depth {depth} is above the platform cap {caps.get('chain_depth_cap')}"))
        if chain.get("combine") not in COMBINE:
            out.append(("chain_rule", f"chains: {cname}: combine is one of {', '.join(COMBINE)}"))
        if cname in chains:
            out.append(("chain_rule", f"chains: {cname} is listed twice"))
        chains[cname] = start
    for derived in spec.get("derived_edges") or []:
        between = term_name(derived.get("between"))
        if derived.get("algorithm") not in ALGORITHMS:
            out.append(("chain_rule", f"derived_edges: {derived.get('name')}: algorithm is one of {', '.join(ALGORITHMS)}"))
        if between not in node_set:
            out.append(("term_outside_contract", f"derived_edges: {derived.get('name')}: {derived.get('between')} is not a node"))
        if derived.get("via") not in chains:
            out.append(("chain_rule", f"derived_edges: {derived.get('name')}: there is no chain {derived.get('via')}"))
        elif chains[derived["via"]] != between:
            out.append(("chain_rule", f"derived_edges: {derived.get('name')}: the chain {derived['via']} does not start "
                                      f"at {derived.get('between')}"))
    for score in spec.get("scores") or []:
        if score.get("metric") not in METRICS:
            out.append(("chain_rule", f"scores: metric is one of {', '.join(METRICS)}"))
        for text in score.get("nodes") or []:
            if term_name(text) not in node_set:
                out.append(("term_outside_contract", f"scores: {text} is not a node"))
        for text in score.get("edges") or []:
            if term_name(text) not in edge_set:
                out.append(("term_outside_contract", f"scores: {text} is not an edge"))
    for chunk in spec.get("chunks") or []:
        profile = chunk.get("profile")
        subject = term_name(chunk.get("subject"))
        if subject not in node_set:
            out.append(("chunk_rule", f"chunks: {profile}: {chunk.get('subject')} is not a node"))
            continue
        text = chunk.get("text") or ""
        placeholders = tpl.PLACEHOLDER_RE.findall(text)
        if not placeholders:
            out.append(("chunk_rule", f"chunks: {profile}: the text names no property"))
        for placeholder in placeholders:
            found, problem = chunk_placeholder(onto, view, placeholder, subject, edge_set)
            if problem:
                out.append(("chunk_rule", f"chunks: {profile}: {problem}"))
            elif found[3] not in view.has(found[2]):
                out.append(("term_outside_contract", f"chunks: {profile}: the contract has no {found[3]} of "
                                                     f"ifp:{found[2]}; a build does not copy it"))
        for path in chunk.get("refs") or []:
            _, _, problems = walk_path(onto, list(path), subject, edge_set)
            out += [("chunk_rule", f"chunks: {profile}: refs {path}: {p}") for p in problems]
    for series in spec.get("series") or []:
        if series.get("kind") in STREAM_SERIES_KINDS:
            out.append(("stream_source_in_plan", f"series: {series.get('kind')} is a stream series; ticks never enter a build"))
        elif series.get("kind") not in BATCH_SERIES_KINDS:
            out.append(("stream_source_in_plan", f"series: kind is one of {', '.join(BATCH_SERIES_KINDS)}"))
        if term_name(series.get("subjects")) not in node_set:
            out.append(("term_outside_contract", f"series: {series.get('subjects')} is not a node"))
        if not isinstance(series.get("window_days"), int) or series["window_days"] < 1:
            out.append(("syntax", f"series: {series.get('kind')}: window_days is a whole number of at least 1"))
    out += alg.check_subgraphs(view, agent.contract, spec, caps)  # the approved subgraph types (4.2)
    return out


def _weight_problems(onto, view, relation: str, weight: dict) -> list:
    kind = weight.get("kind")
    if kind == "constant":
        if not isinstance(weight.get("value"), str) or not re.match(DECIMAL_PATTERN, weight["value"]):
            return [("syntax", f"edges: ifp:{relation}: a constant weight has a value written as a decimal text")]
        return []
    if kind != "attribute":
        return [("syntax", f"edges: ifp:{relation}: weight kind is constant or attribute")]
    owner, _, name = str(weight.get("source", "")).partition(".")
    if not isinstance(weight.get("scale"), str) or not re.match(DECIMAL_PATTERN, weight["scale"]):
        return [("syntax", f"edges: ifp:{relation}: an attribute weight has a scale written as a decimal text")]
    domain, range_ = _ends(onto, relation, False)
    if owner == relation:
        attribute = onto.attribute(relation, name)
        datatype = attribute.datatype if attribute else None
    elif owner in (domain, range_):
        prop = onto.prop(owner, name)
        datatype = prop.datatype if prop else None
        if prop is not None and name not in view.has(owner):
            return [("term_outside_contract", f"edges: ifp:{relation}: the contract has no {weight['source']}; "
                                              "a build does not copy it")]
    else:
        datatype = None
    if datatype not in ("decimal", "integer"):
        return [("unknown_term", f"edges: ifp:{relation}: {weight.get('source')} is not a number on the relation "
                                 "or on one of its ends")]
    return []


# --- Templates and questions ---------------------------------------------------------------------


def check_templates(sources, name: str, agent) -> dict:
    """Operation -> its problems: the .rq rules (until branch 54), the Cypher checker for a .cypher
    file (drawing 07), the algorithm rules for a template written by the compiler."""
    view = tpl.ContractView(sources.ontology, agent.contract.get("terms"))
    caps = sources.policy.documents.get("caps.yaml") or {}
    out = {}
    for operation, template in agent.templates.items():
        problems = []
        if template.rq is not None:
            if template.spec.get("kind", "graph") != "graph":
                problems.append(("pattern_kind", "a template with a .rq file has the kind graph"))
            problems += tpl.check(view, operation, template.rq, template.spec)
        if template.cypher is not None:
            problems += cyp.check(view, operation, template.cypher, template.spec, caps)
        if template.rq is None and template.cypher is None:
            problems += alg.check(view, operation, template.spec, agent.contract, caps)
        problems += [p for p in code_findings({k: v for k, v in template.spec.items() if k != "result"})
                     if p[0] == "code_in_spec"]
        out[operation] = list(dict.fromkeys(problems))
    return out


def standing_slugs(sources, agent: str) -> set:
    document = sources.policy.documents["wall_scopes.yaml"]
    return {b.get("scope") for b in document.get("standing_builds") or [] if b.get("agent") == agent}


def check_questions(sources, name: str, agent) -> list:
    document = agent.questions
    out = []
    if document.get("agent") != name:
        out.append(("question_rule", f"questions.yaml: agent is {document.get('agent')!r}, the folder is {name!r}"))
    questions = document.get("questions") or []
    seen = {}
    contract = agent.contract
    slugs = standing_slugs(sources, name)
    for question in questions:
        qid = question.get("id")
        for cell in question_cells(question):
            if cell not in CELLS:
                out.append(("question_rule", f"{qid}: there is no cell {cell}"))
            seen[(qid, cell)] = seen.get((qid, cell), 0) + 1
        for scope in question.get("scopes") or []:
            if scope not in slugs:
                out.append(("unknown_scope", f"{qid}: the agent {name} has no standing build in scope {scope}"))
        if question.get("time") not in ("latest", "fixed"):
            out.append(("question_rule", f"{qid}: time is latest or fixed"))
        elif question.get("time") == "fixed" and list(question.get("use") or []) != ["routing"]:
            # generated-layout.md 4.5 (branch 39): an entry for an earlier date is a routing example
            # only: never a publish test (the standing build is latest) nor a suggestion.
            out.append(("question_rule", f"{qid}: an entry with time fixed has use [routing] only"))
        for use in question.get("use") or []:
            if use not in USES:
                out.append(("question_rule", f"{qid}: use {use} is not one of {', '.join(USES)}"))
        for path, value in walk_values(question):
            if isinstance(value, str) and CELL_PLACEHOLDER_RE.search(value):
                out.append(("question_rule", f"{qid}{path}: only {{cell}} and {{CELL}} may stand in braces"))
        out += _question_expect(name, agent, contract, question)
    for (qid, cell), count in sorted(seen.items(), key=lambda kv: (str(kv[0][0]), kv[0][1])):
        if count > 1:
            out.append(("question_rule", f"{qid}: the id is used {count} times in the cell {cell}"))
    return out


def _question_expect(name, agent, contract, question) -> list:
    out = []
    qid = question.get("id")
    expect = question.get("expect") or {}
    operation = expect.get("operation")
    facts = expect.get("facts") or []
    uses = question.get("use") or []
    if operation in (contract.get("platform_operations") or []):
        if "publish_test" in uses:
            out.append(("question_rule", f"{qid}: a publish test runs a template; {operation} is a platform operation"))
        return out
    if operation not in (contract.get("operations") or []) or operation not in agent.templates:
        return [("unknown_operation", f"{qid}: {operation} is not an operation of the contract {name}")]
    spec = agent.templates[operation].spec
    declared = {p.get("name"): p for p in spec.get("parameters") or []}
    given = expect.get("parameters") or {}
    for parameter in sorted(set(given) - set(declared)):
        out.append(("parameter_mismatch", f"{qid}: {operation} has no parameter {parameter}"))
    for parameter in sorted(p for p in declared if declared[p].get("required") and p not in given):
        out.append(("parameter_mismatch", f"{qid}: the parameter {parameter} of {operation} is missing"))
    for cell in question_cells(question):
        for parameter, value in for_cell(given, cell).items():
            if parameter in declared:
                problem = encode_problem(declared[parameter], value)
                if problem:
                    out.append(("parameter_mismatch", f"{qid}: parameter {parameter}: {problem}"))
    columns = {c.get("name"): c for c in cmp.template_columns(agent.templates[operation])}
    for fact in facts:
        for column in (fact.get("values") or {}):
            if column not in columns:
                out.append(("question_rule", f"{qid}: {operation} has no column {column}"))
        for column in (fact.get("contains") or {}):
            if column not in columns:
                out.append(("question_rule", f"{qid}: {operation} has no column {column}"))
            elif columns[column].get("type") != "string":
                out.append(("question_rule", f"{qid}: contains is for a string column; {column} is "
                                             f"{columns[column].get('type')}"))
        if "provenance" in fact and spec.get("aggregate"):
            out.append(("question_rule", f"{qid}: {operation} is a total; a total has no provenance"))
        for key in fact.get("provenance") or {}:
            if key not in ("data_product", "valid_from", "valid_to", "known_at"):
                out.append(("question_rule", f"{qid}: provenance key {key} is unknown"))
    if "publish_test" in uses and not facts and expect.get("fact_count") is None:
        out.append(("question_rule", f"{qid}: a publish test states facts or a fact_count; this one passes whatever "
                                     "the build holds"))
    return out


# --- Systems -------------------------------------------------------------------------------------


def check_system(sources, name: str, system) -> list:
    registration, document = system.registration, system.contract
    out = []
    for key in ("system", "display_name", "owner", "cells", "keycloak_client", "identity", "wall_scope", "purpose",
                "approved_by"):
        if key not in registration:
            out.append(("syntax", f"registration.yaml needs the key {key}"))
    for key in ("contract", "version", "owner", "caller", "projection", "surface", "purpose", "operations",
                "platform_operations", "guarantees"):
        if key not in document:
            out.append(("syntax", f"contract.yaml needs the key {key}"))
    if out:
        return out
    if registration["system"] != name:
        out.append(("wrong_name", f"system is {registration['system']!r}, the folder is {name!r}"))
    if document["contract"] != f"sys-{name}" or document["caller"] != {"kind": "system", "system": name}:
        out.append(("wrong_name", f"the contract is named sys-{name} and its caller is {{kind: system, system: {name}}}"))
    if registration["keycloak_client"] != document["contract"] or registration["identity"] != document["contract"]:
        out.append(("wrong_name", "keycloak_client and identity carry the name of the contract"))
    if registration["purpose"] != document["purpose"]:
        out.append(("wrong_name", "the registration and the contract name different purposes"))
    out += _purpose_problems(sources, document["purpose"], {"session_kind": "system"})
    for cell in registration["cells"] or []:
        if cell not in CELLS:
            out.append(("unknown_scope", f"there is no cell {cell}"))
    own = sources.agents.get(document["projection"])
    if own is None:
        return out + [("unknown_operation", f"there is no projection {document['projection']}")]
    if registration["wall_scope"] != "public":
        out.append(("unknown_scope", "a system reads the scope \"public\" (behind no wall) only in this build"))
    elif registration["wall_scope"] not in standing_slugs(sources, document["projection"]):
        out.append(("unknown_scope", f"the projection {document['projection']} has no standing build in scope "
                                     f"{registration['wall_scope']}"))
    for operation in document["operations"] or []:
        if operation not in (own.contract.get("operations") or []):
            out.append(("unknown_operation", f"{operation} is not an operation of the contract {document['projection']}"))
        elif own.templates.get(operation) and own.templates[operation].spec.get("aggregate"):
            out.append(("unknown_operation", f"{operation} is a total; a system has no cross-region totals"))
    for operation in document["platform_operations"] or []:
        if operation not in (own.contract.get("platform_operations") or []):
            out.append(("unknown_operation", f"{operation} is not a platform operation of the contract "
                                             f"{document['projection']}"))
    if len(set(document["operations"] or [])) != len(document["operations"] or []):
        out.append(("unknown_operation", "operations: a name is listed twice"))
    return out


# --- Compiled outputs ----------------------------------------------------------------------------


def compiled_templates(sources, contract_name: str, document: dict, owner_agent) -> dict:
    """Operation -> compiled template of one contract (an agent's, or a system's over its projection)."""
    view = tpl.ContractView(sources.ontology, owner_agent.contract.get("terms"))
    caps = sources.policy.documents.get("caps.yaml") or {}
    out = {}
    for operation in sorted(document.get("operations") or []):
        template = owner_agent.templates[operation]
        out[operation] = cmp.compile_one(view, contract_name, operation, template, owner_agent.contract, caps)
    return out


def compiled_contract(document: dict, owner_agent, settings: dict | None, display_name: str) -> dict:
    view_terms = owner_agent.contract.get("terms")
    view = tpl.ContractView(None, view_terms)  # terms only; no ontology needed
    caller = dict(document["caller"])
    operations = []
    for operation in sorted(document.get("operations") or []):
        spec = owner_agent.templates[operation].spec
        entry = {"aggregate": bool(spec.get("aggregate")), "engines": cmp.engines_of(owner_agent.templates[operation]),
                 "kind": spec.get("kind", "graph"), "name": operation, "summary": spec.get("summary")}
        if spec.get("aggregate") and spec.get("cross_region") is False:
            entry["cross_region"] = False  # a total that stays in its cell (layout 4.4, branch 39)
        operations.append(entry)
    guarantees = document.get("guarantees") or {}
    return {
        "agent": caller.get("agent"),
        "caller": caller,
        "contract": document["contract"],
        "description": settings.get("description") if settings else None,
        "display_name": display_name,
        "guarantees": {"max_build_age_hours": int(guarantees.get("max_build_age_hours", 0)),
                       "min_quality_score": str(guarantees.get("min_quality_score"))},
        "max_steps": settings.get("max_steps") if settings else None,
        "operations": operations,
        "owner": document["owner"],
        "platform_operations": sorted(document.get("platform_operations") or []),
        "projection": document["projection"],
        "purpose": document["purpose"],
        "surface": document["surface"],
        "terms": view.terms_document(),
        "version": str(document["version"]),
    }


def _column(prop) -> dict:
    item = {"name": snake(prop.name), "type": SQL_TYPE[prop.datatype]}
    if prop.datatype == "decimal":
        item["scale"] = prop.scale
    return item


def builder_plan(sources, agent) -> dict:
    onto = sources.ontology
    spec = agent.projection
    view = tpl.ContractView(onto, agent.contract.get("terms"))
    edge_set = {term_name(e["relation"]) for e in spec["edges"]}
    nodes, tables = [], set()
    for entry in spec["nodes"]:
        cls = term_name(entry["class"])
        tables.add(f"rec.{snake(cls)}")
        nodes.append({"build_table": f"n_{snake(cls)}", "class": f"ifp:{cls}", "columns": [_column(p) for p in view.props(cls)],
                      "record_table": f"rec.{snake(cls)}"})
    edges = []
    for entry in spec["edges"]:
        relation = term_name(entry["relation"])
        rel_ = onto.relations[relation]
        tables.add(f"rec.rel_{snake(relation)}")
        weight = dict(entry["weight"])
        if weight["kind"] == "attribute":
            owner, _, prop = weight["source"].partition(".")
            table = f"e_{snake(relation)}" if owner == relation else f"n_{snake(owner)}"
            weight = {"column": snake(prop), "kind": "attribute", "scale": str(weight["scale"]), "table": table}
        else:
            weight = {"kind": "constant", "value": str(weight["value"])}
        edge = {"build_table": f"e_{snake(relation)}", "from": f"n_{snake(rel_.domain)}", "record_table": f"rec.rel_{snake(relation)}",
                "relation": f"ifp:{relation}", "to": f"n_{snake(rel_.range)}", "weight": weight}
        if rel_.attributes:
            edge["attributes"] = [_column(a) for a in rel_.attributes]
        edges.append(edge)
    chains = []
    for chain in spec.get("chains") or []:
        _, steps, _ = walk_path(onto, chain["path"], None, edge_set)
        chains.append({"combine": chain["combine"], "depth": int(chain["depth"]), "name": chain["name"], "steps": steps,
                       "table": f"reach_{chain['name']}"})
    derived = [{"algorithm": d["algorithm"], "between": f"n_{snake(term_name(d['between']))}", "name": d["name"],
                "table": f"d_{d['name']}", "top_k": int(d["top_k"]), "via": f"reach_{d['via']}"}
               for d in spec.get("derived_edges") or []]
    scores = [{"edges": [f"e_{snake(term_name(e))}" for e in s.get("edges") or []], "metric": s["metric"],
               "nodes": [f"n_{snake(term_name(n))}" for n in s.get("nodes") or []]} for s in spec.get("scores") or []]
    chunks = []
    for chunk in spec.get("chunks") or []:
        subject = term_name(chunk["subject"])
        refs = []
        for placeholder in tpl.PLACEHOLDER_RE.findall(chunk["text"]):
            found, _ = chunk_placeholder(onto, view, placeholder, subject, edge_set)
            if found and found[0]:
                refs.append([{"edge": f"e_{snake(found[0])}", "reverse": found[1]}])
        for path in chunk.get("refs") or []:
            _, steps, _ = walk_path(onto, list(path), subject, edge_set)
            refs.append(steps)
        chunks.append({"profile": chunk["profile"], "refs": refs, "subject": f"n_{snake(subject)}", "text": chunk["text"]})
    series, kinds = [], set()
    for item in spec.get("series") or []:
        kinds.add(item["kind"])
        series.append({"kind": item["kind"], "subject_table": f"n_{snake(term_name(item['subjects']))}",
                       "window_days": int(item["window_days"])})
    sources_ = feeding_products(sources, tables, kinds)
    return {
        "chains": chains, "chunks": chunks, "derived_edges": derived, "edges": edges,
        "extraction": {"enabled": bool((spec.get("extraction") or {}).get("enabled", False))},
        "nodes": nodes, "projection": spec["projection"], "row_cap": int(spec["row_cap"]), "scores": scores,
        "series": series, "sources": sorted(p for p, mode in sources_ if mode == "batch"),
        "version": str(spec["version"]),
    }


def feeding_products(sources, tables: set, kinds: set) -> list:
    """(product id, ingest mode) of every product that writes one of the tables or series kinds."""
    out = set()
    for product in sources.products:
        mode = (product.product.get("ingest") or {}).get("mode")
        for obj in ((product.mapping or {}).get("objects") or {}).values():
            for entity in obj.get("entities") or []:
                if f"rec.{snake(local(entity.get('class', '')))}" in tables:
                    out.add((product.id, mode))
            for relation in obj.get("relations") or []:
                if f"rec.rel_{snake(local(relation.get('relation', '')))}" in tables:
                    out.add((product.id, mode))
            for item in obj.get("series") or []:
                if item.get("kind") in kinds:
                    out.add((product.id, mode))
    return sorted(out)


def question_forms(name: str, document: dict) -> tuple[dict, dict]:
    """The routing form and the test form of questions.yaml (4.5)."""
    entries = []
    for question in document.get("questions") or []:
        entry = {key: question[key] for key in question}
        entry["cells"] = question_cells(question)
        entries.append(entry)
    entries.sort(key=lambda q: (str(q.get("id")), q["cells"][0]))
    routing = []
    for entry in entries:
        form = {key: entry[key] for key in ROUTING_KEYS if key in entry}
        expect = entry.get("expect") or {}
        form["expect"] = {key: expect[key] for key in ("operation", "parameters") if key in expect}
        routing.append(form)
    tests = [entry for entry in entries if "publish_test" in (entry.get("use") or [])]
    return {"agent": name, "questions": routing}, {"agent": name, "questions": tests}
