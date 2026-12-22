"""Ontology: relations, properties and the class hierarchy are sound.

Test cases OLG-09 and OLG-13 of docs/test-plans/ontology.md, and the rules of
docs/contracts/generated-layout.md, sections 2.2 and 2.4.
"""

import re

from rdflib import BNode, Graph, Literal, URIRef
from rdflib.namespace import OWL, RDF, RDFS, SH, SKOS, XSD

import semlib
from semlib import DATATYPES, FIXTURES, IFP

semlib.require_folder("ontology")

DEMO = semlib.load_yaml(FIXTURES / "ontology" / "demo_world_terms.yaml")

CAMEL = re.compile(r"[a-z][a-z0-9]*([A-Z][a-z0-9]+)*")


# --- OLG-09 and OLG-13: both ends of a relation -----------------------------


def test_olg13_every_relation_has_exactly_one_domain_and_one_range():
    graph = semlib.terms_graph()
    problems = []
    for relation in semlib.all_relations():
        domains = list(graph.objects(relation, RDFS.domain))
        ranges = list(graph.objects(relation, RDFS.range))
        if len(domains) != 1 or len(ranges) != 1:
            problems.append(
                f"{semlib.curie(relation)}: needs exactly one rdfs:domain and one rdfs:range "
                f"(has {len(domains)} and {len(ranges)})"
            )
    assert not problems, "\n".join(problems)


def test_olg13_platform_relations_have_a_domain_and_a_range_too():
    header = semlib.header_graph()
    for relation in semlib.subjects_of_type(header, OWL.ObjectProperty):
        assert len(list(header.objects(relation, RDFS.domain))) == 1, semlib.curie(relation)
        assert len(list(header.objects(relation, RDFS.range))) == 1, semlib.curie(relation)


def test_olg09_both_ends_of_a_relation_are_classes_that_exist():
    graph = semlib.terms_graph()
    classes = set(semlib.all_classes())
    problems = []
    for relation in semlib.all_relations():
        for predicate, word in ((RDFS.domain, "subject"), (RDFS.range, "object")):
            for end in graph.objects(relation, predicate):
                if end not in classes:
                    problems.append(
                        f"{semlib.curie(relation)}: its {word} {semlib.curie(end)} is not a class of the ontology"
                    )
    assert not problems, "\n".join(problems)


def test_a_relation_lives_in_the_folder_of_its_subject_class():
    graph = semlib.terms_graph()
    classes = semlib.all_classes()
    problems = []
    for relation, folder in semlib.all_relations().items():
        subject = graph.value(relation, RDFS.domain)
        if subject in classes and classes[subject] != folder:
            problems.append(
                f"{semlib.curie(relation)} is in {folder}/ but its subject class "
                f"{semlib.curie(subject)} is in {classes[subject]}/"
            )
    assert not problems, "\n".join(problems)


def test_demo_world_relations_have_the_ends_the_contract_names():
    graph = semlib.terms_graph()
    problems = []
    for name, (subject, obj) in DEMO["relations"].items():
        relation = IFP[name]
        if relation not in semlib.all_relations():
            problems.append(f"ifp:{name} is missing")
            continue
        ends = (semlib.local(graph.value(relation, RDFS.domain)), semlib.local(graph.value(relation, RDFS.range)))
        if ends != (subject, obj):
            problems.append(f"ifp:{name} goes {ends[0]} -> {ends[1]}, the contract says {subject} -> {obj}")
    for link in DEMO["question_links"]:
        relation = IFP[link["relation"]]
        ends = [semlib.local(e) for e in (graph.value(relation, RDFS.domain), graph.value(relation, RDFS.range)) if e]
        if ends != link["between"]:
            problems.append(f"{link['question']}: ifp:{link['relation']} must go {link['between']}, goes {ends}")
    assert not problems, "\n".join(problems)


# --- OLG-13: the class hierarchy --------------------------------------------


def test_olg13_the_class_hierarchy_has_no_cycle():
    graph = semlib.terms_graph()
    parents = {cls: set(graph.objects(cls, RDFS.subClassOf)) for cls in graph.subjects(RDFS.subClassOf, None)}

    def reaches_itself(start):
        seen, todo = set(), list(parents.get(start, ()))
        while todo:
            node = todo.pop()
            if node == start:
                return True
            if node not in seen:
                seen.add(node)
                todo.extend(parents.get(node, ()))
        return False

    cycles = sorted(semlib.curie(c) for c in parents if reaches_itself(c))
    assert not cycles, f"classes that are their own ancestor: {cycles}"
    known = set(semlib.all_classes())
    for cls, supers in parents.items():
        assert cls in known and supers <= known, f"{semlib.curie(cls)}: a parent class must be a class of the ontology"


def test_olg13_owl_is_used_only_for_the_class_hierarchy():
    """Only the plain statements of the contract: no restriction, no inverse, no equivalence."""
    allowed = {
        RDF.type,
        RDFS.label,
        RDFS.domain,
        RDFS.range,
        RDFS.subClassOf,
        SKOS.definition,
        SKOS.altLabel,
        SKOS.notation,
        OWL.versionInfo,
        IFP.domain,
        IFP.coreGraph,
        IFP.fiboEquivalent,
        IFP.noFiboEquivalent,
        IFP.describesPerson,
        IFP.attribute,
        IFP.name,
        IFP.datatype,
        IFP.scale,
        IFP.graphKind,
    }
    graph = semlib.terms_graph()
    # Rules on a relation attribute are written inside its declaration, and nowhere else.
    attribute_nodes = set(graph.objects(None, IFP.attribute))
    used = {p for s, p, _o in graph if s not in attribute_nodes}
    assert used <= allowed, f"statements the contract does not know: {sorted(semlib.curie(p) for p in used - allowed)}"
    inside = {p for s, p, _o in graph if s in attribute_nodes}
    assert inside <= set(semlib.ATTRIBUTE_STATEMENTS), (
        f"not allowed inside an attribute declaration: {sorted(semlib.curie(p) for p in inside - set(semlib.ATTRIBUTE_STATEMENTS))}"
    )
    assert all(isinstance(node, BNode) for node in attribute_nodes), "an attribute is declared in place, as a blank node"
    allowed_types = {
        OWL.Ontology,
        OWL.Class,
        OWL.ObjectProperty,
        OWL.DatatypeProperty,
        OWL.AnnotationProperty,
        IFP.OntologyDomain,
        IFP.CoreGraph,
    }
    types = set(graph.objects(None, RDF.type))
    assert types <= allowed_types, sorted(semlib.curie(t) for t in types - allowed_types)


# --- Relation attributes ----------------------------------------------------


def test_relation_attributes_are_declared_in_full():
    """ifp:attribute [ ifp:name "..." ; ifp:datatype xsd:... ], one of the six types."""
    property_names = {semlib.local(p) for p in semlib.all_properties()}
    relation_names = {semlib.local(r) for r in semlib.all_relations()}
    problems = []
    seen: dict = {}
    for relation in semlib.all_relations():
        names_here = []
        for attribute in semlib.attributes(relation):
            where = f"{semlib.curie(relation)} attribute {attribute['names']}"
            if len(attribute["names"]) != 1 or len(attribute["datatypes"]) != 1:
                problems.append(f"{where}: needs exactly one ifp:name and one ifp:datatype")
                continue
            name = attribute["names"][0]
            names_here.append(name)
            seen.setdefault(name, []).append(semlib.curie(relation))
            if not CAMEL.fullmatch(name):
                problems.append(f"{where}: the name is camelCase")
            if attribute["datatypes"][0] not in DATATYPES:
                problems.append(f"{where}: the type is not one of the six types")
            if semlib.snake(name) in semlib.RESERVED_COLUMNS:
                problems.append(f"{where}: would become the reserved column {semlib.snake(name)}")
            if name in property_names or name in relation_names:
                problems.append(f"{where}: the name is already the name of a property or relation")
        if len(names_here) != len(set(names_here)):
            problems.append(f"{semlib.curie(relation)}: an attribute name is used twice")
    problems += [f"attribute name {n} is used by several relations: {rs}" for n, rs in seen.items() if len(rs) > 1]
    assert not problems, "\n".join(problems)
    for relation, names in DEMO["attributes"].items():
        declared = {a["names"][0] for a in semlib.attributes(IFP[relation])}
        assert set(names) <= declared, f"ifp:{relation} must carry {names}"


def test_attribute_names_are_unique_and_differ_from_every_property_name():
    """generated-layout.md, 2.2: the compiler refuses a clash (attribute_name_clash).

    An attribute becomes a column of its relation's table and is read as
    ifp:<name> on the link node, so its name must lead to one thing only.
    """
    graph = semlib.terms_graph()
    assert semlib.attribute_name_problems(graph) == []
    declared = [str(name) for node in graph.objects(None, IFP.attribute) for name in graph.objects(node, IFP.name)]
    assert len(declared) == len(set(declared)) and declared, declared
    properties = {semlib.local(p) for p in semlib.subjects_of_type(graph, OWL.DatatypeProperty)}
    assert not set(declared) & properties
    assert set(semlib.PLATFORM_PROPERTIES) & properties, "the platform's properties are compared too"


def _with_attribute(relation: str, name: str) -> Graph:
    """A copy of the terms with one more attribute on a relation."""
    graph = semlib.merge([semlib.terms_graph()])
    node = BNode()
    graph.add((IFP[relation], IFP.attribute, node))
    graph.add((node, IFP.name, Literal(name)))
    graph.add((node, IFP.datatype, XSD.string))
    return graph


def test_a_clash_of_attribute_names_is_caught():
    """The check itself works: each kind of clash is reported, a new name is not."""
    again = semlib.attribute_name_problems(_with_attribute("peerOf", "revenueSharePct"))
    assert len(again) == 1 and "revenueSharePct is declared 2 times" in again[0], again
    twice = semlib.attribute_name_problems(_with_attribute("suppliesTo", "revenueSharePct"))
    assert len(twice) == 1 and "declared 2 times" in twice[0], twice
    as_property = semlib.attribute_name_problems(_with_attribute("peerOf", "weightPct"))
    assert len(as_property) == 1 and "ifp:weightPct" in as_property[0], as_property
    as_platform_property = semlib.attribute_name_problems(_with_attribute("peerOf", "weight"))
    assert len(as_platform_property) == 1 and "ifp:weight" in as_platform_property[0], as_platform_property
    assert semlib.attribute_name_problems(_with_attribute("peerOf", "peerRank")) == []


def test_only_relations_carry_attributes():
    graph = semlib.terms_graph()
    relations = set(semlib.all_relations())
    stray = sorted(semlib.curie(s) for s in graph.subjects(IFP.attribute, None) if s not in relations)
    assert not stray, f"ifp:attribute on something that is not a relation: {stray}"


# --- Data properties and the six types --------------------------------------


def test_every_property_has_one_of_the_six_types():
    graph = semlib.terms_graph()
    problems = []
    for prop in semlib.all_properties():
        ranges = list(graph.objects(prop, RDFS.range))
        if len(ranges) != 1 or ranges[0] not in DATATYPES:
            problems.append(f"{semlib.curie(prop)}: rdfs:range must be one of the six types (is {ranges})")
        if list(graph.objects(prop, RDFS.domain)):
            problems.append(f"{semlib.curie(prop)}: a data property has no rdfs:domain; its shapes say who uses it")
    assert not problems, "\n".join(problems)


# --- The scale of a decimal (generated-layout.md, 2.2 and 2.4) --------------


def test_every_decimal_property_and_attribute_has_a_scale():
    """ifp:scale, a whole number from 0 to 8, on every xsd:decimal; on nothing else (missing_scale)."""
    problems = semlib.scale_problems(semlib.terms_graph())
    assert not problems, "\n".join(problems)


def test_the_scales_are_the_ones_of_the_contract():
    """Scale 0, 1 or 2 per property and attribute, as the table of generated-layout.md, 2.4, lists them.

    The lists of the fixture are complete: a new decimal must be added there
    with its scale, on purpose.
    """
    graph = semlib.terms_graph()
    assert semlib.scales(graph) == DEMO["scales"]
    decimal_properties = {semlib.local(p) for p in semlib.all_properties() if graph.value(p, RDFS.range) == XSD.decimal}
    assert decimal_properties == set(DEMO["scales"]["properties"])
    decimal_attributes = {
        attribute["names"][0]
        for relation in semlib.all_relations()
        for attribute in semlib.attributes(relation)
        if attribute["datatypes"] == [XSD.decimal]
    }
    assert decimal_attributes == set(DEMO["scales"]["attributes"])
    assert not list(semlib.header_graph().subjects(RDFS.range, XSD.decimal)), "no platform term is a decimal"


def test_a_missing_or_wrong_scale_is_caught():
    """The check itself works, on changed copies of the terms."""

    def changed(change) -> list:
        graph = semlib.merge([semlib.terms_graph()])
        change(graph)
        return semlib.scale_problems(graph)

    attribute = next(
        node for node in semlib.terms_graph().objects(IFP.sensitiveTo, IFP.attribute)
    )
    missing = changed(lambda g: g.remove((IFP.weeklyChange, IFP.scale, None)))
    assert missing == ["ifp:weeklyChange: a decimal needs exactly one ifp:scale (has 0)"], missing
    missing = changed(lambda g: g.remove((attribute, IFP.scale, None)))
    assert missing == ["ifp:sensitiveTo attribute sensitivityBeta: a decimal needs exactly one ifp:scale (has 0)"], missing
    twice = changed(lambda g: g.add((IFP.weightPct, IFP.scale, Literal(2))))
    assert len(twice) == 1 and "has 2" in twice[0], twice
    for bad in (Literal(9), Literal(-1), Literal("2"), Literal(1.5)):
        def swap(g, bad=bad):
            g.remove((IFP.navAmount, IFP.scale, None))
            g.add((IFP.navAmount, IFP.scale, bad))
        wrong = changed(swap)
        assert len(wrong) == 1 and "whole number from 0 to 8" in wrong[0], (bad, wrong)
    stray = changed(lambda g: g.add((IFP.headline, IFP.scale, Literal(0))))
    assert stray == ["ifp:headline: only a decimal carries ifp:scale"], stray
    new = changed(lambda g: (g.add((IFP.newValue, RDF.type, OWL.DatatypeProperty)), g.add((IFP.newValue, RDFS.range, XSD.decimal))))
    assert new == ["ifp:newValue: a decimal needs exactly one ifp:scale (has 0)"], new


def test_a_rule_on_an_attribute_is_written_inside_its_declaration():
    """generated-layout.md, 2.2: sh:minInclusive, sh:maxInclusive and sh:in may stand there.

    None is used today. A bound must be a number on a number, and it stands
    on an attribute only, never on a term of its own.
    """
    graph = semlib.terms_graph()
    rules = (SH.minInclusive, SH.maxInclusive, SH["in"])
    attribute_nodes = set(graph.objects(None, IFP.attribute))
    for rule in rules:
        for subject, value in graph.subject_objects(rule):
            assert subject in attribute_nodes, f"{semlib.curie(rule)} outside an attribute declaration"
            if rule != SH["in"]:
                assert graph.value(subject, IFP.datatype) in (XSD.integer, XSD.decimal, XSD.date, XSD.dateTime)
                assert isinstance(value, Literal)


def test_platform_terms_of_the_contract_exist():
    """ifp.ttl defines the platform terms of section 2.2, and nothing else as a term."""
    header = semlib.header_graph()
    classes = {semlib.local(c) for c in semlib.subjects_of_type(header, OWL.Class)}
    assert set(semlib.PLATFORM_CLASSES) <= classes
    assert classes - set(semlib.PLATFORM_CLASSES) == set(semlib.EXTRA_PLATFORM_CLASSES)
    properties = {
        semlib.local(p)
        for kind in (OWL.ObjectProperty, OWL.DatatypeProperty)
        for p in semlib.subjects_of_type(header, kind)
    }
    assert properties == set(semlib.PLATFORM_PROPERTIES)
    expected_ranges = {
        "buildId": XSD.string,
        "buildProjection": XSD.string,
        "buildWallScope": XSD.string,
        "buildRegion": XSD.string,
        "recSource": XSD.string,
        "recValidFrom": XSD.date,
        "recValidTo": XSD.date,
        "recKnownAt": XSD.dateTime,
        "weight": XSD.double,
    }
    for name, expected in expected_ranges.items():
        assert header.value(IFP[name], RDFS.range) == expected, name
    marks = {semlib.local(m) for m in semlib.subjects_of_type(header, OWL.AnnotationProperty)}
    assert marks == set(semlib.PLATFORM_MARKS), sorted(marks ^ set(semlib.PLATFORM_MARKS))
    assert len(semlib.PLATFORM_MARKS) == 15
    for domain in semlib.DOMAINS:
        assert not semlib.subjects_of_type(semlib.classes_graph(domain), OWL.AnnotationProperty), (
            f"{domain}/classes.ttl declares a mark; marks belong in ifp.ttl"
        )
    for term in list(semlib.all_classes()) + list(semlib.all_relations()) + list(semlib.all_properties()):
        assert isinstance(term, URIRef)
        assert semlib.local(term) not in classes | properties, f"{semlib.curie(term)} repeats a platform term"
