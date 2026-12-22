"""The ontology: read ontology/ and check it (generated-layout.md, sections 2.1 to 2.5).

Codes: syntax, missing_fibo_link, missing_annotation, missing_scale, attribute_name_clash,
taxonomy_not_stand_in, unknown_term, unsupported_shape.
"""

from __future__ import annotations

import pathlib
from dataclasses import dataclass, field

from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.collection import Collection
from rdflib.namespace import OWL, RDF, RDFS, SKOS, XSD

from .common import (
    CORE_GRAPHS,
    DOMAINS,
    IFP_NS,
    TAX_NS,
    Problems,
    listdir,
    local,
    rel,
    sha256_hex,
    snake,
)

IFP = Namespace(IFP_NS)
SH = Namespace("http://www.w3.org/ns/shacl#")
ONTOLOGY_IRI = URIRef("https://ifp.example/ontology")

DATATYPES = {XSD.string: "string", XSD.integer: "integer", XSD.decimal: "decimal", XSD.boolean: "boolean",
             XSD.date: "date", XSD.dateTime: "dateTime"}
MAX_SCALE = 8
# The predicates a property shape may use: each becomes a data check (7.7) or is the path.
VALUE_SHAPE_PREDICATES = {SH.path, SH.datatype, SH.minCount, SH.maxCount, SH.pattern, SH.minInclusive,
                          SH.maxInclusive, SH["in"]}
RELATION_SHAPE_PREDICATES = {SH.path, SH["class"], SH.minCount, SH.maxCount}
NODE_SHAPE_PREDICATES = {RDF.type, SH.targetClass, SH.property}
ATTRIBUTE_PREDICATES = {IFP.name, IFP.datatype, IFP.scale, RDFS.label, SKOS.altLabel, SKOS.definition,
                        SH.minInclusive, SH.maxInclusive, SH["in"]}
SCHEME_KEYS = ("standInFor", "synthetic", "conceptClass", "idPrefix", "levels")


@dataclass
class Glossed:
    label: str | None = None
    alt_labels: list = field(default_factory=list)
    definition: str | None = None


@dataclass
class OClass(Glossed):
    name: str = ""
    folder: str = ""
    core_graphs: list = field(default_factory=list)
    fibo: str | None = None
    describes_person: bool = False
    superclasses: list = field(default_factory=list)


@dataclass
class Prop(Glossed):
    name: str = ""
    folder: str = ""
    datatype: str = "string"
    scale: int | None = None
    core_graphs: list = field(default_factory=list)


@dataclass
class Attribute(Glossed):
    name: str = ""
    datatype: str = "string"
    scale: int | None = None
    min: str | None = None
    max: str | None = None
    values: list | None = None


@dataclass
class Relation(Glossed):
    name: str = ""
    folder: str = ""
    domain: str = ""
    range: str = ""
    core_graphs: list = field(default_factory=list)
    attributes: list = field(default_factory=list)


@dataclass
class ShapeProp:
    """One value property of a class, as its shape states it."""

    name: str
    datatype: str
    required: bool
    pattern: str | None = None
    min: str | None = None
    max: str | None = None
    values: list | None = None
    scale: int | None = None


@dataclass
class Concept(Glossed):
    code: str = ""
    level: int = 1
    broader: str | None = None


@dataclass
class Scheme:
    name: str
    label: str
    stand_in_for: str
    synthetic: bool
    concept_class: str
    id_prefix: str
    levels: int
    concepts: list
    source: str


@dataclass
class Ontology:
    version: str
    classes: dict  # name -> OClass
    relations: dict  # name -> Relation
    properties: dict  # name -> Prop
    shapes: dict  # class name -> [ShapeProp], sorted by name
    schemes: list  # [Scheme], sorted by name
    source_files: list  # repository paths of the .ttl files, sorted
    source_digests: dict  # repository path -> sha256 hex
    term_sources: dict = field(default_factory=dict)  # term name -> repository path

    def props(self, cls: str) -> list:
        return self.shapes.get(cls, [])

    def prop(self, cls: str, name: str) -> ShapeProp | None:
        return next((p for p in self.props(cls) if p.name == name), None)

    def attribute(self, relation: str, name: str) -> Attribute | None:
        rel_ = self.relations.get(relation)
        return next((a for a in rel_.attributes if a.name == name), None) if rel_ else None

    def attribute_names(self) -> dict:
        """Attribute name -> its relation."""
        return {a.name: r.name for r in self.relations.values() for a in r.attributes}

    def scale_of(self, term: str) -> int | None:
        if term in self.properties:
            return self.properties[term].scale
        owner = self.attribute_names().get(term)
        if owner:
            return self.attribute(owner, term).scale
        return None

    def datatype_of(self, term: str) -> str | None:
        if term in self.properties:
            return self.properties[term].datatype
        owner = self.attribute_names().get(term)
        return self.attribute(owner, term).datatype if owner else None

    def record_table(self, name: str) -> str:
        return f"rec.rel_{snake(name)}" if name in self.relations else f"rec.{snake(name)}"


def _strings(graph: Graph, subject, predicate) -> list[str]:
    return sorted(str(o) for o in graph.objects(subject, predicate))



def _num(value) -> str | None:
    if value is None:
        return None
    return str(value)


def _list(graph: Graph, node) -> list | None:
    if node is None:
        return None
    return [str(v) for v in Collection(graph, node)]


def _gloss(graph: Graph, subject, target: Glossed, label_predicate=RDFS.label) -> None:
    labels = _strings(graph, subject, label_predicate)
    definitions = _strings(graph, subject, SKOS.definition)
    target.label = labels[0] if labels else None
    target.alt_labels = _strings(graph, subject, SKOS.altLabel)
    target.definition = definitions[0] if definitions else None


def _parse(problems: Problems, path: pathlib.Path) -> Graph:
    graph = Graph()
    try:
        graph.parse(data=path.read_text(encoding="utf-8"), format="turtle")
    except Exception as error:  # noqa: BLE001 - rdflib raises many kinds
        first = str(error).strip().splitlines()[0] if str(error).strip() else type(error).__name__
        problems.add(path, "syntax", f"the file does not parse: {first}")
    return graph


def load(root: pathlib.Path, problems: Problems) -> Ontology:
    """Read ontology/ under root. Problems are collected, not raised."""
    folder = root / "ontology"
    header_path = folder / "ifp.ttl"
    if not header_path.is_file():
        problems.add("ontology/ifp.ttl", "missing_annotation", "the ontology header ontology/ifp.ttl is missing")
        return Ontology("0.0.0", {}, {}, {}, {}, [], [], {})
    header = _parse(problems, header_path)
    files = [header_path]
    platform = {local(s) for s in header.subjects() if isinstance(s, URIRef) and str(s).startswith(IFP_NS)}
    version_value = header.value(ONTOLOGY_IRI, OWL.versionInfo)
    version = str(version_value) if version_value is not None else "0.0.0"

    classes, relations, properties = {}, {}, {}
    term_sources = {}
    shape_graphs = []
    terms_graph = Graph()
    for sub in listdir(folder):
        if not sub.is_dir() or sub.name == "taxonomies":
            continue
        if sub.name not in DOMAINS:
            problems.add(sub, "missing_annotation", f"ontology/{sub.name}/ is not one of the eight domain folders")
            continue
        classes_path, shapes_path = sub / "classes.ttl", sub / "shapes.ttl"
        if classes_path.is_file():
            files.append(classes_path)
            graph = _parse(problems, classes_path)
            terms_graph += graph
            _read_terms(problems, root, graph, classes_path, sub.name, platform, classes, relations, properties,
                        term_sources)
        if shapes_path.is_file():
            files.append(shapes_path)
            shape_graphs.append((shapes_path, _parse(problems, shapes_path)))

    _check_relation_ends(problems, root, classes, relations, term_sources)
    _check_scales_and_attributes(problems, root, properties, relations, term_sources)
    shapes = _read_shapes(problems, root, shape_graphs, classes, relations, properties)

    schemes = []
    for path in listdir(folder / "taxonomies"):
        if path.suffix == ".ttl":
            files.append(path)
            schemes.append(_read_scheme(problems, root, path, classes))

    paths = sorted(rel(root, p) for p in files)
    digests = {rel(root, p): sha256_hex(p.read_bytes()) for p in files}
    return Ontology(version, dict(sorted(classes.items())), dict(sorted(relations.items())),
                    dict(sorted(properties.items())), shapes, sorted(schemes, key=lambda s: s.name), paths, digests,
                    term_sources)


def _read_terms(problems, root, graph, path, folder, platform, classes, relations, properties, term_sources):
    source = rel(root, path)

    def annotations(subject, kind: str, name: str):
        domains = _strings(graph, subject, IFP.domain)
        graphs = _strings(graph, subject, IFP.coreGraph)
        if domains != [folder]:
            problems.add(path, "missing_annotation",
                         f"{kind} ifp:{name} needs ifp:domain \"{folder}\", the folder it is written in",
                         needle=f"ifp:{name} a")
        if not graphs:
            problems.add(path, "missing_annotation", f"{kind} ifp:{name} names no core graph", needle=f"ifp:{name} a")
        for value in graphs:
            if value not in CORE_GRAPHS:
                problems.add(path, "missing_annotation", f"{kind} ifp:{name}: {value} is not one of the eight core graphs",
                             needle=f"ifp:{name} a")
        if not _strings(graph, subject, RDFS.label) or not _strings(graph, subject, SKOS.definition):
            problems.add(path, "missing_annotation", f"{kind} ifp:{name} needs rdfs:label and skos:definition",
                         needle=f"ifp:{name} a")
        return graphs

    for subject in sorted(set(graph.subjects(RDF.type, OWL.Class)), key=str):
        if not isinstance(subject, URIRef) or not str(subject).startswith(IFP_NS):
            continue
        name = local(subject)
        if name in platform:
            continue
        item = OClass(name=name, folder=folder)
        _gloss(graph, subject, item)
        item.core_graphs = annotations(subject, "class", name)
        fibo = _strings(graph, subject, IFP.fiboEquivalent)
        no_fibo = [str(v).lower() for v in graph.objects(subject, IFP.noFiboEquivalent)]
        if len(fibo) + len(no_fibo) != 1 or (no_fibo and no_fibo != ["true"]):
            problems.add(path, "missing_fibo_link",
                         f"class ifp:{name} needs exactly one of ifp:fiboEquivalent <address> and "
                         f"ifp:noFiboEquivalent true", needle=f"ifp:{name} a")
        item.fibo = fibo[0] if fibo else None
        item.describes_person = [str(v).lower() for v in graph.objects(subject, IFP.describesPerson)] == ["true"]
        item.superclasses = sorted(local(o) for o in graph.objects(subject, RDFS.subClassOf))
        classes[name] = item
        term_sources[name] = source

    for subject in sorted(set(graph.subjects(RDF.type, OWL.ObjectProperty)), key=str):
        if not isinstance(subject, URIRef) or not str(subject).startswith(IFP_NS):
            continue
        name = local(subject)
        if name in platform:
            continue
        item = Relation(name=name, folder=folder)
        _gloss(graph, subject, item)
        item.core_graphs = annotations(subject, "relation", name)
        domains = list(graph.objects(subject, RDFS.domain))
        ranges = list(graph.objects(subject, RDFS.range))
        if len(domains) != 1 or len(ranges) != 1:
            problems.add(path, "missing_annotation", f"relation ifp:{name} needs exactly one rdfs:domain and one rdfs:range",
                         needle=f"ifp:{name} a")
        item.domain = local(domains[0]) if domains else ""
        item.range = local(ranges[0]) if ranges else ""
        for node in graph.objects(subject, IFP.attribute):
            item.attributes.append(_read_attribute(problems, graph, path, name, node))
        item.attributes.sort(key=lambda a: a.name)
        relations[name] = item
        term_sources[name] = source

    for subject in sorted(set(graph.subjects(RDF.type, OWL.DatatypeProperty)), key=str):
        if not isinstance(subject, URIRef) or not str(subject).startswith(IFP_NS):
            continue
        name = local(subject)
        if name in platform:
            continue
        item = Prop(name=name, folder=folder)
        _gloss(graph, subject, item)
        item.core_graphs = annotations(subject, "property", name)
        ranges = list(graph.objects(subject, RDFS.range))
        if len(ranges) != 1 or ranges[0] not in DATATYPES:
            problems.add(path, "unknown_term", f"property ifp:{name} needs one rdfs:range of the six types of section 2.4",
                         needle=f"ifp:{name} a")
        else:
            item.datatype = DATATYPES[ranges[0]]
        scales = list(graph.objects(subject, IFP.scale))
        item.scale = int(scales[0]) if len(scales) == 1 and _is_int(scales[0]) else None
        if len(scales) > 1 or (scales and not _is_int(scales[0])):
            item.scale = -1  # reported below as missing_scale
        properties[name] = item
        term_sources[name] = source


def _is_int(value) -> bool:
    return isinstance(value, Literal) and value.datatype == XSD.integer


def _read_attribute(problems, graph, path, relation, node) -> Attribute:
    names = _strings(graph, node, IFP.name)
    datatypes = list(graph.objects(node, IFP.datatype))
    item = Attribute(name=names[0] if names else "")
    _gloss(graph, node, item)
    if len(names) != 1 or len(datatypes) != 1 or datatypes[0] not in DATATYPES:
        problems.add(path, "missing_annotation",
                     f"an attribute of ifp:{relation} needs one ifp:name and one ifp:datatype of section 2.4",
                     needle=f"ifp:{relation} a")
    else:
        item.datatype = DATATYPES[datatypes[0]]
    if not item.label or not item.definition:
        problems.add(path, "missing_annotation", f"attribute {item.name} of ifp:{relation} needs rdfs:label and skos:definition",
                     needle=f'"{item.name}"')
    for predicate in sorted(set(graph.predicates(node, None)) - ATTRIBUTE_PREDICATES, key=str):
        problems.add(path, "unsupported_shape",
                     f"attribute {item.name} of ifp:{relation}: {predicate} cannot be compiled into a data check",
                     needle=f'"{item.name}"')
    scales = list(graph.objects(node, IFP.scale))
    item.scale = int(scales[0]) if len(scales) == 1 and _is_int(scales[0]) else (None if not scales else -1)
    item.min = _num(graph.value(node, SH.minInclusive))
    item.max = _num(graph.value(node, SH.maxInclusive))
    item.values = _list(graph, graph.value(node, SH["in"]))
    return item


def _check_relation_ends(problems, root, classes, relations, term_sources):
    for name, item in relations.items():
        for end in (item.domain, item.range):
            if end and end not in classes:
                problems.add(term_sources[name], "unknown_term",
                             f"relation ifp:{name} ends at ifp:{end}, which is not a class of the ontology",
                             needle=f"ifp:{name} a")
    for name, item in classes.items():
        for parent in item.superclasses:
            if parent not in classes:
                problems.add(term_sources[name], "unknown_term", f"class ifp:{name} is a subclass of ifp:{parent}, "
                             "which is not a class of the ontology", needle=f"ifp:{name} a")


def _check_scales_and_attributes(problems, root, properties, relations, term_sources):
    def scale_problem(scale, datatype) -> str | None:
        if datatype == "decimal" and (scale is None or not 0 <= scale <= MAX_SCALE):
            return f"needs one ifp:scale, a whole number from 0 to {MAX_SCALE}"
        if datatype != "decimal" and scale is not None:
            return "carries ifp:scale, but only a decimal has a scale"
        return None

    for name, prop in properties.items():
        problem = scale_problem(prop.scale, prop.datatype)
        if problem:
            problems.add(term_sources[name], "missing_scale", f"property ifp:{name} {problem}", needle=f"ifp:{name} a")
    seen = {}
    for rname, relation in relations.items():
        for attribute in relation.attributes:
            problem = scale_problem(attribute.scale, attribute.datatype)
            if problem:
                problems.add(term_sources[rname], "missing_scale", f"attribute {attribute.name} of ifp:{rname} {problem}",
                             needle=f'"{attribute.name}"')
            seen.setdefault(attribute.name, []).append(rname)
    for name, owners in sorted(seen.items()):
        if len(owners) > 1:
            problems.add(term_sources[owners[0]], "attribute_name_clash",
                         f"the attribute name {name} is declared by {len(owners)} relations: {sorted(owners)}",
                         needle=f'"{name}"')
        if name in properties:
            problems.add(term_sources[owners[0]], "attribute_name_clash",
                         f"the attribute name {name} of ifp:{owners[0]} is also the name of a property", needle=f'"{name}"')


def _read_shapes(problems, root, shape_graphs, classes, relations, properties) -> dict:
    shapes = {}
    for path, graph in shape_graphs:
        for shape in sorted(set(graph.subjects(RDF.type, SH.NodeShape)), key=str):
            name = local(shape)
            targets = list(graph.objects(shape, SH.targetClass))
            if len(targets) != 1 or local(targets[0]) not in classes:
                problems.add(path, "unknown_term", f"shape ifp:{name} needs one sh:targetClass that is a class of the ontology",
                             needle=f"ifp:{name} a")
                continue
            cls = local(targets[0])
            for predicate in sorted(set(graph.predicates(shape, None)) - NODE_SHAPE_PREDICATES, key=str):
                problems.add(path, "unsupported_shape", f"shape ifp:{name}: {predicate} cannot be compiled into a data check",
                             needle=f"ifp:{name} a")
            items = []
            for node in graph.objects(shape, SH.property):
                item = _read_property_shape(problems, graph, path, name, cls, node, relations, properties)
                if item is not None:
                    items.append(item)
            names = [i.name for i in items]
            for dup in sorted({n for n in names if names.count(n) > 1}):
                problems.add(path, "unsupported_shape", f"shape ifp:{name} states ifp:{dup} twice", needle=f"ifp:{name} a")
            shapes[cls] = sorted(items, key=lambda i: i.name)
    return dict(sorted(shapes.items()))


def _read_property_shape(problems, graph, path, shape_name, cls, node, relations, properties):
    term = graph.value(node, SH.path)
    if not isinstance(term, URIRef) or not str(term).startswith(IFP_NS):
        problems.add(path, "unsupported_shape", f"shape ifp:{shape_name}: a property shape needs a sh:path of one ifp: term",
                     needle=f"ifp:{shape_name} a")
        return None
    name = local(term)
    predicates = set(graph.predicates(node, None))
    if name in relations:
        for predicate in sorted(predicates - RELATION_SHAPE_PREDICATES, key=str):
            problems.add(path, "unsupported_shape",
                         f"shape ifp:{shape_name}, relation ifp:{name}: {predicate} cannot be compiled into a data check",
                         needle=f"sh:path ifp:{name} ")
        relation = relations[name]
        target = graph.value(node, SH["class"])
        if relation.domain != cls or target is None or local(target) != relation.range:
            problems.add(path, "unknown_term",
                         f"shape ifp:{shape_name}: ifp:{name} leads from ifp:{relation.domain} to ifp:{relation.range}; "
                         f"the shape says ifp:{cls} and {('ifp:' + local(target)) if target is not None else 'no sh:class'}",
                         needle=f"sh:path ifp:{name} ")
        return None
    if name not in properties:
        problems.add(path, "unknown_term", f"shape ifp:{shape_name}: ifp:{name} is not a property or relation of the ontology",
                     needle=f"ifp:{name}")
        return None
    for predicate in sorted(predicates - VALUE_SHAPE_PREDICATES, key=str):
        problems.add(path, "unsupported_shape",
                     f"shape ifp:{shape_name}, property ifp:{name}: {predicate} cannot be compiled into a data check",
                     needle=f"sh:path ifp:{name} ")
    prop = properties[name]
    datatype = graph.value(node, SH.datatype)
    if datatype is None or DATATYPES.get(datatype) != prop.datatype:
        problems.add(path, "unsupported_shape",
                     f"shape ifp:{shape_name}: sh:datatype of ifp:{name} must be the range of the property (xsd:{prop.datatype})",
                     needle=f"sh:path ifp:{name} ")
    max_count = graph.value(node, SH.maxCount)
    if max_count is None or str(max_count) != "1":
        problems.add(path, "unsupported_shape",
                     f"shape ifp:{shape_name}: ifp:{name} needs sh:maxCount 1 (a value that repeats is a relation)",
                     needle=f"sh:path ifp:{name} ")
    min_count = graph.value(node, SH.minCount)
    if min_count is not None and str(min_count) not in ("0", "1"):
        problems.add(path, "unsupported_shape", f"shape ifp:{shape_name}: sh:minCount of ifp:{name} is 0 or 1",
                     needle=f"sh:path ifp:{name} ")
    pattern = graph.value(node, SH.pattern)
    return ShapeProp(
        name=name, datatype=prop.datatype, required=min_count is not None and str(min_count) == "1",
        pattern=str(pattern) if pattern is not None else None,
        min=_num(graph.value(node, SH.minInclusive)), max=_num(graph.value(node, SH.maxInclusive)),
        values=_list(graph, graph.value(node, SH["in"])), scale=prop.scale,
    )


def _read_scheme(problems, root, path, classes) -> Scheme:
    graph = _parse(problems, path)
    schemes = sorted(set(graph.subjects(RDF.type, SKOS.ConceptScheme)), key=str)
    name = path.stem
    iri = URIRef(TAX_NS + name)
    if schemes != [iri]:
        problems.add(path, "taxonomy_not_stand_in", f"the file must hold exactly one scheme, tax:{name}")
    values = {key: graph.value(iri, IFP[key]) for key in SCHEME_KEYS}
    missing = [key for key, value in values.items() if value is None]
    if missing or str(values["synthetic"]).lower() != "true":
        problems.add(path, "taxonomy_not_stand_in",
                     f"scheme tax:{name} needs ifp:standInFor, ifp:synthetic true, ifp:conceptClass, ifp:idPrefix "
                     f"and ifp:levels (missing or wrong: {', '.join(missing) or 'synthetic'})", needle="ConceptScheme")
    concept_class = local(values["conceptClass"]) if values["conceptClass"] is not None else ""
    if concept_class and concept_class not in classes:
        problems.add(path, "unknown_term", f"scheme tax:{name}: ifp:conceptClass ifp:{concept_class} is not a class",
                     needle="conceptClass")
    concepts = []
    for subject in sorted(set(graph.subjects(SKOS.inScheme, iri)), key=str):
        item = Concept(code=str(graph.value(subject, SKOS.notation) or ""))
        _gloss(graph, subject, item, label_predicate=SKOS.prefLabel)
        level = graph.value(subject, IFP.level)
        item.level = int(level) if level is not None else 1
        broader = graph.value(subject, SKOS.broader)
        item.broader = str(graph.value(broader, SKOS.notation)) if broader is not None else None
        if not item.code or not item.label:
            problems.add(path, "taxonomy_not_stand_in", f"a concept of tax:{name} needs skos:notation and skos:prefLabel",
                         needle=str(subject).rsplit("/", 1)[-1])
        concepts.append(item)
    label = graph.value(iri, SKOS.prefLabel)
    levels = values["levels"]
    return Scheme(
        name=name, label=str(label) if label is not None else name,
        stand_in_for=str(values["standInFor"] or ""), synthetic=str(values["synthetic"]).lower() == "true",
        concept_class=concept_class, id_prefix=str(values["idPrefix"] or ""),
        levels=int(levels) if levels is not None else 1,
        concepts=sorted(concepts, key=lambda c: c.code), source=rel(root, path),
    )
