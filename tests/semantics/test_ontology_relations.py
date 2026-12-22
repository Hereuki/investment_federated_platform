"""Ontology: relations, properties and the class hierarchy are sound.

Test cases OLG-09 and OLG-13 of docs/test-plans/ontology.md, and the rules of
docs/contracts/generated-layout.md, sections 2.2 and 2.4.
"""

import re

from rdflib import URIRef
from rdflib.namespace import OWL, RDF, RDFS, SKOS, XSD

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
        IFP.graphKind,
    }
    graph = semlib.terms_graph()
    used = set(graph.predicates())
    assert used <= allowed, f"statements the contract does not know: {sorted(semlib.curie(p) for p in used - allowed)}"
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
    for term in list(semlib.all_classes()) + list(semlib.all_relations()) + list(semlib.all_properties()):
        assert isinstance(term, URIRef)
        assert semlib.local(term) not in classes | properties, f"{semlib.curie(term)} repeats a platform term"
