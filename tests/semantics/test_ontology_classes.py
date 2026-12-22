"""Ontology: every class is complete.

Test cases OLG-02 to OLG-06 and OLG-10 of docs/test-plans/ontology.md.
"""

import re

from rdflib import Literal, URIRef
from rdflib.namespace import OWL, RDF, RDFS, SKOS

import semlib
from semlib import CORE_GRAPHS, DOMAINS, FIXTURES, IFP

semlib.require_folder("ontology")

DEMO = semlib.load_yaml(FIXTURES / "ontology" / "demo_world_terms.yaml")
FIBO = semlib.load_yaml(FIXTURES / "ontology" / "fibo_verified.yaml")

TRUE = Literal(True)


def _every_class():
    """Business classes and the platform classes of ifp.ttl."""
    return list(semlib.all_classes()) + semlib.subjects_of_type(semlib.header_graph(), OWL.Class)


# --- OLG-02 and OLG-03: the FIBO link ---------------------------------------


def test_olg02_every_class_has_a_fibo_link_or_the_no_equivalent_mark():
    graph = semlib.terms_graph()
    problems = []
    for cls in _every_class():
        links = list(graph.objects(cls, IFP.fiboEquivalent))
        marks = list(graph.objects(cls, IFP.noFiboEquivalent))
        if len(links) + len(marks) != 1:
            problems.append(
                f"{semlib.curie(cls)}: needs exactly one of ifp:fiboEquivalent and "
                f"ifp:noFiboEquivalent (has {len(links)} and {len(marks)})"
            )
        if marks and marks != [TRUE]:
            problems.append(f"{semlib.curie(cls)}: ifp:noFiboEquivalent must be true")
    assert not problems, "\n".join(problems)


def test_olg03_every_fibo_link_is_a_well_formed_fibo_address():
    """Checked for form, not fetched: the FIBO namespace, a path, a class name."""
    graph = semlib.terms_graph()
    problems = []
    for cls in _every_class():
        for link in graph.objects(cls, IFP.fiboEquivalent):
            if not isinstance(link, URIRef):
                problems.append(f"{semlib.curie(cls)}: the FIBO link must be an address, not text")
            elif not semlib.FIBO_IRI_RE.fullmatch(str(link)):
                problems.append(f"{semlib.curie(cls)}: not a FIBO class address: {link}")
    assert not problems, "\n".join(problems)


def test_olg03_only_classes_carry_a_fibo_link():
    graph = semlib.terms_graph()
    classes = set(_every_class())
    stray = {
        semlib.curie(s)
        for predicate in (IFP.fiboEquivalent, IFP.noFiboEquivalent)
        for s in graph.subjects(predicate, None)
        if s not in classes
    }
    assert not stray, f"only a class has a FIBO link or mark: {sorted(stray)}"


def test_olg03_fibo_links_are_the_verified_ones():
    """Each cited address was looked up in the published FIBO release.

    The record of that look-up is fixtures/ontology/fibo_verified.yaml. A new
    link must be added there by the person who checked it.
    """
    graph = semlib.terms_graph()
    cited = {
        semlib.local(cls): str(link)
        for cls in semlib.all_classes()
        for link in graph.objects(cls, IFP.fiboEquivalent)
    }
    verified = {row["class"]: row["iri"] for row in FIBO["verified"]}
    assert cited == verified, (
        f"cited but not on the verified list: {sorted(set(cited.items()) - set(verified.items()))}; "
        f"on the list but not cited: {sorted(set(verified.items()) - set(cited.items()))}"
    )
    marked = {
        semlib.local(cls) for cls in semlib.all_classes() if (cls, IFP.noFiboEquivalent, TRUE) in graph
    }
    reasons = {row["class"]: row["reason"] for row in FIBO["no_equivalent"]}
    assert marked == set(reasons), (
        f"marked 'no equivalent' without a written reason: {sorted(marked - set(reasons))}; "
        f"reason given but not marked: {sorted(set(reasons) - marked)}"
    )
    assert all(reason.strip() for reason in reasons.values())
    assert re.fullmatch(r"[0-9a-f]{64}", FIBO["source"]["sha256"])
    assert FIBO["source"]["url"].startswith("https://spec.edmcouncil.org/fibo/")


# --- OLG-04: label and definition -------------------------------------------


def test_olg04_every_term_has_one_label_and_one_definition():
    """Classes, relations, properties and annotation properties, the header's too."""
    graph = semlib.terms_graph()
    kinds = (
        OWL.Class,
        OWL.ObjectProperty,
        OWL.DatatypeProperty,
        OWL.AnnotationProperty,
        OWL.Ontology,
        IFP.OntologyDomain,
        IFP.CoreGraph,
    )
    problems = []
    for kind in kinds:
        for term in semlib.subjects_of_type(graph, kind):
            labels = semlib.strings(graph, term, RDFS.label)
            definitions = semlib.strings(graph, term, SKOS.definition)
            if len(labels) != 1 or not labels[0].strip():
                problems.append(f"{semlib.curie(term)}: needs exactly one rdfs:label")
            if len(definitions) != 1 or not definitions[0].strip():
                problems.append(f"{semlib.curie(term)}: needs exactly one skos:definition")
    assert not problems, "\n".join(problems)


def test_olg04_every_relation_attribute_has_a_label_and_a_definition():
    problems = []
    for relation in semlib.all_relations():
        for attribute in semlib.attributes(relation):
            if len(attribute["labels"]) != 1 or len(attribute["definitions"]) != 1:
                problems.append(
                    f"{semlib.curie(relation)} attribute {attribute['names']}: "
                    "needs one rdfs:label and one skos:definition"
                )
    assert not problems, "\n".join(problems)


# --- OLG-05: eight domains, none empty --------------------------------------


def test_olg05_eight_domain_folders_none_empty():
    folders = sorted(p.name for p in semlib.ONTOLOGY.iterdir() if p.is_dir() and p.name != "taxonomies")
    assert folders == sorted(DOMAINS)
    counts = {domain: len(semlib.domain_classes(domain)) for domain in DOMAINS}
    empty = [domain for domain, count in counts.items() if count == 0]
    assert not empty, f"domains without a class: {empty}"


def test_olg05_the_domain_of_a_term_is_its_folder():
    """ifp:domain on every class, relation and property, equal to the folder."""
    problems = []
    for domain in DOMAINS:
        graph = semlib.classes_graph(domain)
        terms = (
            semlib.domain_classes(domain)
            + semlib.domain_relations(domain)
            + semlib.domain_properties(domain)
        )
        for term in terms:
            values = semlib.strings(graph, term, IFP.domain)
            if values != [domain]:
                problems.append(
                    f"{semlib.curie(term)} in {domain}/classes.ttl: ifp:domain must be "
                    f'"{domain}" (is {values})'
                )
    assert not problems, "\n".join(problems)


def test_olg05_the_header_names_the_eight_domains_and_core_graphs():
    """ifp.ttl lists the domains and the core graphs, each with a plain name."""
    header = semlib.header_graph()
    domains = {
        str(header.value(node, SKOS.notation)) for node in header.subjects(RDF.type, IFP.OntologyDomain)
    }
    assert domains == set(DOMAINS)
    graphs = {
        str(header.value(node, SKOS.notation)): str(header.value(node, IFP.graphKind))
        for node in header.subjects(RDF.type, IFP.CoreGraph)
    }
    assert set(graphs) == set(CORE_GRAPHS)
    assert {g for g, kind in graphs.items() if kind == "entity"} == set(semlib.ENTITY_GRAPHS)
    assert {g for g, kind in graphs.items() if kind == "analytical"} == set(semlib.ANALYTICAL_GRAPHS)


def test_olg05_platform_terms_carry_no_domain():
    """A term of ifp.ttl belongs to no domain folder."""
    header = semlib.header_graph()
    assert not list(header.subject_objects(IFP.domain))
    assert not list(header.subject_objects(IFP.coreGraph))


# --- OLG-06: core graphs ----------------------------------------------------


def test_olg06_every_class_and_relation_is_in_a_core_graph():
    graph = semlib.terms_graph()
    problems = []
    for term in list(semlib.all_classes()) + list(semlib.all_relations()):
        values = semlib.strings(graph, term, IFP.coreGraph)
        if not values:
            problems.append(f"{semlib.curie(term)}: belongs to no core graph")
        unknown = sorted(set(values) - set(CORE_GRAPHS))
        if unknown:
            problems.append(f"{semlib.curie(term)}: unknown core graph {unknown}")
    assert not problems, "\n".join(problems)


def test_olg06_there_is_no_reference_only_mark():
    """Every class and relation is in a core graph; no mark lets one stay out.

    The marks of ifp.ttl are the fifteen of generated-layout.md, 2.2, and no
    other. The platform terms of ifp.ttl are no classes of a domain and need
    no core graph (test_olg05_platform_terms_carry_no_domain).
    """
    header = semlib.header_graph()
    marks = {semlib.local(m) for m in semlib.subjects_of_type(header, OWL.AnnotationProperty)}
    assert marks == set(semlib.PLATFORM_MARKS), sorted(marks ^ set(semlib.PLATFORM_MARKS))
    words = " ".join(
        " ".join(semlib.strings(header, IFP[m], RDFS.label) + semlib.strings(header, IFP[m], SKOS.definition))
        for m in marks
    ).lower()
    assert "reference only" not in words and "reference-only" not in words
    used = {
        semlib.local(p)
        for graph in (semlib.terms_graph(), semlib.all_taxonomies_graph())
        for p in set(graph.predicates())
        if str(p).startswith(str(IFP)) and p not in semlib.all_relations() and p not in semlib.all_properties()
    }
    stray = used - marks - set(semlib.PLATFORM_PROPERTIES)
    assert not stray, f"marks that ifp.ttl does not declare: {sorted(stray)}"
    assert marks <= used, f"marks declared and never used: {sorted(marks - used)}"


def test_olg06_all_eight_core_graphs_have_members():
    graph = semlib.terms_graph()
    members = {name: [] for name in CORE_GRAPHS}
    for term in list(semlib.all_classes()) + list(semlib.all_relations()):
        for value in semlib.strings(graph, term, IFP.coreGraph):
            members.setdefault(value, []).append(semlib.curie(term))
    empty = [name for name in CORE_GRAPHS if not members[name]]
    assert not empty, f"core graphs without a class or relation: {empty}"


def test_olg06_every_core_graph_has_classes():
    """A core graph is a group of classes and relations, so each one has classes.

    A class is a member when it names the graph, or when it is an end of a
    relation of the graph. supply_chain_peer has only members of the second
    kind: its relations link issuers.
    """
    for name in CORE_GRAPHS:
        members = semlib.core_graph_classes(name)
        assert members["named"] | members["implied"], f"core graph {name} has no class"
    supply = semlib.core_graph_classes("supply_chain_peer")
    assert supply == {"named": set(), "implied": {IFP.Issuer}}


def test_olg06_a_property_is_in_the_core_graphs_of_the_classes_that_use_it():
    """A data property carries exactly the core graphs of the classes whose shape uses it."""
    graph = semlib.terms_graph()
    uses = semlib.shape_paths_by_class()
    problems = []
    for prop in semlib.all_properties():
        expected = sorted(
            {
                value
                for cls, paths in uses.items()
                if prop in paths
                for value in semlib.strings(graph, cls, IFP.coreGraph)
            }
        )
        actual = semlib.strings(graph, prop, IFP.coreGraph)
        if actual != expected:
            problems.append(f"{semlib.curie(prop)}: ifp:coreGraph is {actual}, must be {expected}")
    assert not problems, "\n".join(problems)


def test_olg06_a_class_takes_part_in_at_least_one_relation():
    """No class stands alone: it is the subject or the object of a relation."""
    graph = semlib.terms_graph()
    linked = set()
    for relation in semlib.all_relations():
        linked |= set(graph.objects(relation, RDFS.domain)) | set(graph.objects(relation, RDFS.range))
    alone = sorted(semlib.curie(c) for c in semlib.all_classes() if c not in linked)
    assert not alone, f"classes without any relation: {alone}"


# --- OLG-10: classes that describe a person ---------------------------------


def test_olg10_classes_that_describe_a_person():
    """At least a client person, an officer or board member, and an employee."""
    graph = semlib.terms_graph()
    marked = {semlib.local(s) for s in graph.subjects(IFP.describesPerson, None)}
    values = set(graph.objects(None, IFP.describesPerson))
    assert values == {TRUE}, "ifp:describesPerson is written only with the value true"
    assert marked == {"ClientContact", "Person", "Employee"}, sorted(marked)
    assert set(DEMO["describes_person"]) <= marked
    classes = {semlib.local(c) for c in semlib.all_classes()}
    assert marked <= classes, "only a business class can describe a person"


def test_olg10_no_instrument_class_describes_a_person():
    graph = semlib.terms_graph()
    marked = set(graph.subjects(IFP.describesPerson, None))
    wrong = sorted(semlib.curie(c) for c in semlib.domain_classes("instruments") if c in marked)
    assert not wrong, f"instrument classes marked as describing a person: {wrong}"
    # An organisation is not a person either.
    for name in ("Client", "Issuer", "Fund", "Mandate"):
        assert IFP[name] not in marked


# --- The demo world can be expressed ----------------------------------------


def test_demo_world_classes_exist_in_their_domain():
    found = {domain: {semlib.local(c) for c in semlib.domain_classes(domain)} for domain in DOMAINS}
    missing = {
        domain: sorted(set(names) - found[domain])
        for domain, names in DEMO["classes"].items()
        if set(names) - found[domain]
    }
    assert not missing, f"classes of the demo world missing from their domain: {missing}"
    every = set().union(*found.values())
    for projection, names in DEMO["projections"].items():
        assert set(names) <= every, f"projection {projection}: {sorted(set(names) - every)}"


def test_the_ontology_stays_lean():
    """Nothing more than the demo world needs, plus the one class with a written reason.

    Employee: test case OLG-10 asks for a class that describes an employee.
    It is marked as describing a person and is not loaded in the demo
    (demo-world.md, section 6).
    """
    demo = {name for names in DEMO["classes"].values() for name in names}
    extra = {semlib.local(c) for c in semlib.all_classes()} - demo
    assert extra == set(DEMO["not_loaded"]) == {"Employee"}, sorted(extra)


def test_olg10_a_class_that_is_not_loaded_is_used_by_no_projection():
    """Employee stays in the ontology; no projection of the demo world names it."""
    used = {name for names in DEMO["projections"].values() for name in names}
    assert not used & set(DEMO["not_loaded"])
    graph = semlib.terms_graph()
    for name in DEMO["not_loaded"]:
        assert (IFP[name], IFP.describesPerson, TRUE) in graph, f"ifp:{name} describes a person and is marked"
