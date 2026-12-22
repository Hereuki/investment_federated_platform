"""The source files, read into plain Python objects.

Ontology (rdflib), data products, agent contracts, projections and templates (PyYAML).
Formats: docs/contracts/generated-layout.md, sections 2 to 4.
"""

from __future__ import annotations

import pathlib
import re
from dataclasses import dataclass, field

import yaml
from rdflib import RDF, RDFS, Graph, Literal, Namespace, URIRef
from rdflib.collection import Collection
from rdflib.namespace import OWL, XSD

IFP_NS = "https://ifp.example/ontology#"
IFP = Namespace(IFP_NS)
SH = Namespace("http://www.w3.org/ns/shacl#")
ONTOLOGY_IRI = URIRef("https://ifp.example/ontology")

# The contracts this compiler compiles today (the demo slice). Others are left out.
COMPILED_CONTRACTS = ("risk",)

SQL_TYPE = {"string": "text", "integer": "bigint", "decimal": "numeric", "boolean": "boolean",
            "date": "date", "dateTime": "timestamptz"}


class CompileError(Exception):
    """One error of the contract gate: <source file>:<line>: <code>: <sentence>."""

    def __init__(self, source: str, code: str, message: str, line: int = 0):
        super().__init__(f"{source}:{line}: {code}: {message}")


def snake(name: str) -> str:
    """FactorExposure -> factor_exposure, weightPct -> weight_pct."""
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def local(term) -> str:
    text = str(term)
    if text.startswith(IFP_NS):
        return text[len(IFP_NS):]
    if text.startswith("ifp:"):
        return text[4:]
    return text


def xsd_name(term) -> str:
    return str(term).rsplit("#", 1)[-1]


@dataclass
class Prop:
    name: str            # weightPct
    datatype: str        # decimal
    scale: int | None


@dataclass
class ShapeProp:
    name: str
    datatype: str
    required: bool
    pattern: str | None = None
    min: str | None = None
    max: str | None = None
    values: list | None = None
    scale: int | None = None


@dataclass
class Attribute:
    name: str
    datatype: str
    scale: int | None
    min: str | None = None
    max: str | None = None
    values: list | None = None


@dataclass
class Relation:
    name: str
    domain: str
    range: str
    attributes: list = field(default_factory=list)


@dataclass
class Ontology:
    version: str
    classes: list            # local names, sorted
    relations: dict          # name -> Relation
    properties: dict         # name -> Prop
    shapes: dict             # class -> [ShapeProp] sorted by name
    platform: set
    source_files: list       # repository paths of the .ttl files

    def class_props(self, cls: str) -> list:
        return self.shapes.get(cls, [])

    def scale_of(self, term: str) -> int | None:
        if term in self.properties:
            return self.properties[term].scale
        for relation in self.relations.values():
            for attribute in relation.attributes:
                if attribute.name == term:
                    return attribute.scale
        return None


def _num(value) -> str | None:
    if value is None:
        return None
    return str(value.toPython() if isinstance(value, Literal) else value)


def load_ontology(root: pathlib.Path) -> Ontology:
    folder = root / "ontology"
    platform_graph = Graph()
    platform_graph.parse(folder / "ifp.ttl", format="turtle")
    graph = Graph()
    files = ["ontology/ifp.ttl"]
    graph += platform_graph
    for path in sorted(folder.glob("*/*.ttl")):
        if path.parent.name == "taxonomies":
            continue
        graph.parse(path, format="turtle")
        files.append(path.relative_to(root).as_posix())
    platform = {local(s) for s in platform_graph.subjects() if str(s).startswith(IFP_NS)}
    version = str(graph.value(ONTOLOGY_IRI, OWL.versionInfo))

    classes = sorted(local(s) for s in graph.subjects(RDF.type, OWL.Class)
                     if str(s).startswith(IFP_NS) and local(s) not in platform)

    properties = {}
    for s in graph.subjects(RDF.type, OWL.DatatypeProperty):
        name = local(s)
        if name in platform:
            continue
        rng = graph.value(s, RDFS.range)
        scale = graph.value(s, IFP.scale)
        properties[name] = Prop(name, xsd_name(rng), int(scale) if scale is not None else None)

    relations = {}
    for s in graph.subjects(RDF.type, OWL.ObjectProperty):
        name = local(s)
        if name in platform:
            continue
        attributes = []
        for node in graph.objects(s, IFP.attribute):
            scale = graph.value(node, IFP.scale)
            values = graph.value(node, SH["in"])
            attributes.append(Attribute(
                name=str(graph.value(node, IFP.name)), datatype=xsd_name(graph.value(node, IFP.datatype)),
                scale=int(scale) if scale is not None else None,
                min=_num(graph.value(node, SH.minInclusive)), max=_num(graph.value(node, SH.maxInclusive)),
                values=[str(v) for v in Collection(graph, values)] if values is not None else None))
        relations[name] = Relation(name, local(graph.value(s, RDFS.domain)), local(graph.value(s, RDFS.range)),
                                   sorted(attributes, key=lambda a: a.name))

    shapes = {}
    for shape in graph.subjects(RDF.type, SH.NodeShape):
        cls = local(graph.value(shape, SH.targetClass))
        items = []
        for node in graph.objects(shape, SH.property):
            path = local(graph.value(node, SH.path))
            if path not in properties:
                continue
            datatype = graph.value(node, SH.datatype)
            min_count = graph.value(node, SH.minCount)
            values = graph.value(node, SH["in"])
            pattern = graph.value(node, SH.pattern)
            items.append(ShapeProp(
                name=path, datatype=xsd_name(datatype) if datatype is not None else properties[path].datatype,
                required=min_count is not None and int(min_count) >= 1,
                pattern=str(pattern) if pattern is not None else None,
                min=_num(graph.value(node, SH.minInclusive)), max=_num(graph.value(node, SH.maxInclusive)),
                values=[str(v) for v in Collection(graph, values)] if values is not None else None,
                scale=properties[path].scale))
        shapes[cls] = sorted(items, key=lambda p: p.name)

    for name, prop in properties.items():
        if prop.datatype == "decimal" and prop.scale is None:
            raise CompileError("ontology", "missing_scale", f"the decimal property ifp:{name} has no ifp:scale")
    return Ontology(version, classes, relations, properties, shapes, platform, files)


def _yaml(path: pathlib.Path):
    with path.open(encoding="utf-8") as handle:
        return yaml.safe_load(handle)


@dataclass
class Product:
    id: str
    folder: str               # repository path
    product: dict             # product.yaml
    contract: dict            # contract.odcs.yaml
    mapping: dict             # mapping.yaml


def load_products(root: pathlib.Path) -> list:
    found = []
    for family in ("market", "reference", "alternative", "internal", "derived"):
        for folder in sorted((root / "data-products" / family).iterdir()):
            if not (folder / "product.yaml").is_file():
                continue
            ident = f"{family}.{folder.name}"
            product = _yaml(folder / "product.yaml")
            if product.get("product") != ident:
                raise CompileError(f"{folder}/product.yaml", "unknown_term", f"product must be {ident}")
            for key in ("walls", "residency"):
                if not isinstance(product.get(key), dict):
                    raise CompileError(f"{folder}/product.yaml", "missing_wall_rule", f"{ident} has no {key} rule")
            found.append(Product(ident, folder.relative_to(root).as_posix(), product,
                                 _yaml(folder / "contract.odcs.yaml"), _yaml(folder / "mapping.yaml")))
    return sorted(found, key=lambda p: p.id)


@dataclass
class Template:
    operation: str
    rq: str
    spec: dict
    source_bytes: bytes


@dataclass
class Agent:
    name: str
    contract: dict
    projection: dict
    agent: dict
    templates: list
    instructions: bytes


def load_agent(root: pathlib.Path, name: str) -> Agent:
    folder = root / "agents" / name
    templates = []
    for rq in sorted((folder / "templates").glob("*.rq")):
        spec_path = rq.with_suffix(".yaml")
        rq_bytes = rq.read_bytes()
        spec_bytes = spec_path.read_bytes()
        templates.append(Template(rq.stem, rq_bytes.decode("utf-8"), yaml.safe_load(spec_bytes),
                                  rq_bytes + b"\n" + spec_bytes))
    return Agent(name, _yaml(folder / "contract.yaml"), _yaml(folder / "projection.yaml"),
                 _yaml(folder / "agent.yaml"), templates, (folder / "instructions.md").read_bytes())


def contract_versions(root: pathlib.Path) -> dict:
    versions = {}
    for path in sorted(list((root / "agents").glob("*/contract.yaml")) + list((root / "systems").glob("*/contract.yaml"))):
        data = _yaml(path)
        versions[data["contract"]] = str(data["version"])
    return versions
