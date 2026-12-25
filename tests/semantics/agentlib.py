"""Helpers of the agent and system checks.

The checks read agents/<agent>/ and systems/<system>/ and compare them with
docs/contracts/generated-layout.md, sections 4, 6 and 8, and with
docs/contracts/demo-world.md. Each check is a function that returns a list of
findings. A finding has a code and a plain sentence. Codes that the compiler
of the contract also has (section 8) carry the same name here:

    unknown_term, term_outside_contract, forbidden_sparql, parameter_mismatch,
    subject_class, column_type, row_cap_too_high, unknown_operation,
    unknown_scope, aggregate_rule, missing_scale, chain_rule, chunk_rule,
    question_rule, instructions_rule

The other codes are rules of this checker. Every one is listed in
agents/TESTPLAN.md.

Nothing here writes a file or talks to a network.
"""

from __future__ import annotations

import datetime
import decimal
import functools
import pathlib
import re
from typing import NamedTuple

import jsonschema
import yaml
from pyparsing import ParseResults
from rdflib import Literal, URIRef, Variable
from rdflib.namespace import RDF, RDFS, XSD
from rdflib.plugins.sparql.algebra import translateQuery
from rdflib.plugins.sparql.parser import parseQuery, parseUpdate
from rdflib.plugins.sparql.parserutils import CompValue

import semlib
from semlib import HERE, ID, IFP, ROOT

AGENTS_DIR = ROOT / "agents"
SYSTEMS_DIR = ROOT / "systems"
FIXTURES = HERE / "fixtures" / "agents"


class Finding(NamedTuple):
    code: str
    message: str


def codes(findings) -> set[str]:
    return {finding.code for finding in findings}


def report(findings) -> str:
    return "\n".join(f"{finding.code}: {finding.message}" for finding in findings)


# --- Reading YAML -------------------------------------------------------------


class _StrictLoader(yaml.SafeLoader):
    """The safe loader, and a key written twice in one mapping is an error."""

    def construct_mapping(self, node, deep=False):
        seen = []
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=True)
            if key in seen:
                raise yaml.constructor.ConstructorError(
                    None, None, f"the key {key!r} is written twice", key_node.start_mark
                )
            seen.append(key)
        return super().construct_mapping(node, deep)


def load_text(text: str):
    return yaml.load(text, Loader=_StrictLoader)  # noqa: S506 - a subclass of the safe loader


def load(path: pathlib.Path):
    return load_text(path.read_text(encoding="utf-8"))


def walk_values(document, path=""):
    """Every leaf of a YAML document with the path that leads to it."""
    if isinstance(document, dict):
        for key, value in document.items():
            yield from walk_values(value, f"{path}/{key}")
    elif isinstance(document, list):
        for index, value in enumerate(document):
            yield from walk_values(value, f"{path}/{index}")
    else:
        yield path, document


def float_paths(document) -> list[str]:
    """Places where a number with a decimal point is not written as text.

    Values are compared as text (generated-layout.md, 4.5: "4.5"), and a
    binary fraction does not hold 0.1 exactly. So decimals are always text.
    """
    return [path for path, value in walk_values(document) if isinstance(value, float)]


# --- The fixtures and the schemas ----------------------------------------------


@functools.lru_cache(maxsize=None)
def demo_world() -> dict:
    return load(FIXTURES / "demo_world.yaml")


AGENTS = tuple(demo_world()["agents"])
PLATFORM_OPERATIONS = tuple(demo_world()["platform_operations"])
CELLS = tuple(demo_world()["cells"])
# generated-layout.md, 4.3: what a chunk about one of these classes names
# without a placeholder, as the path its "refs" must list (class -> path).
CHUNK_REFS = {cls: tuple(path) for cls, path in demo_world()["chunk_refs"].items()}


@functools.lru_cache(maxsize=None)
def schemas(name: str) -> dict:
    """The schemas of one file of schemas/, each made whole with the shared parts."""
    document = load(HERE / "schemas" / name)
    shared = document.get("$defs", {})
    return {key: {**schema, "$defs": shared} for key, schema in document["schemas"].items()}


def schema_findings(document, schema: dict) -> list[Finding]:
    jsonschema.Draft202012Validator.check_schema(schema)
    validator = jsonschema.Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(document), key=lambda error: [str(p) for p in error.path])
    out = [
        Finding("schema", f"/{'/'.join(str(p) for p in error.path)}: {error.message}") for error in errors
    ]
    out += [Finding("float", f"{path}: write a decimal number as text") for path in float_paths(document)]
    return out


# --- The files of an agent -----------------------------------------------------

AGENT_FILES = ("contract.yaml", "projection.yaml", "questions.yaml", "instructions.md", "agent.yaml")


def agent_dir(agent: str) -> pathlib.Path:
    return AGENTS_DIR / agent


@functools.lru_cache(maxsize=None)
def contract(agent: str) -> dict:
    return load(agent_dir(agent) / "contract.yaml")


@functools.lru_cache(maxsize=None)
def projection(agent: str) -> dict:
    return load(agent_dir(agent) / "projection.yaml")


@functools.lru_cache(maxsize=None)
def questions(agent: str) -> dict:
    return load(agent_dir(agent) / "questions.yaml")


@functools.lru_cache(maxsize=None)
def settings(agent: str) -> dict:
    return load(agent_dir(agent) / "agent.yaml")


def instructions(agent: str) -> str:
    return (agent_dir(agent) / "instructions.md").read_text(encoding="utf-8")


def template_names(agent: str) -> list[str]:
    """The base names found in templates/, whatever the file type."""
    folder = agent_dir(agent) / "templates"
    return sorted({path.stem for path in folder.iterdir() if path.is_file()}) if folder.is_dir() else []


def template_text(agent: str, operation: str) -> str:
    return (agent_dir(agent) / "templates" / f"{operation}.rq").read_text(encoding="utf-8")


@functools.lru_cache(maxsize=None)
def template_spec(agent: str, operation: str) -> dict:
    return load(agent_dir(agent) / "templates" / f"{operation}.yaml")


def all_templates() -> list[tuple[str, str]]:
    return [(agent, operation) for agent in AGENTS for operation in template_names(agent)]


# generated-layout.md 4.4, "Three kinds" (from branch 43): a look-up (graph, the default) has a
# .rq (until branch 54) and may have a .cypher; a traversal is .yaml + .cypher; an algorithm is
# the .yaml alone. The kinds traversal and algorithm run on Neo4j only: they have no SPARQL form,
# so the checks that read or run the .rq do not apply to them. The compiler's checker
# (traversal_rule, algorithm_rule, the deny filter) and the Cypher checks are theirs.
NEO4J_ONLY_KINDS = ("traversal", "algorithm")
TEMPLATE_FILES = {"graph": {".rq", ".yaml"}, "traversal": {".yaml", ".cypher"}, "algorithm": {".yaml"}}


def template_kind(agent: str, operation: str) -> str:
    """The kind of a template (its .yaml), graph when the key or the file is absent."""
    path = agent_dir(agent) / "templates" / f"{operation}.yaml"
    if not path.is_file():
        return "graph"
    spec = template_spec(agent, operation)
    return spec.get("kind", "graph") if isinstance(spec, dict) else "graph"


def sparql_templates() -> list[tuple[str, str]]:
    """The templates with a SPARQL form: the look-ups (kind graph)."""
    return [(agent, operation) for agent, operation in all_templates()
            if template_kind(agent, operation) not in NEO4J_ONLY_KINDS]


def yaml_files(agent: str) -> list[pathlib.Path]:
    return sorted(agent_dir(agent).rglob("*.yaml"))


# --- The ontology, as the checks need it -----------------------------------------

TERM_RE = re.compile(r"^ifp:([A-Za-z][A-Za-z0-9]*)$")

LINK_TERMS = frozenset({IFP.Link, IFP.linkRelation, IFP.linkFrom, IFP.linkTo, IFP.weight})
# Teams never write the build-identity check or the provenance pattern
# (generated-layout.md, 4.4): the compiler inserts both.
COMPILER_TERMS = frozenset(
    {
        IFP.Build,
        IFP.buildId,
        IFP.buildProjection,
        IFP.buildWallScope,
        IFP.buildRegion,
        IFP.recSource,
        IFP.recValidFrom,
        IFP.recValidTo,
        IFP.recKnownAt,
    }
)
NUMBER_TYPES = frozenset({XSD.decimal, XSD.integer})
# The type of a result column (section 4.4) for each type of the ontology.
COLUMN_TYPE = {
    XSD.string: "string",
    XSD.integer: "integer",
    XSD.decimal: "decimal",
    XSD.boolean: "boolean",
    XSD.date: "date",
    XSD.dateTime: "dateTime",
}


def term(text: str) -> URIRef | None:
    """ifp:Name -> the address; None when the text has another form."""
    match = TERM_RE.match(str(text))
    return IFP[match.group(1)] if match else None


@functools.lru_cache(maxsize=None)
def classes() -> frozenset:
    return frozenset(semlib.all_classes())


@functools.lru_cache(maxsize=None)
def relations() -> frozenset:
    return frozenset(semlib.all_relations())


@functools.lru_cache(maxsize=None)
def value_properties() -> frozenset:
    return frozenset(semlib.all_properties())


@functools.lru_cache(maxsize=None)
def relation_ends(relation: URIRef) -> tuple[URIRef, URIRef]:
    graph = semlib.terms_graph()
    return graph.value(relation, RDFS.domain), graph.value(relation, RDFS.range)


@functools.lru_cache(maxsize=None)
def class_properties(cls: URIRef) -> dict:
    """The value properties of a class with their types, from its shape."""
    return {
        shape["path"]: shape["datatype"]
        for shape in semlib.property_shapes(semlib.node_shape_of(cls))
        if shape["path"] in value_properties()
    }


@functools.lru_cache(maxsize=None)
def relation_attributes(relation: URIRef) -> dict:
    """The attributes of a relation: name -> type."""
    return {
        attribute["names"][0]: attribute["datatypes"][0]
        for attribute in semlib.attributes(relation)
        if attribute["names"] and attribute["datatypes"]
    }


@functools.lru_cache(maxsize=None)
def value_types() -> dict:
    """A value property or a relation attribute (as a term) -> the column types it can give."""
    out = {}
    for cls in classes():
        for path, datatype in class_properties(cls).items():
            out.setdefault(path, set()).add(COLUMN_TYPE.get(datatype))
    for relation in relations():
        for name, datatype in relation_attributes(relation).items():
            out.setdefault(IFP[name], set()).add(COLUMN_TYPE.get(datatype))
    return {address: frozenset(kinds - {None}) for address, kinds in out.items()}


@functools.lru_cache(maxsize=None)
def scales() -> dict:
    """A decimal property or relation attribute (as a term) -> its fixed scale (section 2.4)."""
    found = semlib.scales(semlib.terms_graph())
    return {IFP[name]: scale for kind in ("properties", "attributes") for name, scale in found[kind].items()}


def fixed(value, scale: int) -> str:
    """A decimal written with exactly `scale` decimals, rounded half up; a zero has no minus sign."""
    number = decimal.Decimal(str(value)).quantize(decimal.Decimal(1).scaleb(-scale), rounding=decimal.ROUND_HALF_UP)
    return f"{abs(number):f}" if number == 0 else f"{number:f}"


@functools.lru_cache(maxsize=None)
def all_attribute_terms() -> frozenset:
    """An attribute is read on the link node as ifp:<attribute name>."""
    return frozenset(IFP[name] for relation in relations() for name in relation_attributes(relation))


def known_term(address: URIRef) -> bool:
    return (
        address in classes()
        or address in relations()
        or address in value_properties()
        or address in all_attribute_terms()
        or address in LINK_TERMS
        or address in COMPILER_TERMS
    )


class Vocabulary(NamedTuple):
    classes: frozenset
    relations: frozenset
    properties: frozenset
    attributes: frozenset

    def holds(self, address: URIRef) -> bool:
        return (
            address in self.classes
            or address in self.relations
            or address in self.properties
            or address in self.attributes
        )


def contract_properties(contract_document: dict) -> dict:
    """Class -> the properties the contract has for it (section 4.2).

    A class listed under terms.properties has only the listed ones; a class
    that is not listed keeps all its properties. This limits what a template
    may read and what a build copies.
    """
    terms = contract_document["terms"]
    listed = {term(cls): values for cls, values in (terms.get("properties") or {}).items()}
    out = {}
    for cls in filter(None, (term(c) for c in terms["classes"])):
        if cls in listed:
            out[cls] = frozenset(filter(None, (term(p) for p in listed[cls]))) & frozenset(class_properties(cls))
        elif cls in classes():
            out[cls] = frozenset(class_properties(cls))
    return out


def vocabulary(contract_document: dict) -> Vocabulary:
    """The terms a template of this contract may use (section 4.2).

    A class not listed under terms.properties brings all its properties.
    """
    terms = contract_document["terms"]
    contract_classes = frozenset(filter(None, (term(c) for c in terms["classes"])))
    contract_relations = frozenset(filter(None, (term(r) for r in terms["relations"])))
    properties = set()
    for found in contract_properties(contract_document).values():
        properties |= found
    attributes = frozenset(
        IFP[name] for relation in contract_relations for name in relation_attributes(relation)
    )
    return Vocabulary(contract_classes, contract_relations, frozenset(properties), attributes)


# --- Contracts -------------------------------------------------------------------


def check_contract(agent: str, document: dict, operations_found: dict[str, set[str]]) -> list[Finding]:
    """The rules of section 4.2 that a schema cannot say.

    operations_found: base name -> the file types found in templates/.
    """
    out = []
    facts = demo_world()["per_agent"][agent]
    for key in ("contract", "projection"):
        if document[key] != agent:
            out.append(Finding("wrong_name", f"{key} is {document[key]!r}, the folder is {agent!r}"))
    if document["caller"] != {"kind": "agent", "agent": agent}:
        out.append(Finding("wrong_name", f"caller must be the agent {agent!r}"))
    for key in ("surface", "purpose"):
        if document[key] != facts[key]:
            out.append(Finding("demo_world", f"{key} is {document[key]!r}, the demo world says {facts[key]!r}"))

    terms = document["terms"]
    for kind, known in (("classes", classes()), ("relations", relations())):
        seen = set()
        for text in terms[kind]:
            address = term(text)
            if address not in known:
                out.append(Finding("unknown_term", f"terms.{kind}: {text} is not in the ontology"))
            if text in seen:
                out.append(Finding("duplicate", f"terms.{kind}: {text} is listed twice"))
            seen.add(text)
    contract_classes = {term(c) for c in terms["classes"]}
    for text in terms["relations"]:
        address = term(text)
        if address in relations():
            for end in relation_ends(address):
                if end not in contract_classes:
                    out.append(
                        Finding(
                            "relation_end_outside_contract",
                            f"{text} ends at {semlib.curie(end)}, which is not a class of the contract",
                        )
                    )
    for cls_text, listed in (terms.get("properties") or {}).items():
        cls = term(cls_text)
        if cls not in contract_classes:
            out.append(Finding("unknown_term", f"terms.properties: {cls_text} is not a class of the contract"))
            continue
        for text in listed:
            if term(text) not in class_properties(cls):
                out.append(Finding("unknown_term", f"terms.properties: {cls_text} has no property {text}"))

    # From branch 43: the deny expansion names relations of this contract only (deny_expansion_rule).
    for entry in document.get("defining_relations") or []:
        if entry.get("relation") not in (document["terms"].get("relations") or []) or \
                entry.get("deny") not in ("subject", "object"):
            out.append(Finding("deny_expansion_rule", f"defining_relations: {entry} is not a relation of the "
                                                      f"contract with deny subject or object"))

    listed_operations = document["operations"]
    if len(set(listed_operations)) != len(listed_operations):
        out.append(Finding("duplicate", "operations: a name is listed twice"))
    for name in listed_operations:
        found = operations_found.get(name, set())
        kind = template_kind(agent, name) if ".yaml" in found else "graph"
        if kind == "graph":
            # Phase H: the Cypher form (.cypher) may stand beside the pair until branch 54.
            if found - {".cypher"} != TEMPLATE_FILES["graph"]:
                out.append(
                    Finding("unknown_operation", f"operation {name}: templates/{name}.rq and .yaml must both exist")
                )
        elif found != TEMPLATE_FILES.get(kind, set()):
            wanted = " and ".join(f"{name}{suffix}" for suffix in sorted(TEMPLATE_FILES.get(kind, ())))
            out.append(Finding("unknown_operation", f"operation {name} ({kind}): templates/ holds exactly {wanted}"))
        if name in PLATFORM_OPERATIONS:
            out.append(Finding("duplicate", f"operation {name} has the name of a platform operation"))
        if name.endswith("__other_region"):
            out.append(Finding("aggregate_rule", f"operation {name}: a name must not end in __other_region"))
    for name in sorted(set(operations_found) - set(listed_operations)):
        out.append(Finding("operation_not_listed", f"templates/{name}.* exists, the contract does not list {name}"))

    platform = document["platform_operations"]
    if len(set(platform)) != len(platform):
        out.append(Finding("duplicate", "platform_operations: a name is listed twice"))
    for name in sorted(set(facts["operations"]) - set(listed_operations)):
        out.append(Finding("demo_world", f"the demo world names the operation {name}; the contract lacks it"))
    for name in sorted(set(facts["platform_operations"]) - set(platform)):
        out.append(Finding("demo_world", f"the demo world calls the platform operation {name}; the contract lacks it"))
    return out


# --- Projection specs --------------------------------------------------------------

PLACEHOLDER_RE = re.compile(r"\{([^{}]*)\}")
# {property}, {relation.property} or, against the direction, {^relation.property}.
CHUNK_PLACEHOLDER_RE = re.compile(r"^(?:(\^?)([a-z][A-Za-z0-9]*)\.)?([a-z][A-Za-z0-9]*)$")
STEP_RE = re.compile(r"^(\^?)ifp:([a-z][A-Za-z0-9]*)$")


def chain_ends(path: list[str]) -> tuple[URIRef | None, URIRef | None, list[str]]:
    """The class a chain starts at, the class it ends at, and what is wrong with it."""
    problems = []
    start = end = None
    for number, step in enumerate(path, 1):
        match = STEP_RE.match(step)
        relation = IFP[match.group(2)] if match else None
        if relation not in relations():
            problems.append(f"step {number} ({step}) is not a relation of the ontology")
            return start, None, problems
        source, target = relation_ends(relation)
        if match.group(1):
            source, target = target, source
        if number == 1:
            start = source
        elif source != end:
            problems.append(
                f"step {number} ({step}) starts at {semlib.curie(source)}, "
                f"the step before it ends at {semlib.curie(end)}"
            )
        end = target
    return start, end, problems


def walk_path(path: list[str], start: URIRef, edges: set) -> tuple[URIRef | None, list[str]]:
    """Follow a path of relations from a class. Returns the class it ends at and what is wrong.

    A step is ifp:<relation>, or ^ifp:<relation> against the direction. Every
    step is an edge of the projection and starts where the step before ended.
    """
    here = start
    for number, step in enumerate(path, 1):
        match = STEP_RE.match(str(step))
        relation = IFP[match.group(2)] if match else None
        if relation not in relations():
            return None, [f"step {number} ({step}) is not a relation of the ontology"]
        if relation not in edges:
            return None, [f"step {number} ({step}) is not an edge of this projection"]
        source, target = relation_ends(relation)
        if match.group(1):
            source, target = target, source
        if source != here:
            return None, [f"step {number} ({step}) starts at {semlib.curie(source)}, not at {semlib.curie(here)}"]
        here = target
    return here, []


def chunk_placeholder(placeholder: str, subject: URIRef, edges: set) -> tuple[tuple | None, str | None]:
    """One placeholder of a chunk text: ((relation, against, class read, property), None) or (None, why not).

    relation is None for a property of the subject itself.
    """
    match = CHUNK_PLACEHOLDER_RE.match(placeholder)
    if not match:
        return None, f"{{{placeholder}}} is not {{property}}, {{relation.property}} or {{^relation.property}}"
    against, first, name = match.groups()
    if first is None:
        if IFP[name] not in class_properties(subject):
            return None, f"{semlib.curie(subject)} has no property {name}"
        return (None, False, subject, IFP[name]), None
    relation = IFP[first]
    if relation not in edges:
        return None, f"{first} is not an edge of this projection"
    source, target = relation_ends(relation)
    if against:
        source, target = target, source
    if source != subject:
        return None, f"{'^' if against else ''}{first} does not start at {semlib.curie(subject)}"
    if IFP[name] not in class_properties(target):
        return None, f"the class at the end of {first} has no property {name}"
    return (relation, bool(against), target, IFP[name]), None


def check_projection(spec: dict, row_cap: int, chain_depth_cap: int | None = None) -> list[Finding]:
    """The rules of section 4.3 that a schema cannot say."""
    out = []
    if chain_depth_cap is None:
        chain_depth_cap = demo_world()["chain_depth_cap"]
    if spec["row_cap"] > row_cap:
        out.append(Finding("row_cap_too_high", f"row_cap {spec['row_cap']} is above the platform cap {row_cap}"))

    nodes = []
    for node in spec["nodes"]:
        address = term(node["class"])
        if address not in classes():
            out.append(Finding("unknown_term", f"nodes: {node['class']} is not a class of the ontology"))
        if address in nodes:
            out.append(Finding("duplicate", f"nodes: {node['class']} is listed twice"))
        nodes.append(address)
    node_set = set(nodes)

    edges = []
    for edge in spec["edges"]:
        relation = term(edge["relation"])
        if relation not in relations():
            out.append(Finding("unknown_term", f"edges: {edge['relation']} is not a relation of the ontology"))
            continue
        if relation in edges:
            out.append(Finding("duplicate", f"edges: {edge['relation']} is listed twice"))
        edges.append(relation)
        for end in relation_ends(relation):
            if end not in node_set:
                out.append(
                    Finding("edge_end_missing", f"edges: {edge['relation']} ends at {semlib.curie(end)}, which is not a node")
                )
        weight = edge["weight"]
        if weight["kind"] == "attribute":
            owner, _, name = weight["source"].partition(".")
            ends = relation_ends(relation)
            if owner == semlib.local(relation):
                datatype = relation_attributes(relation).get(name)
            elif IFP[owner] in ends:
                datatype = class_properties(IFP[owner]).get(IFP[name])
            else:
                datatype = None
            if datatype not in NUMBER_TYPES:
                out.append(
                    Finding(
                        "weight_source",
                        f"edges: {edge['relation']}: {weight['source']} is not a number on the relation or on one of its ends",
                    )
                )
    edge_set = set(edges)

    chain_start = {}
    for chain in spec["chains"]:
        name = chain["name"]
        if name in chain_start:
            out.append(Finding("duplicate", f"chains: {name} is listed twice"))
        start, _, problems = chain_ends(chain["path"])
        chain_start[name] = start
        out += [Finding("chain_rule", f"chains: {name}: {problem}") for problem in problems]
        for step in chain["path"]:
            match = STEP_RE.match(step)
            if match and IFP[match.group(2)] in relations() and IFP[match.group(2)] not in edge_set:
                out.append(Finding("not_an_edge", f"chains: {name}: {step} is not an edge of this projection"))
        if not 1 <= chain["depth"] <= len(chain["path"]):
            out.append(
                Finding(
                    "chain_rule",
                    f"chains: {name}: depth {chain['depth']} must be from 1 to the {len(chain['path'])} steps of the path",
                )
            )
        elif chain["depth"] > chain_depth_cap:
            out.append(
                Finding("chain_rule", f"chains: {name}: depth {chain['depth']} is above the platform cap {chain_depth_cap}")
            )

    seen = set()
    for derived in spec["derived_edges"]:
        name = derived["name"]
        if name in seen:
            out.append(Finding("duplicate", f"derived_edges: {name} is listed twice"))
        seen.add(name)
        between = term(derived["between"])
        if between not in node_set:
            out.append(Finding("not_a_node", f"derived_edges: {name}: {derived['between']} is not a node"))
        if derived["via"] not in chain_start:
            out.append(Finding("derived_edge_mismatch", f"derived_edges: {name}: there is no chain {derived['via']}"))
        elif chain_start[derived["via"]] != between:
            out.append(
                Finding(
                    "derived_edge_mismatch",
                    f"derived_edges: {name}: the chain {derived['via']} does not start at {derived['between']}",
                )
            )

    for score in spec["scores"]:
        for text in score["nodes"]:
            if term(text) not in node_set:
                out.append(Finding("not_a_node", f"scores: {score['metric']}: {text} is not a node"))
        for text in score["edges"]:
            if term(text) not in edge_set:
                out.append(Finding("not_an_edge", f"scores: {score['metric']}: {text} is not an edge"))

    seen = set()
    for chunk in spec["chunks"]:
        profile = chunk["profile"]
        if profile in seen:
            out.append(Finding("duplicate", f"chunks: {profile} is listed twice"))
        seen.add(profile)
        subject = term(chunk["subject"])
        if subject not in node_set:
            out.append(Finding("not_a_node", f"chunks: {profile}: {chunk['subject']} is not a node"))
            continue
        placeholders = PLACEHOLDER_RE.findall(chunk["text"])
        if not placeholders:
            out.append(Finding("chunk_rule", f"chunks: {profile}: the text names no property"))
        for placeholder in placeholders:
            _, problem = chunk_placeholder(placeholder, subject, edge_set)
            if problem:
                out.append(Finding("chunk_rule", f"chunks: {profile}: {problem}"))
        if "{" in PLACEHOLDER_RE.sub("", chunk["text"]) or "}" in PLACEHOLDER_RE.sub("", chunk["text"]):
            out.append(Finding("chunk_rule", f"chunks: {profile}: a brace is not closed"))
        # "refs": the paths to the entities the text, or the id of the subject,
        # names without a placeholder. Each path starts at the subject and
        # walks edges of the projection.
        paths = [list(path) for path in chunk.get("refs") or []]
        for path in paths:
            _, problems = walk_path(path, subject, edge_set)
            out += [Finding("chunk_rule", f"chunks: {profile}: refs {path}: {problem}") for problem in problems]
        wanted = CHUNK_REFS.get(semlib.local(subject))
        if wanted and not any(tuple(path[: len(wanted)]) == wanted for path in paths):
            out.append(
                Finding(
                    "chunk_rule",
                    f"chunks: {profile}: a chunk about a {semlib.local(subject)} names entities without a placeholder; "
                    f"refs must hold a path that starts with {list(wanted)}",
                )
            )

    seen = set()
    for series in spec["series"]:
        if series["kind"] in seen:
            out.append(Finding("duplicate", f"series: {series['kind']} is listed twice"))
        seen.add(series["kind"])
        if term(series["subjects"]) not in node_set:
            out.append(Finding("not_a_node", f"series: {series['kind']}: {series['subjects']} is not a node"))
    return out


def check_projection_serves(agent: str, spec: dict, contract_document: dict) -> list[Finding]:
    """The projection holds what the contract and the demo world need."""
    out = []
    facts = demo_world()["per_agent"][agent]
    if spec["projection"] != agent:
        out.append(Finding("wrong_name", f"projection is {spec['projection']!r}, the folder is {agent!r}"))
    nodes = {node["class"] for node in spec["nodes"]}
    edges = {edge["relation"] for edge in spec["edges"]}
    for text in contract_document["terms"]["classes"]:
        if text not in nodes:
            out.append(Finding("term_outside_projection", f"the contract uses {text}; the projection has no such node"))
    for text in contract_document["terms"]["relations"]:
        if text not in edges:
            out.append(Finding("term_outside_projection", f"the contract uses {text}; the projection has no such edge"))
    # The other way round: a projection lists only terms of its own contract,
    # and a chunk text or a weight source uses only the properties the
    # contract has for the class (a build copies no other).
    for text in sorted(nodes - set(contract_document["terms"]["classes"])):
        out.append(Finding("term_outside_contract", f"nodes: {text} is not a class of the contract"))
    for text in sorted(edges - set(contract_document["terms"]["relations"])):
        out.append(Finding("term_outside_contract", f"edges: {text} is not a relation of the contract"))
    has = contract_properties(contract_document)
    edge_set = {term(text) for text in edges} & relations()
    for edge in spec["edges"]:
        weight = edge["weight"]
        if weight["kind"] == "attribute":
            owner, _, name = weight["source"].partition(".")
            if IFP[owner] in has and IFP[name] in class_properties(IFP[owner]) and IFP[name] not in has[IFP[owner]]:
                out.append(
                    Finding("term_outside_contract", f"edges: {edge['relation']}: the contract has no {weight['source']}; a build does not copy it")
                )
    for chunk in spec["chunks"]:
        subject = term(chunk["subject"])
        if subject not in classes():
            continue
        for placeholder in PLACEHOLDER_RE.findall(chunk["text"]):
            found, _ = chunk_placeholder(placeholder, subject, edge_set)
            if found and found[2] in has and found[3] not in has[found[2]]:
                out.append(
                    Finding(
                        "term_outside_contract",
                        f"chunks: {chunk['profile']}: the contract has no {semlib.local(found[3])} of "
                        f"{semlib.curie(found[2])}; a build does not copy it",
                    )
                )
    for name in facts["classes"]:
        if f"ifp:{name}" not in nodes:
            out.append(Finding("demo_world", f"the demo world puts ifp:{name} in this projection; it is missing"))
    kinds = sorted(series["kind"] for series in spec["series"])
    if kinds != sorted(facts["series"]):
        out.append(Finding("demo_world", f"series are {kinds}, the demo world says {sorted(facts['series'])}"))
    return out


# --- SPARQL ------------------------------------------------------------------------

BLANK_RE = re.compile(r"\?_p_([A-Za-z0-9_]+)")


def _item(node, key):
    """A member of a parse node, or None. CompValue.get would return the key."""
    return dict.get(node, key)


def _walk(node, visit, optional=False):
    if isinstance(node, CompValue):
        visit(node, optional)
        inside = optional or node.name == "OptionalGraphPattern"
        for value in dict.values(node):
            _walk(value, visit, inside)
    elif isinstance(node, (list, tuple, set, frozenset, ParseResults)):
        for value in node:
            _walk(value, visit, optional)
    else:
        visit(node, optional)


def _variables_in(node) -> list[str]:
    found = []

    def visit(item, _optional):
        if isinstance(item, Variable):
            found.append(str(item))

    _walk(node, visit)
    return found


class _Groups:
    """Which variables are tied together by a pattern, a BIND, a total or a FILTER."""

    def __init__(self):
        self.parent = {}

    def find(self, name):
        self.parent.setdefault(name, name)
        while self.parent[name] != name:
            name = self.parent[name]
        return name

    def tie(self, names):
        names = list(names)
        for name in names:
            self.parent[self.find(name)] = self.find(names[0])

    def parts(self) -> tuple:
        groups = {}
        for name in self.parent:
            groups.setdefault(self.find(name), set()).add(name)
        return tuple(sorted(tuple(sorted(group)) for group in groups.values()))


def _link_problems(triples: list) -> list[str]:
    """A link node is read together with its relation.

    The pattern of a link node names the relation and both ends, and the
    query also holds the relation itself between those two ends. Without it
    the link of another pair could be read.
    """
    out = []
    for link in sorted({s for s, p, o in triples if p == RDF.type and o == IFP.Link}, key=str):
        parts = {}
        for name in ("linkRelation", "linkFrom", "linkTo"):
            found = [o for s, p, o in triples if s == link and p == IFP[name]]
            if len(found) != 1:
                out.append(f"?{link}: a link node names ifp:{name} once")
            else:
                parts[name] = found[0]
        if len(parts) == 3 and (parts["linkFrom"], parts["linkRelation"], parts["linkTo"]) not in triples:
            out.append(f"?{link}: the query does not hold the relation itself between the two ends of the link")
    return out


class Query(NamedTuple):
    form: str  # SelectQuery, AskQuery, ...
    names: frozenset  # the kinds of parse nodes
    variables: frozenset  # every variable name
    required: frozenset  # variables seen outside every OPTIONAL
    selected: tuple  # the variables of the outer SELECT, in order; () for SELECT *
    addresses: frozenset  # every address written in the query
    path_mods: tuple  # the *, + and ? found on paths
    has_top_limit: bool
    variable_predicates: tuple
    parts: tuple  # groups of variables that no pattern ties together
    link_problems: tuple  # link nodes that are not read together with their relation
    triples: tuple  # every triple pattern, sub-queries included
    binds: tuple  # (variable, what it is bound to): BIND and (expression AS ?variable)
    counts: frozenset  # the variables that hold the result of a COUNT
    ordered: bool  # the outer query ends with an ORDER BY
    subqueries: int  # the number of sub-queries
    nested_subquery: bool  # a sub-query inside a sub-query
    outer_total: bool  # GROUP BY or an aggregate function outside every sub-query


def parse(text: str) -> tuple[Query | None, list[Finding]]:
    """Parse one query. Returns what was found in it, and why it is refused."""
    try:
        tree = parseQuery(text)
    except Exception as error:  # noqa: BLE001 - pyparsing raises its own classes
        try:
            parseUpdate(text)
        except Exception:  # noqa: BLE001
            first_line = str(error).strip().splitlines()[0] if str(error).strip() else type(error).__name__
            return None, [Finding("sparql_syntax", f"the query does not parse: {first_line}")]
        return None, [Finding("forbidden_sparql", "an update is not allowed, only SELECT or ASK")]

    prologue, query = tree[0], tree[1]
    prefixes = {}
    for declaration in prologue:
        if isinstance(declaration, CompValue) and declaration.name == "PrefixDecl":
            prefixes[_item(declaration, "prefix") or ""] = str(_item(declaration, "iri"))

    names, variables, required, addresses, mods, unknown_prefixes = set(), set(), set(), set(), [], set()

    def visit(node, _optional):
        if isinstance(node, CompValue):
            names.add(node.name)
            if node.name == "pname":
                prefix = _item(node, "prefix") or ""
                if prefix in prefixes:
                    addresses.add(URIRef(prefixes[prefix] + _item(node, "localname")))
                else:
                    unknown_prefixes.add(prefix)
            if node.name == "PathElt" and _item(node, "mod"):
                mods.append(str(_item(node, "mod")))
        elif isinstance(node, Variable):
            variables.add(str(node))
        elif isinstance(node, URIRef):
            addresses.add(node)

    def visit_pattern(node, optional):
        if isinstance(node, Variable) and not optional:
            required.add(str(node))

    _walk(query, visit)
    # A variable is surely bound when the pattern names it outside every OPTIONAL.
    _walk(_item(query, "where"), visit_pattern)

    findings = []
    for prefix in sorted(unknown_prefixes):
        findings.append(Finding("sparql_syntax", f"the prefix {prefix}: is not declared"))
    if "ifp" in prefixes and prefixes["ifp"] != str(IFP):
        findings.append(Finding("sparql_syntax", f"the prefix ifp: must stand for {IFP}"))

    selected = []
    for item in _item(query, "projection") or []:
        variable = _item(item, "var") or _item(item, "evar")
        if variable is not None:
            selected.append(str(variable))
        # (expression AS ?v) in the outer SELECT binds ?v when every variable
        # of the expression is bound; a COUNT or another aggregate always
        # gives a value.
        if _item(item, "evar") is not None:
            inside = {str(name) for name in _variables_in(_item(item, "expr"))}
            kinds = set()
            _walk(_item(item, "expr"), lambda node, _optional: kinds.add(node.name) if isinstance(node, CompValue) else None)
            if inside <= required or any(kind.startswith("Aggregate_") for kind in kinds):
                required.add(str(_item(item, "evar")))

    # Sub-queries, and totals outside them.
    depths = []
    outer_total = [_item(query, "groupby") is not None]

    def visit_depth(node, depth):
        if isinstance(node, CompValue):
            if node.name == "SubSelect":
                depth += 1
                depths.append(depth)
            elif depth == 0 and node.name.startswith("Aggregate_"):
                outer_total[0] = True
            for value in dict.values(node):
                visit_depth(value, depth)
        elif isinstance(node, (list, tuple, set, frozenset, ParseResults)):
            for value in node:
                visit_depth(value, depth)

    visit_depth(query, 0)

    variable_predicates = []
    groups = _Groups()
    triples = []
    binds = []
    counts = set()
    if not unknown_prefixes:
        try:
            algebra = translateQuery(parseQuery(text)).algebra
        except Exception as error:  # noqa: BLE001
            findings.append(Finding("sparql_syntax", f"the query cannot be read: {error}"))
        else:

            def visit_algebra(node, _optional):
                if not isinstance(node, CompValue):
                    return
                if node.name == "BGP":
                    for triple in _item(node, "triples") or []:
                        if isinstance(triple[1], Variable):
                            variable_predicates.append(str(triple[1]))
                        groups.tie(_variables_in(triple))
                        triples.append(tuple(triple))
                elif node.name == "Extend":
                    binds.append((str(_item(node, "var")), _item(node, "expr")))
                    if _variables_in(_item(node, "expr")):  # a BIND of a fixed value ties nothing
                        groups.tie(_variables_in([_item(node, "var"), _item(node, "expr")]))
                elif node.name.startswith("Aggregate_"):
                    if node.name == "Aggregate_Count":
                        counts.add(str(_item(node, "res")))
                    groups.tie(_variables_in([_item(node, "vars"), _item(node, "res")]))
                elif node.name == "Filter":
                    groups.tie(_variables_in(_item(node, "expr")))

            _walk(algebra, visit_algebra)

    return (
        Query(
            form=query.name,
            names=frozenset(names),
            variables=frozenset(variables),
            required=frozenset(required),
            selected=tuple(selected),
            addresses=frozenset(addresses),
            path_mods=tuple(mods),
            has_top_limit=_item(query, "limitoffset") is not None,
            variable_predicates=tuple(variable_predicates),
            parts=groups.parts(),
            link_problems=tuple(_link_problems(triples)),
            triples=tuple(triples),
            binds=tuple(binds),
            counts=frozenset(counts),
            ordered=_item(query, "orderby") is not None,
            subqueries=len(depths),
            nested_subquery=any(depth > 1 for depth in depths),
            outer_total=outer_total[0],
        ),
        findings,
    )


def check_query_form(query: Query) -> list[Finding]:
    """The rules for the .rq file (section 4.4) and the rules of this checker."""
    out = []
    if query.form not in ("SelectQuery", "AskQuery"):
        out.append(Finding("forbidden_sparql", f"{query.form}: only SELECT or ASK is allowed"))
    if "ServiceGraphPattern" in query.names:
        out.append(Finding("forbidden_sparql", "SERVICE is not allowed"))
    for mod in query.path_mods:
        out.append(Finding("forbidden_sparql", f"a path of unknown length ({mod}) is not allowed"))
    if "PathNegatedPropertySet" in query.names:
        out.append(Finding("term_outside_contract", "a negated path (!) reaches terms outside the contract"))
    for name in query.variable_predicates:
        out.append(Finding("term_outside_contract", f"?{name} stands where a relation or property must be named"))
    if "DatasetClause" in query.names or "GraphGraphPattern" in query.names:
        out.append(Finding("forbidden_sparql", "FROM and GRAPH are not allowed: a build is one graph"))
    if query.has_top_limit:
        out.append(Finding("forbidden_sparql", "LIMIT and OFFSET are not written by the team: the compiler sets LIMIT"))
    if query.form == "SelectQuery" and not query.selected:
        out.append(Finding("forbidden_sparql", "SELECT * is not allowed: name the variables"))
    if query.form == "SelectQuery" and not query.ordered:
        out.append(
            Finding("forbidden_sparql", "a SELECT template ends with an ORDER BY, so that a cut at the limit is the same every time")
        )
    if query.subqueries > 1 or query.nested_subquery:
        out.append(Finding("forbidden_sparql", "at most one sub-query, not nested"))
    if len(query.parts) > 1:
        shown = "; ".join(", ".join(f"?{name}" for name in part if not name.startswith("__")) for part in query.parts)
        out.append(Finding("cross_product", f"the query has parts that share no variable: {shown}"))
    for problem in query.link_problems:
        out.append(Finding("link_untied", problem))
    for name in sorted(query.variables):
        if name.startswith("_") and not name.startswith("_p_"):
            out.append(Finding("reserved_variable", f"?{name}: names that start with _ belong to the compiler"))
    return out


def typed_classes(query: Query, spec: dict | None) -> dict[str, set]:
    """Variable -> the classes the query gives it: "?x a <class>", or an entity parameter."""
    out: dict[str, set] = {}
    for subject, predicate, value in query.triples:
        if predicate == RDF.type and isinstance(subject, Variable) and isinstance(value, URIRef):
            out.setdefault(str(subject), set()).add(value)
    for parameter in (spec or {}).get("parameters", []):
        if parameter["type"] == "entity" and term(parameter.get("class", "")):
            out.setdefault(f"_p_{parameter['name']}", set()).add(term(parameter["class"]))
    return out


def check_property_reads(query: Query, spec: dict | None, contract_document: dict) -> list[Finding]:
    """terms.properties, read class by class (section 4.2).

    A read "?x ifp:<property> ?v" is admitted when ?x is typed in the query
    and the contract has the property for that class. A subject without a
    type is covered by check_query_terms: one class of the contract has it.
    """
    out = []
    has = contract_properties(contract_document)
    types = typed_classes(query, spec)
    seen = set()
    for subject, predicate, _ in query.triples:
        if not isinstance(subject, Variable) or predicate not in value_properties():
            continue
        found = types.get(str(subject), set()) - {IFP.Link}
        if not found or (str(subject), predicate) in seen:
            continue
        seen.add((str(subject), predicate))
        if not any(predicate in has.get(cls, ()) for cls in found):
            shown = " or ".join(sorted(semlib.curie(cls) for cls in found))
            out.append(
                Finding(
                    "term_outside_contract",
                    f"?{subject} is a {shown}; the contract has no {semlib.curie(predicate)} for that class",
                )
            )
    return out


def check_query_terms(query: Query, words: Vocabulary) -> list[Finding]:
    out = []
    for address in sorted(query.addresses):
        if address == RDF.type or str(address).startswith(str(XSD)):
            continue
        if address in COMPILER_TERMS:
            out.append(
                Finding("compiler_term", f"{semlib.curie(address)} belongs to the compiler (identity check, provenance)")
            )
        elif address in LINK_TERMS or words.holds(address):
            continue
        elif str(address).startswith(str(IFP)) and not known_term(address):
            out.append(Finding("unknown_term", f"{semlib.curie(address)} is not in the ontology"))
        else:
            out.append(Finding("term_outside_contract", f"{semlib.curie(address)} is not a term of the contract"))
    return out


def variable_types(query: Query, spec: dict) -> dict[str, set]:
    """For each variable: the column types its place in the query gives it.

    "entity" for the subject of a pattern and for the end of a relation or of
    a link node; the type of the ontology for the value of a property or of a
    relation attribute; the type of the parameter for a blank ("enum" for
    an enum parameter); "integer" for a COUNT. A BIND of one variable passes
    its types on. A variable that only an expression fills is left out: its
    type cannot be read off the query.
    """
    out: dict[str, set] = {}

    def add(name, kinds):
        before = len(out.setdefault(name, set()))
        out[name] |= set(kinds)
        return len(out[name]) != before

    for parameter in spec["parameters"]:
        add(f"_p_{parameter['name']}", {parameter["type"]})
    for subject, predicate, value in query.triples:
        if isinstance(subject, Variable):
            add(str(subject), {"entity"})
        if not isinstance(value, Variable):
            continue
        if predicate in relations() or predicate in (IFP.linkFrom, IFP.linkTo):
            add(str(value), {"entity"})
        elif predicate in value_types():
            add(str(value), value_types()[predicate])
    for name in query.counts:
        add(name, {"integer"})
    changed = True
    while changed:
        changed = False
        for name, source in query.binds:
            if isinstance(source, Variable) and str(source) in out:
                changed = add(name, out[str(source)]) or changed
            elif isinstance(source, Literal) and source.datatype in COLUMN_TYPE:
                changed = add(name, {COLUMN_TYPE[source.datatype]}) or changed
            elif isinstance(source, Literal) and source.datatype is None and source.language is None:
                # A fixed text can be the one text of an enum column.
                changed = add(name, {"string", "enum"}) or changed
    return out


def variable_scales(query: Query) -> dict[str, set]:
    """For each variable: the scales of the decimal properties and attributes it is bound to."""
    out: dict[str, set] = {}
    for _, predicate, value in query.triples:
        if isinstance(value, Variable) and predicate in scales():
            out.setdefault(str(value), set()).add(scales()[predicate])
    changed = True
    while changed:
        changed = False
        for name, source in query.binds:
            if isinstance(source, Variable) and str(source) in out:
                before = len(out.setdefault(name, set()))
                out[name] |= out[str(source)]
                changed = changed or len(out[name]) != before
    return out


def column_scale(query: Query, column: dict) -> int | None:
    """The scale of a decimal column: stated, or that of the one property it is bound to."""
    if "scale" in column:
        return column["scale"]
    found = variable_scales(query).get(column["var"], set())
    return next(iter(found)) if len(found) == 1 else None


def bound_from(query: Query, blank: str) -> set[str]:
    """The variables that a BIND fills from one typed blank, the blank itself included."""
    out = {blank}
    changed = True
    while changed:
        changed = False
        for name, source in query.binds:
            if isinstance(source, Variable) and str(source) in out and name not in out:
                out.add(name)
                changed = True
    return out


def subject_classes(query: Query, spec: dict, name: str) -> set:
    """The classes the query gives a variable: "?x a <class>", or the BIND of an entity blank."""
    found = {value for subject, predicate, value in query.triples if predicate == RDF.type and subject == Variable(name)}
    blanks = {f"_p_{p['name']}": term(p["class"]) for p in spec["parameters"] if p["type"] == "entity"}
    for variable, source in query.binds:
        if variable == name and isinstance(source, Variable) and str(source) in blanks:
            found.add(blanks[str(source)])
    return found


# --- Filling the blanks ----------------------------------------------------------------

SAMPLE_VALUES = {
    "entity": "SAMPLE-0001",
    "string": "sample text",
    "integer": 1,
    "decimal": "1.5",
    "date": "2026-01-31",
    "dateTime": "2026-01-31T00:00:00Z",
    "boolean": True,
}
DECIMAL_RE = re.compile(r"^-?\d{1,18}(\.\d{1,8})?$")


def encode(parameter: dict, value) -> str:
    """One value as it is written into the SPARQL (the table of section 4.4)."""
    kind = parameter["type"]
    if kind == "entity":
        if not isinstance(value, str) or not semlib.ENTITY_ID_RE.match(value):
            raise ValueError(f"{value!r} is not an entity id")
        return f"<{ID}{semlib.snake(semlib.local(term(parameter['class'])))}/{value}>"
    if kind in ("string", "enum"):
        if not isinstance(value, str) or any(ord(c) < 0x20 and c != "\t" for c in value):
            raise ValueError(f"{value!r} is not a text")
        if kind == "enum" and value not in parameter["values"]:
            raise ValueError(f"{value!r} is not one of {parameter['values']}")
        if kind == "string" and len(value) > parameter.get("max_length", 200):
            raise ValueError("the text is too long")
        escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\t", "\\t")
        return f'"{escaped}"'
    if kind == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{value!r} is not a whole number")
        return f'"{value}"^^<{XSD.integer}>'
    if kind == "decimal":
        if not isinstance(value, str) or not DECIMAL_RE.match(value):
            raise ValueError(f"{value!r} is not a decimal number written as text")
        return f'"{value}"^^<{XSD.decimal}>'
    if kind == "date":
        if not isinstance(value, str) or not re.match(r"^\d{4}-\d{2}-\d{2}$", value):
            raise ValueError(f"{value!r} is not a date")
        return f'"{value}"^^<{XSD.date}>'
    if kind == "dateTime":
        if not isinstance(value, str) or not re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$", value):
            raise ValueError(f"{value!r} is not a UTC time")
        return f'"{value}"^^<{XSD.dateTime}>'
    if kind == "boolean":
        if not isinstance(value, bool):
            raise ValueError(f"{value!r} is not true or false")
        return "true" if value else "false"
    raise ValueError(f"unknown parameter type {kind!r}")


def sample_values(spec: dict) -> dict:
    return {
        p["name"]: (p["values"][0] if p["type"] == "enum" else SAMPLE_VALUES[p["type"]])
        for p in spec["parameters"]
    }


def fill(text: str, spec: dict, values: dict) -> str:
    """The query with every blank replaced by its encoded value."""
    by_name = {p["name"]: p for p in spec["parameters"]}

    def replace(match):
        name = match.group(1)
        if name not in by_name or name not in values:
            return match.group(0)
        return encode(by_name[name], values[name])

    return BLANK_RE.sub(replace, text)


# --- Templates ------------------------------------------------------------------------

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


def code_findings(document) -> list[Finding]:
    """SQL or program code in the text values of a specification (section 1)."""
    out = []
    for path, value in walk_values(document):
        if not isinstance(value, str):
            continue
        if SQL_RE.search(value):
            out.append(Finding("sql_in_spec", f"{path}: looks like SQL: {SQL_RE.search(value).group(0)!r}"))
        if CODE_RE.search(value):
            out.append(Finding("code_in_spec", f"{path}: looks like program code: {CODE_RE.search(value).group(0)!r}"))
    return out


TOTAL_COLUMN_TYPES = ("integer", "decimal", "boolean", "enum")


def check_template(operation: str, text: str, spec: dict, contract_document: dict) -> list[Finding]:
    """Every rule for one template: the .rq file, the .yaml file and how they fit."""
    out = []
    if spec["operation"] != operation:
        out.append(Finding("wrong_name", f"operation is {spec['operation']!r}, the file is {operation}.yaml"))
    if spec["operation"].endswith("__other_region"):
        out.append(Finding("aggregate_rule", "an operation name must not end in __other_region"))

    words = vocabulary(contract_document)
    query, findings = parse(text)
    out += findings
    if query is None:
        return out
    out += check_query_form(query)
    out += check_query_terms(query, words)
    out += check_property_reads(query, spec, contract_document)
    total = spec["aggregate"]
    if not total and query.outer_total:
        out.append(
            Finding(
                "forbidden_sparql",
                "a template with aggregate: false has no GROUP BY and no aggregate function outside the sub-query",
            )
        )

    # Blanks and parameters are the same set (parameter_mismatch).
    declared = [p["name"] for p in spec["parameters"]]
    blanks = {name[3:] for name in query.variables if name.startswith("_p_")}
    if len(set(declared)) != len(declared):
        out.append(Finding("parameter_mismatch", "a parameter is declared twice"))
    for name in sorted(blanks - set(declared)):
        out.append(Finding("parameter_mismatch", f"?_p_{name} is not a declared parameter"))
    for name in sorted(set(declared) - blanks):
        out.append(Finding("parameter_mismatch", f"the parameter {name} is not used in the query"))
    for parameter in spec["parameters"]:
        if parameter["type"] == "entity" and term(parameter["class"]) not in words.classes:
            out.append(
                Finding("term_outside_contract", f"parameter {parameter['name']}: {parameter['class']} is not a class of the contract")
            )

    # The result names variables the query selects. A total has a subject
    # with a label only and no provenance_of; every other template has both.
    result = spec["result"]
    subject = result["subject"]
    subject_var = subject.get("var")
    provenance_var = result.get("provenance_of")
    if total:
        if "var" in subject or "class" in subject:
            out.append(Finding("aggregate_rule", "a total names no entity: result.subject has a label only"))
        if provenance_var is not None:
            out.append(Finding("aggregate_rule", "a total has no provenance_of: it is not the fact of one record"))
    else:
        if "var" not in subject or "class" not in subject:
            out.append(Finding("result_mismatch", "result.subject needs var and class"))
        if provenance_var is None:
            out.append(Finding("result_mismatch", "result.provenance_of is missing"))
    if "class" in subject and term(subject["class"]) not in words.classes:
        out.append(Finding("term_outside_contract", f"result.subject: {subject['class']} is not a class of the contract"))
    if query.form == "SelectQuery" and query.selected:
        selected = set(query.selected)
        if len(selected) != len(query.selected):
            out.append(Finding("result_mismatch", "a variable is selected twice"))
        wanted = []
        if subject_var is not None:
            wanted.append(("result.subject.var", subject_var))
        if provenance_var is not None:
            wanted.append(("result.provenance_of", provenance_var))
        anchors = len(wanted)
        wanted += [(f"column {column['name']}", column["var"]) for column in result["columns"]]
        for where, name in wanted:
            if name not in selected:
                out.append(Finding("result_mismatch", f"{where}: ?{name} is not selected by the query"))
        for where, name in wanted[:anchors]:
            if name in selected and name not in query.required:
                out.append(Finding("result_mismatch", f"{where}: ?{name} is bound only inside OPTIONAL"))
        for where, sentence in (("result.statement", result["statement"]), ("result.subject.label", subject["label"])):
            for name in PLACEHOLDER_RE.findall(sentence):
                if name not in selected:
                    out.append(Finding("result_mismatch", f"{where}: {{{name}}} is not selected by the query"))
                elif name not in query.required:
                    out.append(Finding("result_mismatch", f"{where}: {{{name}}} may be empty: it is bound only inside OPTIONAL"))
            rest = PLACEHOLDER_RE.sub("", sentence)
            if "{" in rest or "}" in rest:
                out.append(Finding("result_mismatch", f"{where}: a brace is not closed"))
        columns_used = {column["var"] for column in result["columns"]} | {name for _, name in wanted[:anchors]}
        columns_used |= set(PLACEHOLDER_RE.findall(result["statement"])) | set(PLACEHOLDER_RE.findall(subject["label"]))
        for name in sorted(selected - columns_used):
            out.append(Finding("result_mismatch", f"?{name} is selected, but no column, label or statement uses it"))

        # The next rules read the patterns of the query. A query that could
        # not be read (reported above) has none.
        if not findings:
            # A column has the type of the property, attribute, entity or blank its variable holds.
            types = variable_types(query, spec)
            for column in result["columns"]:
                found = types.get(column["var"])
                if found and column["type"] not in found:
                    out.append(
                        Finding(
                            "column_type",
                            f"column {column['name']}: declared {column['type']}, but ?{column['var']} holds {' or '.join(sorted(found))}",
                        )
                    )
                # A decimal column has a scale: that of the one property or
                # attribute it is bound to, or the one it states. A variable
                # of another type, or one the query does not bind, is
                # reported above; it gets no second finding here.
                computed = not found and column["var"] in selected and column["var"] in {name for name, _ in query.binds}
                if column["type"] == "decimal" and column_scale(query, column) is None and ("decimal" in (found or ()) or computed):
                    out.append(
                        Finding(
                            "missing_scale",
                            f"column {column['name']}: ?{column['var']} is computed or bound to more than one property; state its scale",
                        )
                    )

            # The query itself says that the subject is of the declared class. The
            # restriction rule and the per-person keys take the class from the fact.
            if (
                subject_var in selected
                and "class" in subject
                and term(subject["class"]) not in subject_classes(query, spec, subject_var)
            ):
                out.append(
                    Finding(
                        "subject_class",
                        f"result.subject: the query does not say that ?{subject_var} is a {subject['class']} "
                        f"(write ?{subject_var} a {subject['class']}, or bind an entity parameter of that class)",
                    )
                )

            # Every entity parameter comes back in every row, as an entity
            # column or as the subject, so that the restriction rule sees it.
            entity_columns = {column["var"] for column in result["columns"] if column["type"] == "entity"}
            for parameter in spec["parameters"]:
                if parameter["type"] != "entity" or parameter["name"] not in blanks:
                    continue
                shown = bound_from(query, f"_p_{parameter['name']}") & selected
                if not shown & (entity_columns | {subject_var}):
                    out.append(
                        Finding(
                            "parameter_mismatch",
                            f"the entity parameter {parameter['name']} is not returned as an entity column or as the subject",
                        )
                    )
    names = [column["name"] for column in result["columns"]]
    if len(set(names)) != len(names):
        out.append(Finding("result_mismatch", "two columns have the same name"))
    for column in result["columns"]:
        if "values" in column and column["type"] != "enum":
            out.append(Finding("result_mismatch", f"column {column['name']}: only an enum column states values"))
        if "scale" in column and column["type"] != "decimal":
            out.append(Finding("result_mismatch", f"column {column['name']}: only a decimal column states a scale"))

    # Totals over groups (aggregate_rule).
    if total:
        group_size = [c for c in result["columns"] if c["name"] == "group_size"]
        if not group_size or group_size[0]["type"] != "integer":
            out.append(Finding("aggregate_rule", "an aggregate needs a column group_size of type integer"))
        for parameter in spec["parameters"]:
            if parameter["type"] not in ("enum", "boolean"):
                out.append(
                    Finding("aggregate_rule", f"an aggregate takes only enum or boolean parameters; {parameter['name']} is {parameter['type']}")
                )
        if "GroupClause" not in query.names:
            out.append(Finding("aggregate_rule", "an aggregate must group its rows (GROUP BY)"))
        for column in result["columns"]:
            if column["type"] not in TOTAL_COLUMN_TYPES:
                out.append(
                    Finding(
                        "aggregate_rule",
                        f"a total carries no record and no free text: column {column['name']} is {column['type']}, "
                        f"not one of {', '.join(TOTAL_COLUMN_TYPES)}",
                    )
                )
            elif column["type"] == "enum" and not column.get("values"):
                out.append(Finding("aggregate_rule", f"a total states the values of an enum column: {column['name']} has none"))
        column_vars = {column["var"] for column in result["columns"]}
        if query.form == "SelectQuery" and query.selected and set(query.selected) != column_vars:
            extra = sorted(set(query.selected) - column_vars)
            if extra:
                out.append(Finding("aggregate_rule", f"a total returns exactly the variables of its columns; also selected: {extra}"))
        enum_vars = {column["var"] for column in result["columns"] if column["type"] == "enum"}
        for name in PLACEHOLDER_RE.findall(subject["label"]):
            if name not in enum_vars:
                out.append(Finding("aggregate_rule", f"the label of a total names enum columns only; {{{name}}} is not one"))
        for name in PLACEHOLDER_RE.findall(result["statement"]):
            if name not in column_vars:
                out.append(Finding("aggregate_rule", f"the statement of a total names columns only; {{{name}}} is not one"))
    elif any(column["name"] == "group_size" for column in result["columns"]):
        out.append(Finding("aggregate_rule", "a column group_size belongs to an aggregate only"))

    # The query still parses when every blank holds a value.
    filled = fill(text, spec, sample_values(spec))
    if BLANK_RE.search(re.sub(r"#[^\n]*", "", filled)):
        pass  # reported above as parameter_mismatch
    else:
        _, problems = parse(filled)
        if problems and not findings:
            out.append(Finding("blank_misplaced", f"with values in the blanks the query no longer parses: {problems[0].message}"))
    return out


# --- Test questions -----------------------------------------------------------------------

CELL_PLACEHOLDER_RE = re.compile(r"\{(?!cell\}|CELL\})")


def for_cell(value, cell: str):
    """A value of questions.yaml with {cell} and {CELL} replaced."""
    if isinstance(value, str):
        return value.replace("{cell}", cell).replace("{CELL}", cell.upper())
    if isinstance(value, dict):
        return {key: for_cell(item, cell) for key, item in value.items()}
    if isinstance(value, list):
        return [for_cell(item, cell) for item in value]
    return value


def question_cells(question: dict) -> list[str]:
    return list(question.get("cells") or CELLS)


PROVENANCE_KEYS = ("data_product", "valid_from", "valid_to", "known_at")


def check_question_ids(document: dict) -> list[Finding]:
    """An id is unique among the entries that hold in one cell (section 4.5).

    Two entries may share an id only if their cells do not overlap. No id
    carries a cell suffix: the ids of the demo world are used in both cells.
    """
    out = []
    seen: dict[tuple, int] = {}
    for question in document["questions"]:
        for cell in question_cells(question):
            if cell not in CELLS:
                continue  # reported by check_question
            seen[(question["id"], cell)] = seen.get((question["id"], cell), 0) + 1
        if any(question["id"].endswith(f"-{cell}") for cell in CELLS):
            out.append(Finding("question_rule", f"{question['id']}: an id has no cell suffix; write cells: [...] instead"))
    for (name, cell), count in sorted(seen.items()):
        if count > 1:
            out.append(Finding("question_rule", f"{name}: the id is used {count} times in the cell {cell}"))
    return out


def check_question(agent: str, question: dict, contract_document: dict, specs: dict[str, dict], queries: dict | None = None) -> list[Finding]:
    """One entry of questions.yaml against the contract and the templates.

    specs: operation -> the .yaml file of its template.
    queries: operation -> the text of its .rq file; with it the written form
    of an expected decimal is checked against the scale of its column.
    """
    out = []
    name = question["id"]
    facts = demo_world()["per_agent"][agent]
    if not name.startswith(f"{agent}-"):
        out.append(Finding("wrong_name", f"{name}: an id starts with the agent name and a dash"))
    for scope in question["scopes"]:
        if scope not in facts["scopes"]:
            out.append(Finding("unknown_scope", f"{name}: the agent {agent} has no standing build in scope {scope}"))
    for cell in question_cells(question):
        if cell not in CELLS:
            out.append(Finding("question_rule", f"{name}: there is no cell {cell}"))
    cells = [cell for cell in question_cells(question) if cell in CELLS]
    for path, value in walk_values(question):
        if isinstance(value, str) and CELL_PLACEHOLDER_RE.search(value):
            out.append(Finding("placeholder", f"{name}{path}: only {{cell}} and {{CELL}} may stand in braces"))
    if question.get("time") == "fixed" and list(question.get("use") or []) != ["routing"]:
        # generated-layout.md 4.5 (branch 39): an entry for an earlier date is a routing example only.
        out.append(Finding("question_rule", f"{name}: an entry with time fixed has use [routing] only"))

    expect = question["expect"]
    operation = expect["operation"]
    count = expect.get("fact_count")
    if count is not None and count < len(expect["facts"]):
        out.append(Finding("fact_count", f"{name}: fact_count {count} is below the {len(expect['facts'])} facts listed"))
    for cell in cells:
        for fact in for_cell(expect["facts"], cell):
            for forbidden in for_cell(expect.get("must_not_contain", []), cell):
                texts = [*fact.get("values", {}).values(), *fact.get("contains", {}).values()]
                if any(forbidden in str(value) for value in texts):
                    out.append(Finding("fact_count", f"{name}: an expected value holds the forbidden text {forbidden!r}"))

    if operation in contract_document["platform_operations"]:
        if "publish_test" in question["use"]:
            out.append(Finding("question_rule", f"{name}: a publish test runs a template; {operation} is a platform operation"))
        return out
    if operation not in contract_document["operations"] or operation not in specs:
        out.append(Finding("unknown_operation", f"{name}: {operation} is not an operation of the contract {agent}"))
        return out

    spec = specs[operation]
    declared = {p["name"]: p for p in spec["parameters"]}
    given = expect["parameters"]
    for parameter in sorted(set(given) - set(declared)):
        out.append(Finding("parameter_mismatch", f"{name}: {operation} has no parameter {parameter}"))
    for parameter in sorted(p for p in declared if declared[p]["required"] and p not in given):
        out.append(Finding("parameter_mismatch", f"{name}: the parameter {parameter} of {operation} is missing"))
    for cell in cells:
        for parameter, value in for_cell(given, cell).items():
            if parameter in declared:
                try:
                    encode(declared[parameter], value)
                except ValueError as error:
                    out.append(Finding("parameter_mismatch", f"{name}: parameter {parameter}: {error}"))
    columns = {column["name"]: column for column in spec["result"]["columns"]}
    query = parse(queries[operation])[0] if queries and operation in queries else None
    for fact in expect["facts"]:
        for column, value in fact.get("values", {}).items():
            if column not in columns:
                out.append(Finding("question_rule", f"{name}: {operation} has no column {column}"))
                continue
            problem = written_form_problem(columns[column], value, query)
            if problem:
                out.append(Finding("value_form", f"{name}: column {column}: {problem}"))
        for column in fact.get("contains", {}):
            if column not in columns:
                out.append(Finding("question_rule", f"{name}: {operation} has no column {column}"))
            elif columns[column]["type"] != "string":
                out.append(
                    Finding("question_rule", f"{name}: contains is for a string column; {column} is {columns[column]['type']}")
                )
        if "provenance" in fact and spec["aggregate"]:
            out.append(Finding("question_rule", f"{name}: {operation} is a total; a total has no provenance"))
    # A traversal has no limit: its node cap bounds it (layout 4.4, "Traversal templates").
    most = spec["result"].get("limit", spec.get("node_cap"))
    if count is not None and most is not None and count > most:
        out.append(Finding("fact_count", f"{name}: fact_count {count} is above the limit {most} of {operation}"))
    if "publish_test" in question["use"] and not expect["facts"] and count is None:
        out.append(
            Finding("question_rule", f"{name}: a publish test states facts or a fact_count; this one passes whatever the build holds")
        )
    return out


# --- How expected values are written and compared (section 4.5) ------------------------------------

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MOMENT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def written_form_problem(column: dict, value, query: Query | None = None) -> str | None:
    """Why an expected value is not written the way its column type asks, or None."""
    kind = column["type"]
    if kind == "integer":
        return None if isinstance(value, int) and not isinstance(value, bool) else "a whole number is written as a number"
    if kind == "boolean":
        return None if isinstance(value, bool) else "true or false is written as a boolean"
    if not isinstance(value, str):
        return f"a value of type {kind} is written as text"
    if kind == "decimal":
        if not DECIMAL_RE.match(value):
            return f"{value!r} is not a decimal number"
        scale = column_scale(query, column) if query is not None else column.get("scale")
        if scale is not None and value != fixed(value, scale):
            return f"{value!r} is not written with the {scale} decimals of the column: {fixed(value, scale)!r}"
    if kind == "entity" and not semlib.ENTITY_ID_RE.match(for_cell(value, CELLS[0])):
        return f"{value!r} is not an entity id"
    if kind == "enum" and "values" in column and value not in column["values"]:
        return f"{value!r} is not one of {column['values']}"
    if kind == "date" and not DATE_RE.match(value):
        return f"{value!r} is not a date"
    if kind == "dateTime" and not MOMENT_RE.match(value):
        return f"{value!r} is not a UTC time with Z"
    return None


def moment(text) -> datetime.datetime:
    """A timestamp as a moment: "...Z" and "...+00:00" are the same one."""
    found = datetime.datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    return found if found.tzinfo else found.replace(tzinfo=datetime.timezone.utc)


def entity_id(value) -> str:
    """The id at the end of a returned address; an id stays as it is."""
    text = str(value)
    return text.rsplit("/", 1)[1] if text.startswith(str(ID)) else text


def value_equal(kind: str, expected, actual) -> bool:
    """One expected value against one returned value, by the type of the column."""
    if actual is None:
        return False
    try:
        if kind == "entity":
            return entity_id(actual) == str(expected)
        if kind == "decimal":
            return decimal.Decimal(str(actual)) == decimal.Decimal(str(expected))
        if kind == "integer":
            return not isinstance(expected, bool) and int(str(actual)) == int(str(expected))
        if kind == "boolean":
            return isinstance(expected, bool) and str(actual).lower() == ("true" if expected else "false")
        if kind == "dateTime":
            return moment(actual) == moment(expected)
    except (ArithmeticError, ValueError):
        return False
    return str(actual) == str(expected)


def provenance_equal(key: str, expected, actual) -> bool:
    if actual is None:
        return False
    if key == "known_at":
        try:
            return moment(actual) == moment(expected)
        except ValueError:
            return False
    return str(actual) == str(expected)


def fact_matches(fact: dict, row: dict, spec: dict) -> bool:
    """One entry of expect.facts against one result row.

    row: {"values": column name -> returned value, "provenance": key -> value}.
    The row holds all the values, contains every text of "contains" in the
    named column, and has every value of "provenance".
    """
    kinds = {column["name"]: column["type"] for column in spec["result"]["columns"]}
    values = row["values"]
    for name, expected in fact.get("values", {}).items():
        if not value_equal(kinds.get(name, "string"), expected, values.get(name)):
            return False
    for name, text in fact.get("contains", {}).items():
        if values.get(name) is None or str(text) not in str(values[name]):
            return False
    for key, expected in fact.get("provenance", {}).items():
        if not provenance_equal(key, expected, (row.get("provenance") or {}).get(key)):
            return False
    return True


def publish_test_failures(expect: dict, rows: list[dict], spec: dict, raw_texts=()) -> list[str]:
    """A publish test the way the builder judges it (api/projection-builder.md, 7).

    Every expected fact is met by some row; the number of rows equals
    fact_count when given; no text of must_not_contain is anywhere in the
    result. Returns what fails, as plain sentences without a returned value.
    """
    out = []
    for number, fact in enumerate(expect["facts"], 1):
        if not any(fact_matches(fact, row, spec) for row in rows):
            out.append(f"no row holds the expected fact {number}: {fact}")
    if expect.get("fact_count") is not None and len(rows) != expect["fact_count"]:
        out.append(f"{len(rows)} rows, fact_count is {expect['fact_count']}")
    for forbidden in expect.get("must_not_contain", []):
        if any(forbidden in str(text) for text in raw_texts):
            out.append(f"the forbidden text {forbidden!r} is in the result")
    return out


def check_binding(name: str, binding: dict, question: dict, contract_document: dict) -> list[Finding]:
    """One question of demo-world.md, section 8, against the entry of questions.yaml.

    binding: the entry of fixtures/agents/demo_world.yaml: operation,
    parameters, wall scopes, cells, the facts every answer must contain and,
    where the contract fixes it, their number. The entry may say more (more
    columns, more scopes); it must not say less.
    """
    out = []
    expect = question["expect"]

    def wrong(message):
        out.append(Finding("demo_world", f"{name}: {message}"))

    if expect["operation"] != binding["operation"]:
        wrong(f"the operation is {expect['operation']}, the demo world says {binding['operation']}")
    for scope in binding["scopes"]:
        if scope not in question["scopes"]:
            wrong(f"the demo world asks it in scope {scope}")
    cells = list(binding.get("cells") or CELLS)
    if question_cells(question) != cells:
        wrong(f"it holds for the cells {question_cells(question)}, the demo world says {cells}")
    if binding["operation"] in contract_document["operations"] and "publish_test" not in question["use"]:
        wrong("a question of the demo world on a template is a publish test")
    if "fact_count" in binding and expect.get("fact_count") != binding["fact_count"]:
        wrong(f"fact_count is {expect.get('fact_count')}, the demo world says {binding['fact_count']}")
    for cell in cells:
        if for_cell(expect["parameters"], cell) != for_cell(binding["parameters"], cell):
            wrong(f"the parameters are {expect['parameters']}, the demo world says {binding['parameters']}")
            break
        listed = [fact.get("values", {}) for fact in for_cell(expect["facts"], cell)]
        missing = [
            wanted
            for wanted in for_cell(binding["facts"], cell)
            if not any(all(str(values.get(key)) == str(value) for key, value in wanted.items()) for values in listed)
        ]
        if missing:
            wrong(f"no expected fact holds {missing[0]} (cell {cell})")
            break
    if "provenance" in binding and not any(
        all(fact.get("provenance", {}).get(key) == value for key, value in binding["provenance"].items())
        for fact in expect["facts"]
    ):
        wrong(f"no expected fact states the provenance {binding['provenance']}")
    return out


# --- Instructions ---------------------------------------------------------------------------------

MAX_INSTRUCTION_CHARACTERS = 2500


def check_instructions(text: str) -> list[Finding]:
    """instructions.md is not empty and at most 2,500 characters (section 4.6)."""
    if not text.strip():
        return [Finding("instructions_rule", "instructions.md is empty")]
    if len(text) > MAX_INSTRUCTION_CHARACTERS:
        return [
            Finding("instructions_rule", f"instructions.md has {len(text)} characters, at most {MAX_INSTRUCTION_CHARACTERS}")
        ]
    return []


# --- Planted values ---------------------------------------------------------------------------------


def _number_re(number: str) -> re.Pattern:
    """The number as a whole: not as a part of a longer one."""
    return re.compile(r"(?<![0-9.])" + re.escape(number) + r"(?!\.?[0-9])")


def planted_findings(text: str, whole_markers_only: bool = False, numbers: bool = True) -> list[Finding]:
    """Values planted behind a wall or in one cell (demo-world.md, 7.3 and 7.4).

    whole_markers_only: a page may name the form of a text marker
    ("WALLMARK-<wall>-<4 characters>"), never a whole one.
    numbers: also look for the walled numbers. Switched off where numbers
    of the file's own would be taken for them.
    """
    out = []
    planted = demo_world()["planted"]
    for marker in planted["markers"]:
        pattern = re.escape(marker) + (r"[A-Z0-9]+-[A-Z0-9]{4}" if whole_markers_only else "")
        if re.search(pattern, text):
            out.append(Finding("planted_value", f"the planted text {marker}..."))
    for name in planted["names"]:
        if name in text:
            out.append(Finding("planted_value", f"the planted name {name}"))
    if numbers:
        for number in planted["numbers"]:
            if _number_re(number).search(text):
                out.append(Finding("planted_value", f"the planted number {number}"))
    return out


# The keys of an entry that the routing form keeps (generated-layout.md, 4.5).
ROUTING_KEYS = ("id", "question", "scopes", "cells", "time", "use")
ROUTING_EXPECT_KEYS = ("operation", "parameters")


def routing_form(question: dict) -> dict:
    """What the compiler writes of an entry into generated/questions/<agent>.json.

    That file is in the images of the ask service and of the agent, in both
    cells. The expected values are not in it; they stay with the builder.
    """
    form = {key: question[key] for key in ROUTING_KEYS if key in question}
    expect = question.get("expect") or {}
    form["expect"] = {key: expect[key] for key in ROUTING_EXPECT_KEYS if key in expect}
    return form


def _texts(value) -> list[str]:
    """Every key and every value of a YAML value, as texts."""
    if isinstance(value, dict):
        return [text for key, item in value.items() for text in [str(key), *_texts(item)]]
    if isinstance(value, list):
        return [text for item in value for text in _texts(item)]
    return [] if value is None else [str(value)]


def routing_form_findings(question: dict) -> list[Finding]:
    """The routing form of an entry holds no planted value (sections 4.5 and 4.6).

    A question text and its parameters name a walled or resident record by
    its id, never by one of its values.
    """
    return planted_findings("\n".join(_texts(routing_form(question))))


# --- Systems ------------------------------------------------------------------------------------


def system_names() -> list[str]:
    return sorted(path.name for path in SYSTEMS_DIR.iterdir() if path.is_dir()) if SYSTEMS_DIR.is_dir() else []


def check_system(folder: str, registration: dict, contract_document: dict, agent_contracts: dict[str, dict]) -> list[Finding]:
    """Section 6: a system reuses a projection and a part of its contract.

    agent_contracts: agent -> its contract.yaml.
    """
    out = []
    if registration["system"] != folder:
        out.append(Finding("wrong_name", f"system is {registration['system']!r}, the folder is {folder!r}"))
    if contract_document["caller"].get("system") != registration["system"]:
        out.append(Finding("wrong_name", "the caller of the contract is not the registered system"))
    if contract_document["contract"] != f"sys-{registration['system']}":
        out.append(Finding("wrong_name", f"the contract is named sys-{registration['system']}"))
    if registration["keycloak_client"] != contract_document["contract"] or registration["identity"] != contract_document["contract"]:
        out.append(Finding("wrong_name", "keycloak_client and identity carry the name of the contract"))
    if registration["purpose"] != contract_document["purpose"]:
        out.append(Finding("wrong_name", "the registration and the contract name different purposes"))
    for cell in registration["cells"]:
        if cell not in CELLS:
            out.append(Finding("unknown_scope", f"there is no cell {cell}"))

    own = agent_contracts.get(contract_document["projection"])
    if own is None:
        out.append(Finding("unknown_projection", f"there is no projection {contract_document['projection']}"))
        return out
    scopes = demo_world()["per_agent"][contract_document["projection"]]["scopes"]
    if registration["wall_scope"] not in scopes:
        out.append(
            Finding("unknown_scope", f"the projection {contract_document['projection']} has no standing build in scope {registration['wall_scope']}")
        )
    for name in contract_document["operations"]:
        if name not in own["operations"]:
            out.append(Finding("unknown_operation", f"{name} is not an operation of the contract {contract_document['projection']}"))
    for name in contract_document["platform_operations"]:
        if name not in own["platform_operations"]:
            out.append(Finding("unknown_operation", f"{name} is not a platform operation of the contract {contract_document['projection']}"))
    if len(set(contract_document["operations"])) != len(contract_document["operations"]):
        out.append(Finding("duplicate", "operations: a name is listed twice"))
    return out


# --- File hygiene ----------------------------------------------------------------------------------


def hygiene_findings(path: pathlib.Path) -> list[Finding]:
    """ASCII, LF line ends, a final newline, no tab and no trailing space."""
    raw = path.read_bytes()
    out = []
    if not raw.isascii():
        out.append(Finding("hygiene", "a character outside ASCII"))
    if b"\r" in raw:
        out.append(Finding("hygiene", "CR characters; line ends must be LF"))
    if not raw.endswith(b"\n"):
        out.append(Finding("hygiene", "no newline at the end"))
    if raw.endswith(b"\n\n"):
        out.append(Finding("hygiene", "empty lines at the end"))
    text = raw.decode("utf-8", errors="replace")
    if "\t" in text:
        out.append(Finding("hygiene", "a tab"))
    trailing = [number for number, line in enumerate(text.split("\n"), 1) if line != line.rstrip()]
    if trailing:
        out.append(Finding("hygiene", f"trailing spaces on lines {trailing}"))
    return out


PRIVATE_RE = re.compile(
    r"[A-Za-z]:[\\/](Users|Documents)|/home/[a-z]|/Users/[A-Za-z]|[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z]{2,}",
)


def private_findings(text: str) -> list[Finding]:
    """A path of one machine or an e-mail address."""
    match = PRIVATE_RE.search(text)
    return [Finding("private", f"looks like a machine path or an e-mail address: {match.group(0)!r}")] if match else []


# --- Changing a document for a bad case ----------------------------------------------------------------


def _step(node, key: str):
    return node[int(key)] if isinstance(node, list) else node[key]


def patched(document, set_values: dict | None = None, drop: list | None = None):
    """A copy of a YAML document with values set and keys dropped.

    A key with dots is a path; a number in it is a place in a list. A path
    that names no existing place is an error, so a case cannot miss its file.
    The one exception: the number one past the end of a list adds a place.
    """
    import copy

    out = copy.deepcopy(document)
    for path, value in (set_values or {}).items():
        *parents, last = str(path).split(".")
        node = out
        for key in parents:
            node = _step(node, key)
        if isinstance(node, list) and int(last) == len(node):
            node.append(value)
        elif isinstance(node, list):
            node[int(last)] = value
        else:
            node[last] = value
    for path in drop or []:
        *parents, last = str(path).split(".")
        node = out
        for key in parents:
            node = _step(node, key)
        if isinstance(node, list):
            del node[int(last)]
        else:
            del node[last]
    return out
