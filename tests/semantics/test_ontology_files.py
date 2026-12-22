"""Ontology: the files are where the contract says, and they parse.

Test case OLG-01 of docs/test-plans/ontology.md, and the conventions of
docs/contracts/generated-layout.md, sections 2.1 and 2.2.
"""

import re

import pytest
from rdflib import Literal, URIRef
from rdflib.namespace import OWL, RDF, SH, SKOS

import semlib
from semlib import DOMAINS, IFP, ONTOLOGY, SCHEMES

semlib.require_folder("ontology")

TTL_FILES = semlib.ontology_ttl_files()
ALL_FILES = semlib.ontology_files()

# Files that are not part of the contract layout but belong to the folder.
EXTRA_FILES = {"README.md", "TESTPLAN.md", ".gitattributes"}


def test_olg01_layout_is_the_contract_layout():
    """ifp.ttl, eight domain folders with two files each, and the taxonomies."""
    expected = {"ifp.ttl"}
    expected |= {f"{domain}/{name}" for domain in DOMAINS for name in ("classes.ttl", "shapes.ttl")}
    expected |= {f"taxonomies/{scheme}.ttl" for scheme in SCHEMES}
    found = {
        path.relative_to(ONTOLOGY).as_posix()
        for path in ONTOLOGY.rglob("*")
        if path.is_file() and path.relative_to(ONTOLOGY).as_posix() not in EXTRA_FILES
    }
    assert found == expected, (
        f"missing: {sorted(expected - found)}; not in the contract layout: {sorted(found - expected)}"
    )


@pytest.mark.parametrize("path", TTL_FILES, ids=semlib.rel)
def test_olg01_file_parses(path):
    """Every Turtle file parses. An undefined prefix is a parse error."""
    graph = semlib.parse_file(path)
    assert len(graph) > 0, f"{semlib.rel(path)} holds no statement"


@pytest.mark.parametrize("path", TTL_FILES, ids=semlib.rel)
def test_olg01_prefixes_are_the_contract_namespaces(path):
    """A prefix always stands for the same namespace, the one of the contract."""
    text = path.read_text(encoding="utf-8")
    declared = dict(re.findall(r"^@prefix\s+([A-Za-z][\w-]*):\s+<([^>]+)>\s*\.", text, flags=re.M))
    assert declared, f"{semlib.rel(path)} declares no prefix"
    wrong = {p: iri for p, iri in declared.items() if semlib.PREFIXES.get(p) != iri}
    assert not wrong, f"{semlib.rel(path)}: prefixes that differ from the contract: {wrong}"
    unused = [p for p in declared if not re.search(rf"(?<![\w-]){re.escape(p)}:(?!\s*<)", text)]
    assert not unused, f"{semlib.rel(path)}: prefixes declared but never used: {unused}"


@pytest.mark.parametrize("path", ALL_FILES, ids=semlib.rel)
def test_olg01_file_is_utf8_with_lf(path):
    """Every file of the folder: UTF-8, LF line endings, a final newline, no tab and no trailing space."""
    raw = path.read_bytes()
    text = raw.decode("utf-8")
    assert b"\r" not in raw, f"{semlib.rel(path)} has CR characters; line endings must be LF"
    assert text.endswith("\n"), f"{semlib.rel(path)} does not end with a newline"
    assert "\t" not in text, f"{semlib.rel(path)} has a tab"
    trailing = [n for n, line in enumerate(text.split("\n"), 1) if line != line.rstrip()]
    assert not trailing, f"{semlib.rel(path)} has trailing spaces on lines {trailing}"


def test_olg01_every_subject_says_what_it_is():
    """A subject without rdf:type is seen by no other check, so there must be none.

    Blank nodes (the property rules of a shape, the attributes of a relation)
    are part of the term that holds them and need no type.
    """
    problems = []
    for path in TTL_FILES:
        graph = semlib.parse_file(path)
        for subject in sorted(set(graph.subjects())):
            if isinstance(subject, URIRef) and not list(graph.objects(subject, RDF.type)):
                problems.append(f"{semlib.rel(path)}: {semlib.curie(subject)} has no rdf:type")
    assert not problems, "\n".join(problems)


def test_olg01_header_carries_the_version():
    """owl:versionInfo MAJOR.MINOR.PATCH on the one ontology header, in ifp.ttl."""
    header = semlib.header_graph()
    ontologies = semlib.subjects_of_type(header, OWL.Ontology)
    assert ontologies == [semlib.ONTOLOGY_IRI]
    versions = semlib.strings(header, semlib.ONTOLOGY_IRI, OWL.versionInfo)
    assert len(versions) == 1 and re.fullmatch(r"\d+\.\d+\.\d+", versions[0]), versions
    for domain in DOMAINS:
        assert not semlib.subjects_of_type(semlib.classes_graph(domain), OWL.Ontology)


def test_a_term_is_written_in_exactly_one_file():
    """A term lives in exactly one folder: no term is declared twice."""
    kinds = (OWL.Class, OWL.ObjectProperty, OWL.DatatypeProperty, OWL.AnnotationProperty)
    seen: dict = {}
    for path in [ONTOLOGY / "ifp.ttl"] + [ONTOLOGY / d / "classes.ttl" for d in DOMAINS]:
        graph = semlib.parse_file(path)
        for kind in kinds:
            for term in semlib.subjects_of_type(graph, kind):
                seen.setdefault(term, []).append(semlib.rel(path))
    twice = {semlib.curie(t): files for t, files in seen.items() if len(files) > 1}
    assert not twice, f"declared more than once: {twice}"
    for term in seen:
        types = set(semlib.terms_graph().objects(term, RDF.type)) & set(kinds)
        assert len(types) == 1, f"{semlib.curie(term)} has more than one kind: {types}"


def test_classes_files_hold_terms_and_shapes_files_hold_shapes():
    for domain in DOMAINS:
        assert not list(semlib.classes_graph(domain).subjects(RDF.type, SH.NodeShape)), (
            f"{domain}/classes.ttl holds a shape; shapes belong in shapes.ttl"
        )
        shapes = semlib.shapes_graph(domain)
        for kind in (OWL.Class, OWL.ObjectProperty, OWL.DatatypeProperty):
            assert not list(shapes.subjects(RDF.type, kind)), (
                f"{domain}/shapes.ttl declares a term; terms belong in classes.ttl"
            )
        assert not list(semlib.classes_graph(domain).subjects(RDF.type, SKOS.Concept))


def test_every_term_is_in_the_ifp_namespace():
    """Classes, relations, properties and shapes all start with ifp:."""
    graph = semlib.merge([semlib.terms_graph(), semlib.all_shapes_graph()])
    kinds = (OWL.Class, OWL.ObjectProperty, OWL.DatatypeProperty, OWL.AnnotationProperty, SH.NodeShape)
    outside = [
        str(term)
        for kind in kinds
        for term in semlib.subjects_of_type(graph, kind)
        if not str(term).startswith(str(IFP))
    ]
    assert not outside, f"terms outside the ifp: namespace: {outside}"


def test_names_follow_the_conventions():
    """Class PascalCase, relation and property camelCase; no clash once in snake_case."""
    problems = []
    for cls in semlib.all_classes():
        if not re.fullmatch(r"[A-Z][a-z0-9]+([A-Z][a-z0-9]+)*", semlib.local(cls)):
            problems.append(f"{semlib.curie(cls)}: a class name is PascalCase")
    for term in list(semlib.all_relations()) + list(semlib.all_properties()):
        if not re.fullmatch(r"[a-z][a-z0-9]*([A-Z][a-z0-9]+)*", semlib.local(term)):
            problems.append(f"{semlib.curie(term)}: a relation or property name is camelCase")
    # Tables and columns are named in snake_case (section 2.4): two terms must
    # not end up with the same name, and none may hide a column every table has.
    tables: dict = {}
    for cls in semlib.all_classes():
        tables.setdefault(semlib.snake(semlib.local(cls)), []).append(semlib.curie(cls))
    for relation in semlib.all_relations():
        tables.setdefault("rel_" + semlib.snake(semlib.local(relation)), []).append(semlib.curie(relation))
    problems += [f"same table name {name}: {terms}" for name, terms in tables.items() if len(terms) > 1]
    columns: dict = {}
    for prop in semlib.all_properties():
        columns.setdefault(semlib.snake(semlib.local(prop)), []).append(semlib.curie(prop))
    problems += [f"same column name {name}: {terms}" for name, terms in columns.items() if len(terms) > 1]
    problems += [
        f"{terms[0]} would become the reserved column {name}"
        for name, terms in columns.items()
        if name in semlib.RESERVED_COLUMNS
    ]
    assert not problems, "\n".join(problems)


def test_literals_are_plain_or_english():
    """Labels and definitions are in English: no language tag other than en."""
    graph = semlib.merge([semlib.terms_graph(), semlib.all_taxonomies_graph()])
    tagged = sorted(
        {str(o.language) for o in graph.objects() if isinstance(o, Literal) and o.language}
        - {"en"}
    )
    assert not tagged, f"language tags other than en: {tagged}"
