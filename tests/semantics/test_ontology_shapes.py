"""Ontology: the shapes are valid, complete, and catch bad records.

Test cases OLG-07 and OLG-08 of docs/test-plans/ontology.md, and the rules of
docs/contracts/generated-layout.md, section 2.2 ("Shapes").
"""

import pytest
from pyshacl import validate
from pyshacl.errors import ReportableRuntimeError
from rdflib import Graph, Literal, URIRef
from rdflib.collection import Collection
from rdflib.namespace import RDF, RDFS, SH, XSD

import semlib
from semlib import DATATYPES, DOMAINS, FIXTURES, ID, IFP

semlib.require_folder("ontology")

GOOD = FIXTURES / "ontology" / "good"
BAD = FIXTURES / "ontology" / "bad"
EXPECTED = semlib.load_yaml(BAD / "expected.yaml")
DEMO = semlib.load_yaml(FIXTURES / "ontology" / "demo_world_terms.yaml")

# What a property shape may hold (section 2.2). Every one of these can be
# turned into a data check of generated-layout.md, section 7.7.
VALUE_SHAPE = {SH.path, SH.datatype, SH.maxCount, SH.minCount, SH.pattern, SH.minInclusive, SH.maxInclusive, SH["in"]}
RELATION_SHAPE = {SH.path, SH["class"]}


def _good_graph() -> Graph:
    return semlib.merge(semlib.parse_file(GOOD / f"{domain}.ttl") for domain in DOMAINS)


def _run(data: Graph, shapes: Graph, meta_shacl: bool = False):
    """Validate records against shapes. Shapes that cannot be read fail the test."""
    try:
        conforms, report, text = validate(
            data,
            shacl_graph=shapes,
            inference="none",
            abort_on_first=False,
            meta_shacl=meta_shacl,
            advanced=False,
        )
    except ReportableRuntimeError as error:
        pytest.fail(f"the shapes are not valid SHACL: {error}")
    return conforms, report, text


def _results(report: Graph, data: Graph, shapes: Graph) -> set:
    """(entity address, node shape, path, rule) for every reported violation.

    The node shape is the shape of the record's class: there is one node shape
    per class. The reported property shape must be one of that node shape.
    """
    out = set()
    for result in report.subjects(RDF.type, SH.ValidationResult):
        focus = report.value(result, SH.focusNode)
        path = report.value(result, SH.resultPath)
        component = report.value(result, SH.sourceConstraintComponent)
        types = list(data.objects(focus, RDF.type))
        shape = "?"
        if len(types) == 1:
            node_shape = semlib.node_shape_of(types[0])
            paths = {shapes.value(prop, SH.path) for prop in shapes.objects(node_shape, SH.property)}
            if path in paths:
                shape = semlib.local(node_shape)
        out.add(
            (
                str(focus)[len(str(ID)):],
                shape,
                semlib.local(path) if path is not None else "?",
                str(component)[len(str(SH)):],
            )
        )
    return out


# --- OLG-07: the shapes themselves ------------------------------------------


@pytest.mark.parametrize("domain", DOMAINS)
def test_olg07_shapes_are_valid_shacl(domain):
    """The shapes pass the shapes-of-shapes of the SHACL standard."""
    conforms, _report, text = _run(Graph(), semlib.shapes_graph(domain), meta_shacl=True)
    assert conforms, f"{domain}/shapes.ttl is not valid SHACL:\n{text}"


def test_olg07_one_node_shape_per_class_named_after_it():
    shapes = semlib.all_shapes_graph()
    found = set(semlib.subjects_of_type(shapes, SH.NodeShape))
    expected = {semlib.node_shape_of(cls) for cls in semlib.all_classes()}
    assert found == expected, (
        f"classes without a shape: {sorted(semlib.curie(s) for s in expected - found)}; "
        f"shapes without a class: {sorted(semlib.curie(s) for s in found - expected)}"
    )
    problems = []
    for cls, folder in semlib.all_classes().items():
        shape = semlib.node_shape_of(cls)
        if list(shapes.objects(shape, SH.targetClass)) != [cls]:
            problems.append(f"{semlib.curie(shape)}: sh:targetClass must be {semlib.curie(cls)}")
        if (shape, RDF.type, SH.NodeShape) not in semlib.shapes_graph(folder):
            problems.append(f"{semlib.curie(shape)} must be written in {folder}/shapes.ttl")
        extra = set(shapes.predicates(shape, None)) - {RDF.type, SH.targetClass, SH.property}
        if extra:
            problems.append(f"{semlib.curie(shape)}: only sh:targetClass and sh:property are used ({extra})")
    assert not problems, "\n".join(problems)


def test_olg07_every_property_shape_can_become_a_data_check():
    """A value shape and a relation shape hold only what the contract allows."""
    shapes = semlib.all_shapes_graph()
    properties = semlib.all_properties()
    relations = semlib.all_relations()
    graph = semlib.terms_graph()
    problems = []
    for cls in semlib.all_classes():
        shape = semlib.node_shape_of(cls)
        paths = []
        for prop in semlib.property_shapes(shape):
            path, where = prop["path"], f"{semlib.curie(shape)} / {semlib.curie(prop['path'])}"
            paths.append(path)
            used = set(prop["predicates"])
            if path in properties:
                if not used <= VALUE_SHAPE:
                    problems.append(f"{where}: not allowed in a value shape: {sorted(semlib.curie(p) for p in used - VALUE_SHAPE)}")
                if prop["datatype"] not in DATATYPES:
                    problems.append(f"{where}: sh:datatype must be one of the six types")
                elif prop["datatype"] != graph.value(path, RDFS.range):
                    problems.append(f"{where}: sh:datatype differs from the property's rdfs:range")
                if prop["max_count"] != Literal(1):
                    problems.append(f"{where}: a value shape always has sh:maxCount 1")
                if prop["min_count"] not in (None, Literal(1)):
                    problems.append(f"{where}: sh:minCount is 1 or absent")
                problems += _check_facets(shapes, prop, where)
            elif path in relations:
                if used != RELATION_SHAPE:
                    problems.append(f"{where}: a relation shape holds sh:path and sh:class only")
                if prop["class"] != graph.value(path, RDFS.range):
                    problems.append(f"{where}: sh:class must be the relation's object class")
                if graph.value(path, RDFS.domain) != cls:
                    problems.append(f"{where}: the relation's subject class is not {semlib.curie(cls)}")
            else:
                problems.append(f"{where}: the path is not a property or relation of the ontology")
        if len(paths) != len(set(paths)):
            problems.append(f"{semlib.curie(shape)}: a path appears twice")
    assert not problems, "\n".join(problems)


def _check_facets(shapes: Graph, prop: dict, where: str) -> list:
    problems = []
    node, datatype = prop["node"], prop["datatype"]
    numeric = datatype in (XSD.integer, XSD.decimal)
    for facet in (SH.minInclusive, SH.maxInclusive):
        value = shapes.value(node, facet)
        if value is None:
            continue
        if not numeric and datatype not in (XSD.date, XSD.dateTime):
            problems.append(f"{where}: a range needs a number or a date")
        elif numeric and value.datatype not in (XSD.integer, XSD.decimal):
            problems.append(f"{where}: the bound of a range must be a number")
    low, high = shapes.value(node, SH.minInclusive), shapes.value(node, SH.maxInclusive)
    if low is not None and high is not None and not low.toPython() <= high.toPython():
        problems.append(f"{where}: the lower bound is above the upper bound")
    pattern = shapes.value(node, SH.pattern)
    if pattern is not None:
        if datatype != XSD.string:
            problems.append(f"{where}: a pattern needs text")
        if not (str(pattern).startswith("^") and str(pattern).endswith("$")):
            problems.append(f"{where}: a pattern starts with ^ and ends with $")
    allowed = shapes.value(node, SH["in"])
    if allowed is not None:
        values = list(Collection(shapes, allowed))
        if not values or any(not isinstance(v, Literal) or v.datatype not in (None, datatype) for v in values):
            problems.append(f"{where}: sh:in lists values of the property's type")
        if len(values) != len(set(values)):
            problems.append(f"{where}: sh:in lists a value twice")
    return problems


def test_olg07_shapes_and_terms_cover_each_other():
    """Every relation is in its subject's shape; every property is used by a shape."""
    graph = semlib.terms_graph()
    uses = semlib.shape_paths_by_class()
    problems = []
    for relation in semlib.all_relations():
        subject = graph.value(relation, RDFS.domain)
        if relation not in uses.get(subject, set()):
            problems.append(f"{semlib.curie(relation)} is missing from {semlib.curie(semlib.node_shape_of(subject))}")
    used = set().union(*uses.values())
    for prop, folder in semlib.all_properties().items():
        if prop not in used:
            problems.append(f"{semlib.curie(prop)} is used by no shape")
            continue
        users = {semlib.all_classes()[cls] for cls, paths in uses.items() if prop in paths}
        if folder not in users:
            problems.append(f"{semlib.curie(prop)} is written in {folder}/ but no class of that folder uses it")
    assert not problems, "\n".join(problems)


def test_demo_world_properties_are_in_the_shapes():
    uses = semlib.shape_paths_by_class()
    shapes = semlib.all_shapes_graph()
    problems = []
    for cls, names in DEMO["properties"].items():
        missing = [n for n in names if IFP[n] not in uses[IFP[cls]]]
        if missing:
            problems.append(f"ifp:{cls} must have {missing}")
    for row in DEMO["allowed_values"]:
        for prop in semlib.property_shapes(semlib.node_shape_of(IFP[row["class"]])):
            if prop["path"] == IFP[row["property"]]:
                allowed = shapes.value(prop["node"], SH["in"])
                values = {str(v) for v in Collection(shapes, allowed)} if allowed is not None else None
                if values is not None and not set(row["values"]) <= values:
                    problems.append(f"ifp:{row['class']}.{row['property']} must allow {row['values']}")
    assert not problems, "\n".join(problems)


# --- OLG-08: good records pass, bad records are reported --------------------


def test_olg08_fixture_addresses_follow_the_convention():
    """id:<class in snake_case>/<id>, the id 1-64 characters of A-Z a-z 0-9 . _ -"""
    classes = {semlib.snake(semlib.local(c)): c for c in semlib.all_classes()}
    problems = []
    for folder in (GOOD, BAD):
        for domain in DOMAINS:
            graph = semlib.parse_file(folder / f"{domain}.ttl")
            for subject, cls in graph.subject_objects(RDF.type):
                address = str(subject)
                if not address.startswith(str(ID)):
                    problems.append(f"{address}: an entity address starts with {ID}")
                    continue
                table, _, entity_id = address[len(str(ID)):].partition("/")
                if classes.get(table) != cls:
                    problems.append(f"{address}: the address does not name its class {semlib.curie(cls)}")
                if not semlib.ENTITY_ID_RE.fullmatch(entity_id):
                    problems.append(f"{address}: the id has a character that is not allowed, or is too long")
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("domain", DOMAINS)
def test_olg08_good_records_pass(domain):
    conforms, _report, text = _run(_good_graph(), semlib.shapes_graph(domain))
    assert conforms, f"good records are rejected by {domain}/shapes.ttl:\n{text}"


def test_olg08_good_records_use_every_class_relation_and_property():
    """The good fixture is a full example: nothing of the ontology is left out."""
    good = _good_graph()
    types = set(good.objects(None, RDF.type))
    predicates = set(good.predicates())
    missing = [semlib.curie(c) for c in semlib.all_classes() if c not in types]
    missing += [semlib.curie(t) for t in list(semlib.all_relations()) + list(semlib.all_properties()) if t not in predicates]
    assert not missing, f"not shown in the good fixtures: {sorted(missing)}"
    unknown = predicates - {RDF.type} - set(semlib.all_relations()) - set(semlib.all_properties())
    assert not unknown, f"the good fixtures use terms the ontology does not have: {sorted(map(str, unknown))}"
    for subject, cls in good.subject_objects(RDF.type):
        assert semlib.all_classes()[cls] == _fixture_domain(subject), (
            f"{subject} is a record of domain {semlib.all_classes()[cls]}; write it in that fixture file"
        )


def test_olg08_decimals_of_the_good_records_fit_their_scale():
    """A good record writes no more decimals than the ifp:scale of the property.

    A shape cannot say this. Ingestion checks it at the border (check kind
    scale, generated-layout.md, 7.7): fewer decimals are accepted, more are
    rejected. Every decimal property is shown at least once.
    """
    scales = semlib.scales(semlib.terms_graph())["properties"]
    problems, shown = [], set()
    for subject, predicate, value in _good_graph():
        if isinstance(value, Literal) and value.datatype == XSD.decimal:
            name = semlib.local(predicate)
            shown.add(name)
            decimals = len(str(value).partition(".")[2])
            if decimals > scales[name]:
                problems.append(f"{subject}: ifp:{name} {value} has {decimals} decimals, the scale is {scales[name]}")
    assert not problems, "\n".join(sorted(problems))
    assert shown == set(scales), f"decimal properties not shown in the good fixtures: {sorted(set(scales) - shown)}"


def _fixture_domain(subject: URIRef) -> str:
    for domain in DOMAINS:
        if (subject, RDF.type, None) in semlib.parse_file(GOOD / f"{domain}.ttl"):
            return domain
    return "?"


@pytest.mark.parametrize("domain", DOMAINS)
def test_olg08_bad_records_are_reported_with_the_shape_they_break(domain):
    """Each bad record is reported, with its shape, its path and the rule; nothing else is."""
    bad = semlib.parse_file(BAD / f"{domain}.ttl")
    shapes = semlib.all_shapes_graph()
    data = semlib.merge([_good_graph(), bad])
    conforms, report, text = _run(data, shapes)
    assert not conforms, f"the bad records of {domain} were accepted"
    reported = _results(report, data, shapes)
    expected = {(row["node"], row["shape"], row["path"], row["component"]) for row in EXPECTED[domain]}
    assert reported == expected, (
        f"not reported: {sorted(expected - reported)}\nreported but not expected: {sorted(reported - expected)}\n{text}"
    )
    bad_nodes = {str(s)[len(str(ID)):] for s in bad.subjects(RDF.type, None)}
    assert bad_nodes == {row["node"] for row in EXPECTED[domain]}, (
        "every bad record breaks exactly one rule and is listed once in expected.yaml"
    )
    assert len(EXPECTED[domain]) >= 3


def test_olg08_bad_records_cover_every_kind_of_rule():
    """Between them the bad fixtures break each kind of rule a shape can hold."""
    kinds = {row["component"] for rows in EXPECTED.values() for row in rows}
    assert kinds == {
        "MinCountConstraintComponent",
        "MaxCountConstraintComponent",
        "DatatypeConstraintComponent",
        "PatternConstraintComponent",
        "MinInclusiveConstraintComponent",
        "MaxInclusiveConstraintComponent",
        "InConstraintComponent",
        "ClassConstraintComponent",
    }
    assert set(EXPECTED) == set(DOMAINS)


def test_olg08_the_planted_reject_of_the_demo_world_is_a_shape_violation():
    """demo-world.md, case P4, row 4: a holding with weight_pct = -3.0."""
    row = {"node": "holding/HLD-PRT-EU-M001-INS-GL-0053", "shape": "HoldingShape", "path": "weightPct",
           "component": "MinInclusiveConstraintComponent"}
    assert row in EXPECTED["clients"]
