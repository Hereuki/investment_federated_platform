"""Shared helpers of the semantics checker.

The checker reads the semantic source folders of the repository (ontology/,
and later data-products/, agents/, systems/, policy/) and checks them against
docs/contracts/generated-layout.md. Test modules are named after the folder
they check: test_ontology_*.py, test_dataproducts_*.py, and so on.

Nothing here writes a file or talks to a network.

Run as a program it prints the hash of a name for denylist.yaml:

    python tests/semantics/semlib.py "The Name"
"""

from __future__ import annotations

import datetime
import functools
import hashlib
import os
import pathlib
import re
import sys

import pytest
import yaml
from rdflib import Graph, Namespace, URIRef
from rdflib.namespace import OWL, RDF, RDFS, SH, SKOS, XSD

HERE = pathlib.Path(__file__).resolve().parent
ROOT = pathlib.Path(os.environ.get("IFP_REPO_ROOT", str(HERE.parents[1]))).resolve()
ONTOLOGY = ROOT / "ontology"
FIXTURES = HERE / "fixtures"

# --- Fixed by docs/contracts/generated-layout.md, section 2 ------------------

IFP = Namespace("https://ifp.example/ontology#")
ID = Namespace("https://ifp.example/id/")
TAX = Namespace("https://ifp.example/taxonomy/")
ONTOLOGY_IRI = URIRef("https://ifp.example/ontology")

PREFIXES = {
    "ifp": str(IFP),
    "id": str(ID),
    "tax": str(TAX),
    "owl": str(OWL),
    "rdf": str(RDF),
    "rdfs": str(RDFS),
    "skos": str(SKOS),
    "xsd": str(XSD),
    "sh": str(SH),
}

DOMAINS = (
    "instruments",
    "sectors",
    "esg",
    "risk",
    "clients",
    "regulatory",
    "governance",
    "macro",
)

CORE_GRAPHS = (
    "security_corporate",
    "fund_mandate_benchmark",
    "people_governance",
    "client",
    "risk_factor_exposure",
    "esg_stewardship",
    "supply_chain_peer",
    "macro_linkages",
)

ENTITY_GRAPHS = CORE_GRAPHS[:4]
ANALYTICAL_GRAPHS = CORE_GRAPHS[4:]

# Section 2.4: the six types.
DATATYPES = (XSD.string, XSD.integer, XSD.decimal, XSD.boolean, XSD.date, XSD.dateTime)

# Section 2.2: a decimal property or attribute carries ifp:scale, a whole
# number from 0 to this.
MAX_SCALE = 8

# Section 2.2: what the declaration of a relation attribute may hold.
ATTRIBUTE_STATEMENTS = (
    IFP.name,
    IFP.datatype,
    IFP.scale,
    RDFS.label,
    SKOS.altLabel,
    SKOS.definition,
    SH.minInclusive,
    SH.maxInclusive,
    SH["in"],
)

# Section 2.5: the schemes of the first build.
SCHEMES = (
    "sector-standin",
    "esg-standin",
    "riskfactor-standin",
    "regulation-standin",
    "macro-standin",
)

# Section 2.2: platform terms that must be defined in ifp.ttl. Build and Link
# are the two classes the compiler maps.
PLATFORM_CLASSES = ("Build", "Link")
# The other platform classes of section 2.2. OntologyDomain and CoreGraph
# name the eight domains and the eight core graphs. DataProduct is the
# subject class of a catalog fact (docs/contracts/api/query-api.md, 6.5).
# None of them becomes a table.
EXTRA_PLATFORM_CLASSES = ("OntologyDomain", "CoreGraph", "DataProduct")
PLATFORM_PROPERTIES = (
    "buildId",
    "buildProjection",
    "buildWallScope",
    "buildRegion",
    "recSource",
    "recValidFrom",
    "recValidTo",
    "recKnownAt",
    "linkRelation",
    "linkFrom",
    "linkTo",
    "weight",
)

# Section 2.2: the marks (annotation properties) of ifp.ttl. There is no other
# mark, and so no "reference only" mark.
PLATFORM_MARKS = (
    "domain",
    "coreGraph",
    "fiboEquivalent",
    "noFiboEquivalent",
    "describesPerson",
    "attribute",
    "datatype",
    "scale",
    "standInFor",
    "synthetic",
    "conceptClass",
    "idPrefix",
    "levels",
    "level",
    "graphKind",
)

# docs/contracts/data-model.md, 2.3 and 3.3: columns every record or build
# table already has. A property or attribute must not turn into one of them.
RESERVED_COLUMNS = frozenset(
    {
        "row_id",
        "id",
        "src_id",
        "dst_id",
        "walls",
        "residency",
        "valid_from",
        "valid_to",
        "known_at",
        "recorded_at",
        "source",
        "batch_id",
        "retracted",
        "weight",
    }
)

ENTITY_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
FIBO_IRI_RE = re.compile(
    r"^https://spec\.edmcouncil\.org/fibo/ontology/[A-Z]+(/[A-Za-z0-9]+){2,}/[A-Z][A-Za-z0-9-]*$"
)


# --- Folders ----------------------------------------------------------------


def require_folder(name: str) -> pathlib.Path:
    """Skip the calling test module when a semantic source folder is absent.

    Later branches add data-products/, agents/, systems/ and policy/. A test
    module for a folder that has not been merged yet is skipped, not failed.
    """
    folder = ROOT / name
    if not folder.is_dir():
        pytest.skip(f"folder {name}/ does not exist yet", allow_module_level=True)
    return folder


def rel(path: pathlib.Path) -> str:
    """A path as it is written in messages: relative to the repository root."""
    return path.resolve().relative_to(ROOT).as_posix()


def ontology_ttl_files() -> list[pathlib.Path]:
    return sorted(ONTOLOGY.rglob("*.ttl"))


def ontology_files() -> list[pathlib.Path]:
    """Every file under ontology/, the pages and the settings too."""
    return sorted(path for path in ONTOLOGY.rglob("*") if path.is_file())


# --- Parsing ----------------------------------------------------------------


def parse_file(path: pathlib.Path) -> Graph:
    """Parse one Turtle file. An undefined prefix is a syntax error."""
    graph = Graph()
    graph.parse(data=path.read_text(encoding="utf-8"), format="turtle")
    return graph


def merge(graphs) -> Graph:
    out = Graph()
    for graph in graphs:
        for triple in graph:
            out.add(triple)
    return out


@functools.lru_cache(maxsize=None)
def header_graph() -> Graph:
    return parse_file(ONTOLOGY / "ifp.ttl")


@functools.lru_cache(maxsize=None)
def classes_graph(domain: str) -> Graph:
    return parse_file(ONTOLOGY / domain / "classes.ttl")


@functools.lru_cache(maxsize=None)
def shapes_graph(domain: str) -> Graph:
    return parse_file(ONTOLOGY / domain / "shapes.ttl")


@functools.lru_cache(maxsize=None)
def taxonomy_graph(scheme: str) -> Graph:
    return parse_file(ONTOLOGY / "taxonomies" / f"{scheme}.ttl")


@functools.lru_cache(maxsize=None)
def terms_graph() -> Graph:
    """The header and the eight classes.ttl files."""
    return merge([header_graph()] + [classes_graph(d) for d in DOMAINS])


@functools.lru_cache(maxsize=None)
def all_shapes_graph() -> Graph:
    return merge(shapes_graph(d) for d in DOMAINS)


@functools.lru_cache(maxsize=None)
def all_taxonomies_graph() -> Graph:
    return merge(taxonomy_graph(s) for s in SCHEMES)


# --- Terms ------------------------------------------------------------------


def local(term) -> str:
    """The part of an ifp: address after the #."""
    text = str(term)
    if not text.startswith(str(IFP)):
        raise ValueError(f"{text} is not in the ifp: namespace")
    return text[len(str(IFP)):]


def curie(term) -> str:
    text = str(term)
    for prefix in ("ifp", "tax", "id", "sh", "xsd", "owl", "rdfs", "rdf", "skos"):
        base = PREFIXES[prefix]
        if text.startswith(base):
            return f"{prefix}:{text[len(base):]}"
    return f"<{text}>"


def snake(name: str) -> str:
    """FactorExposure -> factor_exposure, weightPct -> weight_pct (section 2.4)."""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).lower()


def subjects_of_type(graph: Graph, rdf_type) -> list[URIRef]:
    return sorted(s for s in set(graph.subjects(RDF.type, rdf_type)) if isinstance(s, URIRef))


def domain_classes(domain: str) -> list[URIRef]:
    return subjects_of_type(classes_graph(domain), OWL.Class)


def domain_relations(domain: str) -> list[URIRef]:
    return subjects_of_type(classes_graph(domain), OWL.ObjectProperty)


def domain_properties(domain: str) -> list[URIRef]:
    return subjects_of_type(classes_graph(domain), OWL.DatatypeProperty)


def all_classes() -> dict[URIRef, str]:
    """Every business class with the folder it is written in."""
    return {c: d for d in DOMAINS for c in domain_classes(d)}


def all_relations() -> dict[URIRef, str]:
    return {r: d for d in DOMAINS for r in domain_relations(d)}


def all_properties() -> dict[URIRef, str]:
    return {p: d for d in DOMAINS for p in domain_properties(d)}


def strings(graph: Graph, subject, predicate) -> list[str]:
    return sorted(str(o) for o in graph.objects(subject, predicate))


def attributes(relation: URIRef) -> list[dict]:
    """The declared attributes of a relation (section 2.2)."""
    graph = terms_graph()
    out = []
    for node in graph.objects(relation, IFP.attribute):
        out.append(
            {
                "node": node,
                "names": strings(graph, node, IFP.name),
                "datatypes": sorted(graph.objects(node, IFP.datatype)),
                "labels": strings(graph, node, RDFS.label),
                "alt_labels": strings(graph, node, SKOS.altLabel),
                "definitions": strings(graph, node, SKOS.definition),
            }
        )
    return sorted(out, key=lambda a: a["names"])


def scale_problems(graph: Graph) -> list[str]:
    """What is wrong with ifp:scale in a graph of terms (section 2.2, code missing_scale).

    Every property and every relation attribute of type xsd:decimal carries
    exactly one ifp:scale, a whole number from 0 to MAX_SCALE. Nothing else
    carries one.
    """
    problems = []
    for subject in sorted(set(graph.subjects(RDFS.range, XSD.decimal)) | set(graph.subjects(IFP.datatype, XSD.decimal)),
                          key=str):
        where = _term_name(graph, subject)
        values = list(graph.objects(subject, IFP.scale))
        if len(values) != 1:
            problems.append(f"{where}: a decimal needs exactly one ifp:scale (has {len(values)})")
        elif values[0].datatype != XSD.integer or not 0 <= int(values[0]) <= MAX_SCALE:
            problems.append(f"{where}: ifp:scale must be a whole number from 0 to {MAX_SCALE} (is {values[0].n3()})")
    for subject in sorted(set(graph.subjects(IFP.scale, None)), key=str):
        if XSD.decimal not in set(graph.objects(subject, RDFS.range)) | set(graph.objects(subject, IFP.datatype)):
            problems.append(f"{_term_name(graph, subject)}: only a decimal carries ifp:scale")
    return problems


def scales(graph: Graph) -> dict[str, dict[str, int]]:
    """The scale of every decimal property and attribute: {"properties": {...}, "attributes": {...}}."""
    out: dict[str, dict[str, int]] = {"properties": {}, "attributes": {}}
    for subject, value in graph.subject_objects(IFP.scale):
        if isinstance(subject, URIRef):
            out["properties"][local(subject)] = int(value)
        else:
            for name in graph.objects(subject, IFP.name):
                out["attributes"][str(name)] = int(value)
    return out


def attribute_name_problems(graph: Graph) -> list[str]:
    """Attribute names that are not unique (section 2.2, code attribute_name_clash).

    An attribute name is unique among the attributes of all relations and
    differs from the name of every value property, the platform's too.
    """
    properties = {local(p) for p in graph.subjects(RDF.type, OWL.DatatypeProperty)}
    seen: dict[str, list[str]] = {}
    for relation, node in sorted(graph.subject_objects(IFP.attribute), key=str):
        for name in graph.objects(node, IFP.name):
            seen.setdefault(str(name), []).append(curie(relation))
    problems = []
    for name, relations in sorted(seen.items()):
        if len(relations) > 1:
            problems.append(f"attribute name {name} is declared {len(relations)} times: {sorted(relations)}")
        if name in properties:
            problems.append(f"attribute name {name} of {relations[0]} is also the name of the property ifp:{name}")
    return problems


def _term_name(graph: Graph, subject) -> str:
    """A term as it is written in messages; an attribute by its relation and name."""
    if isinstance(subject, URIRef):
        return curie(subject)
    relation = graph.value(None, IFP.attribute, subject)
    names = " ".join(strings(graph, subject, IFP.name))
    return f"{curie(relation) if relation is not None else '?'} attribute {names}"


def core_graph_classes(name: str) -> dict[str, set[URIRef]]:
    """The classes of one core graph.

    "named": the classes that carry ifp:coreGraph with this name.
    "implied": the classes at an end of a relation of this core graph that do
    not name the graph themselves. They are members through the relation
    (ontology/README.md, section 1).
    """
    graph = terms_graph()
    named = {c for c in all_classes() if name in strings(graph, c, IFP.coreGraph)}
    ends = set()
    for relation in all_relations():
        if name in strings(graph, relation, IFP.coreGraph):
            ends |= set(graph.objects(relation, RDFS.domain)) | set(graph.objects(relation, RDFS.range))
    return {"named": named, "implied": ends - named}


def node_shape_of(cls: URIRef) -> URIRef:
    return IFP[local(cls) + "Shape"]


def property_shapes(shape: URIRef) -> list[dict]:
    """The property shapes of one node shape, as plain dictionaries."""
    graph = all_shapes_graph()
    out = []
    for node in graph.objects(shape, SH.property):
        out.append(
            {
                "node": node,
                "path": graph.value(node, SH.path),
                "predicates": sorted(set(graph.predicates(node, None))),
                "datatype": graph.value(node, SH.datatype),
                "class": graph.value(node, SH["class"]),
                "min_count": graph.value(node, SH.minCount),
                "max_count": graph.value(node, SH.maxCount),
            }
        )
    return sorted(out, key=lambda p: str(p["path"]))


def shape_paths_by_class() -> dict[URIRef, set[URIRef]]:
    """For every class: the terms its shape uses."""
    return {
        cls: {p["path"] for p in property_shapes(node_shape_of(cls))} for cls in all_classes()
    }


# --- Taxonomies -------------------------------------------------------------


def scheme_iri(scheme: str) -> URIRef:
    return TAX[scheme]


def concepts(scheme: str) -> list[URIRef]:
    graph = taxonomy_graph(scheme)
    return sorted(set(graph.subjects(SKOS.inScheme, scheme_iri(scheme))))


def concept_class(scheme: str) -> URIRef | None:
    return taxonomy_graph(scheme).value(scheme_iri(scheme), IFP.conceptClass)


def id_prefix(scheme: str) -> str | None:
    """The text put before a notation to make the entity id (section 2.5)."""
    value = taxonomy_graph(scheme).value(scheme_iri(scheme), IFP.idPrefix)
    return None if value is None else str(value)


def concept_ids(scheme: str) -> dict[str, str]:
    """Every concept of a scheme: its code (skos:notation) -> the id of its entity."""
    graph = taxonomy_graph(scheme)
    prefix = id_prefix(scheme) or ""
    return {str(graph.value(c, SKOS.notation)): prefix + str(graph.value(c, SKOS.notation)) for c in concepts(scheme)}


# --- Glossary ---------------------------------------------------------------


def glossary_entries() -> list[dict]:
    """Every term a person may meet, with its names and its definition.

    The glossary is not a file of its own. It is the label, the other names
    (skos:altLabel) and the definition of every class, relation, property,
    relation attribute and taxonomy concept. The compiler writes
    generated/catalog/glossary.json from the same statements.
    """
    entries = []
    graph = terms_graph()
    kinds = (
        (OWL.Class, "class"),
        (OWL.ObjectProperty, "relation"),
        (OWL.DatatypeProperty, "property"),
        (OWL.AnnotationProperty, "annotation"),
        (IFP.OntologyDomain, "domain"),
        (IFP.CoreGraph, "core graph"),
    )
    for rdf_type, kind in kinds:
        for term in subjects_of_type(graph, rdf_type):
            entries.append(
                {
                    "term": curie(term),
                    "kind": kind,
                    "labels": strings(graph, term, RDFS.label),
                    "alt_labels": strings(graph, term, SKOS.altLabel),
                    "definitions": strings(graph, term, SKOS.definition),
                }
            )
    for relation in all_relations():
        for attribute in attributes(relation):
            entries.append(
                {
                    "term": f"{curie(relation)} / {' '.join(attribute['names'])}",
                    "kind": "attribute",
                    "labels": attribute["labels"],
                    "alt_labels": attribute["alt_labels"],
                    "definitions": attribute["definitions"],
                }
            )
    for scheme in SCHEMES:
        tgraph = taxonomy_graph(scheme)
        for term in [scheme_iri(scheme)] + concepts(scheme):
            entries.append(
                {
                    "term": curie(term),
                    "kind": "scheme" if term == scheme_iri(scheme) else "concept",
                    "labels": strings(tgraph, term, SKOS.prefLabel),
                    "alt_labels": strings(tgraph, term, SKOS.altLabel),
                    "definitions": strings(tgraph, term, SKOS.definition),
                }
            )
    return entries


def normalise(words: str) -> str:
    return " ".join(words.lower().split())


def glossary_index() -> dict[str, list[str]]:
    """Each name (label or other name, lower case) -> the terms that carry it."""
    index: dict[str, list[str]] = {}
    for entry in glossary_entries():
        for name in entry["labels"] + entry["alt_labels"]:
            index.setdefault(normalise(name), []).append(entry["term"])
    return index


# --- Dated membership -------------------------------------------------------


def _as_date(value) -> datetime.date | None:
    if value is None:
        return None
    if isinstance(value, datetime.date):
        return value
    return datetime.date.fromisoformat(str(value))


def check_membership(rows: list[dict], known_concepts: set[str]) -> list[tuple[str, str]]:
    """Check dated membership rows of one taxonomy. Returns (code, member) pairs.

    A row is {member, concept, valid_from, valid_to}. valid_to is the first
    day the membership no longer holds; null means it still holds. The rules
    are those of the record tables (docs/contracts/data-model.md, 2.3):

      missing_from_date    a row has no valid_from
      bad_date             a date is not YYYY-MM-DD
      unknown_concept      the concept is not in the scheme
      end_not_after_start  valid_to is not later than valid_from
      overlap              two rows of one member hold on the same day; a
                           member that moves must have its old row closed

    Later branches can call this on the rows a generator writes.
    """
    problems: list[tuple[str, str]] = []
    by_member: dict[str, list[tuple[datetime.date, datetime.date | None]]] = {}
    for row in rows:
        member = str(row.get("member"))
        if row.get("concept") is None or str(row["concept"]) not in known_concepts:
            problems.append(("unknown_concept", member))
        if row.get("valid_from") in (None, ""):
            problems.append(("missing_from_date", member))
            continue
        try:
            start = _as_date(row["valid_from"])
            end = _as_date(row.get("valid_to"))
        except ValueError:
            problems.append(("bad_date", member))
            continue
        if end is not None and end <= start:
            problems.append(("end_not_after_start", member))
            continue
        by_member.setdefault(member, []).append((start, end))
    for member, spans in by_member.items():
        spans.sort(key=lambda span: span[0])
        for (_, end), (next_start, _) in zip(spans, spans[1:]):
            if end is None or end > next_start:
                problems.append(("overlap", member))
    return sorted(set(problems))


# --- Small readers ----------------------------------------------------------


def load_yaml(path: pathlib.Path):
    with path.open(encoding="utf-8") as handle:
        return yaml.safe_load(handle)


# --- The deny list (no licensed taxonomy content) ---------------------------


def load_denylist() -> dict:
    return load_yaml(HERE / "denylist.yaml")


def strip_stand_in_values(text: str) -> str:
    """Blank the value of ifp:standInFor, which may name a licensed scheme."""
    return re.sub(r'(ifp:standInFor\s+)"[^"]*"', r'\1""', text)


# Category names are compared by hash, in runs of 2 to this many words.
MAX_NAME_WORDS = 6


def name_words(text: str) -> list[str]:
    """A text cut into words: small letters and digits, nothing else."""
    return re.findall(r"[a-z0-9]+", text.lower())


def name_hash(name: str) -> str:
    """The form in which denylist.yaml holds a category name."""
    return hashlib.sha256(" ".join(name_words(name)).encode("ascii")).hexdigest()


def _whole_words(phrase: str) -> re.Pattern:
    return re.compile(r"(?<![A-Za-z0-9])" + re.escape(phrase) + r"(?![A-Za-z0-9])", re.IGNORECASE)


def scan_denylist(text: str, denylist: dict, codes: bool = False) -> list[str]:
    """Find names of licensed schemes in a text. Returns what was found.

    Scheme and owner names are looked for as written in the deny list, in
    capital or small letters. Category names are looked for by hash: every
    run of 2 to MAX_NAME_WORDS words of the text is hashed and looked up.

    With codes=True the forms of real codes are looked for as well (use it
    for taxonomy files). Later branches can call this on generated rows.
    """
    found = []
    for acronym in denylist["acronyms"]:
        if _whole_words(acronym).search(text):
            found.append(f"scheme name {acronym!r}")
    for name in denylist["names"]:
        if _whole_words(name).search(text):
            found.append(f"scheme or owner name {name!r}")
    hashes = set(denylist["category_name_hashes"])
    words = name_words(text)
    for size in range(2, MAX_NAME_WORDS + 1):
        for start in range(len(words) - size + 1):
            run = " ".join(words[start:start + size])
            if hashlib.sha256(run.encode("ascii")).hexdigest() in hashes:
                message = f"category name {run!r}"
                if message not in found:
                    found.append(message)
    if codes:
        for pattern in denylist["code_patterns"]:
            match = re.search(pattern["regex"], text)
            if match:
                found.append(f"code {match.group(0)!r} ({pattern['name']})")
    return found


def refused_code(scheme: str, code: str, denylist: dict) -> list[str]:
    """The rules of scheme_code_rules that a code of a stand-in scheme breaks.

    A stand-in may not use the code form of a real scheme
    (generated-layout.md, 2.5). The deny list holds the refused forms, one
    list per scheme. Give the code without the id prefix: "A1a", not
    "SEC-A1a". Later branches call this on the code of every row that loads
    a scheme. An empty list means the code may be used.
    """
    return [
        rule["name"]
        for rule in denylist["scheme_code_rules"].get(scheme, [])
        if re.search(rule["regex"], code)
    ]


def denied_label(label: str, denylist: dict) -> bool:
    """True when a word of a taxonomy label is the name of a real category.

    The words "Stand-in" at the start are not counted. A label listed under
    allowed_labels is let through.
    """
    if label in denylist["allowed_labels"]:
        return False
    bare = re.sub(r"^\s*stand-in\s+", "", label, flags=re.IGNORECASE)
    hashes = set(denylist["label_word_hashes"])
    return any(name_hash(word) in hashes for word in re.findall(r"[A-Za-z]+", bare))


if __name__ == "__main__":
    for argument in sys.argv[1:]:
        print(f"{name_hash(argument)}  {' '.join(name_words(argument))}")
