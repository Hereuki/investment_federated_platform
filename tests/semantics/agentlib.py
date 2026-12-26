"""Helpers of the agent and system checks.

The checks read agents/<agent>/ and systems/<system>/ and compare them with
docs/contracts/generated-layout.md, sections 4, 6 and 8, and with
docs/contracts/demo-world.md. Each check is a function that returns a list of
findings. A finding has a code and a plain sentence. Codes that the compiler
of the contract also has (section 8) carry the same name here:

    unknown_term, term_outside_contract, parameter_mismatch,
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
from rdflib import URIRef
from rdflib.namespace import RDF, RDFS, XSD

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


def cypher_text(agent: str, operation: str) -> str:
    return (agent_dir(agent) / "templates" / f"{operation}.cypher").read_text(encoding="utf-8")


_RETURN_ITEM_RE = re.compile(r"(?<![\w$.])([A-Za-z_]\w*)\.([A-Za-z_]\w*)\s+AS\s+([A-Za-z_]\w*)")


def column_scales(agent: str, operation: str) -> dict:
    """{returned name: scale} of the decimals a look-up returns straight from a property (the
    scale of the property, generated-layout.md 2.4); {} for a template without a .cypher file."""
    path = agent_dir(agent) / "templates" / f"{operation}.cypher"
    if not path.is_file():
        return {}
    code = "\n".join(line.split("//", 1)[0] for line in path.read_text(encoding="utf-8").splitlines())
    final = re.split(r"\bRETURN\b", code)[-1]
    out = {}
    for _, prop, name in _RETURN_ITEM_RE.findall(final):
        scale = scales().get(term(f"ifp:{prop}"))
        if scale is not None:
            out[name] = scale
    return out


@functools.lru_cache(maxsize=None)
def template_spec(agent: str, operation: str) -> dict:
    return load(agent_dir(agent) / "templates" / f"{operation}.yaml")


def all_templates() -> list[tuple[str, str]]:
    return [(agent, operation) for agent in AGENTS for operation in template_names(agent)]


# generated-layout.md 4.4, "Three kinds" (from branch 43): a look-up (graph, the default) and a
# traversal are .yaml + .cypher; an algorithm is the .yaml alone. The compiler's checker
# (traversal_rule, algorithm_rule, the deny filter) checks traversals and algorithms; the lint of
# cypherlib the look-ups.
NEO4J_ONLY_KINDS = ("traversal", "algorithm")
TEMPLATE_FILES = {"graph": {".cypher", ".yaml"}, "traversal": {".yaml", ".cypher"}, "algorithm": {".yaml"}}


def template_kind(agent: str, operation: str) -> str:
    """The kind of a template (its .yaml), graph when the key or the file is absent."""
    path = agent_dir(agent) / "templates" / f"{operation}.yaml"
    if not path.is_file():
        return "graph"
    spec = template_spec(agent, operation)
    return spec.get("kind", "graph") if isinstance(spec, dict) else "graph"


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
            if found != TEMPLATE_FILES["graph"]:
                out.append(
                    Finding("unknown_operation", f"operation {name}: templates/{name}.cypher and .yaml must both exist")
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


# --- Parameter values: the encoders ----------------------------------------------------

DECIMAL_RE = re.compile(r"^-?\d{1,18}(\.\d{1,8})?$")


def encode(parameter: dict, value):
    """Check one parameter value by its type (the encoders of section 4.4); returns it unchanged.
    ValueError when the value is refused: it never reaches the query."""
    kind = parameter["type"]
    if kind == "entity":
        if not isinstance(value, str) or not semlib.ENTITY_ID_RE.match(value):
            raise ValueError(f"{value!r} is not an entity id")
        return value
    if kind in ("string", "enum"):
        if not isinstance(value, str) or any(ord(c) < 0x20 and c != "\t" for c in value):
            raise ValueError(f"{value!r} is not a text")
        if kind == "enum" and value not in parameter["values"]:
            raise ValueError(f"{value!r} is not one of {parameter['values']}")
        if kind == "string" and len(value) > parameter.get("max_length", 200):
            raise ValueError("the text is too long")
        return value
    if kind == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{value!r} is not a whole number")
        return value
    if kind == "decimal":
        if not isinstance(value, str) or not DECIMAL_RE.match(value):
            raise ValueError(f"{value!r} is not a decimal number written as text")
        return value
    if kind == "date":
        if not isinstance(value, str) or not re.match(r"^\d{4}-\d{2}-\d{2}$", value):
            raise ValueError(f"{value!r} is not a date")
        return value
    if kind == "dateTime":
        if not isinstance(value, str) or not re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$", value):
            raise ValueError(f"{value!r} is not a UTC time")
        return value
    if kind == "boolean":
        if not isinstance(value, bool):
            raise ValueError(f"{value!r} is not true or false")
        return value
    raise ValueError(f"unknown parameter type {kind!r}")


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


def check_question(agent: str, question: dict, contract_document: dict, specs: dict[str, dict], scales: dict | None = None) -> list[Finding]:
    """One entry of questions.yaml against the contract and the templates.

    specs: operation -> the .yaml file of its template.
    scales: operation -> {column var: scale} (column_scales); with it the written form of an
    expected decimal is checked against the scale of its column.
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
    column_scale_of = (scales or {}).get(operation) or {}
    for fact in expect["facts"]:
        for column, value in fact.get("values", {}).items():
            if column not in columns:
                out.append(Finding("question_rule", f"{name}: {operation} has no column {column}"))
                continue
            problem = written_form_problem(columns[column], value, column_scale_of.get(columns[column]["var"]))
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


def written_form_problem(column: dict, value, scale: int | None = None) -> str | None:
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
        scale = scale if scale is not None else column.get("scale")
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
