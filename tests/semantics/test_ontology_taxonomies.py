"""Ontology: the stand-in taxonomies are invented, well formed and dated.

Test cases OLG-11 and OLG-12 of docs/test-plans/ontology.md, and the rules of
docs/contracts/generated-layout.md, section 2.5.
"""

import re

import pytest
from pyshacl import validate
from rdflib import Graph, Literal
from rdflib.namespace import RDF, RDFS, SKOS, XSD

import semlib
from semlib import FIXTURES, ID, IFP, ONTOLOGY, SCHEMES, TAX

semlib.require_folder("ontology")

DEMO = semlib.load_yaml(FIXTURES / "ontology" / "demo_world_terms.yaml")
MEMBERSHIP = semlib.load_yaml(FIXTURES / "ontology" / "membership.yaml")

TRUE = Literal(True)

# The one place where a licensed scheme may be named: the value of
# ifp:standInFor. Only these values are allowed (generated-layout.md, 2.5).
STAND_IN_FOR = {
    "sector-standin": "GICS / ICB",
    "esg-standin": "SASB",
    "riskfactor-standin": "Barra",
    "regulation-standin": "a licensed regulatory taxonomy",
    "macro-standin": "a licensed macro indicator taxonomy",
}

# The labels of the schemes with levels are letters and numbers only, so no
# real category name can sit in them. One form per level.
LABEL_FORMS = {
    "sector-standin": {
        1: r"Stand-in Sector [A-Z]",
        2: r"Stand-in Group [A-Z][1-9]",
        3: r"Stand-in Industry [A-Z][1-9][a-z]",
    },
    "esg-standin": {
        1: r"Stand-in Pillar [ESG]",
        2: r"Stand-in Topic [ESG][1-9]",
    },
}


def _notation(scheme: str, concept) -> str:
    return str(semlib.taxonomy_graph(scheme).value(concept, SKOS.notation))


def _level(scheme: str, concept) -> int:
    return int(semlib.taxonomy_graph(scheme).value(concept, IFP.level))


# --- The schemes ------------------------------------------------------------


def test_the_schemes_of_the_first_build_exist():
    files = sorted(p.stem for p in (ONTOLOGY / "taxonomies").glob("*.ttl"))
    assert files == sorted(SCHEMES)


@pytest.mark.parametrize("scheme", SCHEMES)
def test_a_scheme_is_marked_as_an_invented_stand_in(scheme):
    """Every scheme has ifp:standInFor, ifp:synthetic true and ifp:conceptClass."""
    graph = semlib.taxonomy_graph(scheme)
    schemes = list(graph.subjects(RDF.type, SKOS.ConceptScheme))
    assert schemes == [semlib.scheme_iri(scheme)], "one scheme per file, named after the file"
    node = schemes[0]
    stand_in = semlib.strings(graph, node, IFP.standInFor)
    assert stand_in == [STAND_IN_FOR[scheme]], (
        f"ifp:standInFor of {scheme} must be {STAND_IN_FOR[scheme]!r}; it is the one place that may name a "
        "licensed scheme, so its value is fixed"
    )
    assert list(graph.objects(node, IFP.synthetic)) == [TRUE], "ifp:synthetic true is missing"
    classes = list(graph.objects(node, IFP.conceptClass))
    assert len(classes) == 1 and classes[0] in semlib.all_classes(), "ifp:conceptClass must be a class of the ontology"
    levels = list(graph.objects(node, IFP.levels))
    assert len(levels) == 1 and levels[0].datatype == XSD.integer and int(levels[0]) >= 1
    assert len(semlib.strings(graph, node, SKOS.prefLabel)) == 1
    assert len(semlib.strings(graph, node, SKOS.definition)) == 1


def test_each_scheme_has_a_class_of_its_own():
    classes = [semlib.concept_class(scheme) for scheme in SCHEMES]
    assert len(set(classes)) == len(classes), "two schemes share a concept class"


@pytest.mark.parametrize("scheme", SCHEMES)
def test_concepts_are_well_formed(scheme):
    """tax:<scheme>/<notation>, a level, a label, a definition, and a parent below level 1."""
    graph = semlib.taxonomy_graph(scheme)
    node = semlib.scheme_iri(scheme)
    levels = int(graph.value(node, IFP.levels))
    concepts = semlib.concepts(scheme)
    assert concepts, "the scheme has no concept"
    assert set(graph.subjects(RDF.type, SKOS.Concept)) == set(concepts), "a concept without skos:inScheme"
    problems = []
    notations, labels = {}, {}
    for concept in concepts:
        where = semlib.curie(concept)
        values = semlib.strings(graph, concept, SKOS.notation)
        if len(values) != 1:
            problems.append(f"{where}: needs exactly one skos:notation")
            continue
        notation = values[0]
        if str(concept) != f"{TAX}{scheme}/{notation}":
            problems.append(f"{where}: the address must be tax:{scheme}/{notation}")
        if not re.fullmatch(r"[A-Z0-9-]{1,16}", notation):
            problems.append(f"{where}: a notation is 1-16 characters of A-Z 0-9 -")
        notations.setdefault(notation, []).append(where)
        label = semlib.strings(graph, concept, SKOS.prefLabel)
        if len(label) != 1:
            problems.append(f"{where}: needs exactly one skos:prefLabel")
        else:
            labels.setdefault(label[0].lower(), []).append(where)
        if len(semlib.strings(graph, concept, SKOS.definition)) != 1:
            problems.append(f"{where}: needs exactly one skos:definition")
        level = list(graph.objects(concept, IFP.level))
        if len(level) != 1 or level[0].datatype != XSD.integer or not 1 <= int(level[0]) <= levels:
            problems.append(f"{where}: ifp:level must be a whole number from 1 to {levels}")
            continue
        parents = list(graph.objects(concept, SKOS.broader))
        if int(level[0]) == 1 and parents:
            problems.append(f"{where}: a concept of level 1 has no skos:broader")
        if int(level[0]) > 1:
            if len(parents) != 1 or parents[0] not in concepts:
                problems.append(f"{where}: needs exactly one skos:broader, a concept of the same scheme")
            elif _level(scheme, parents[0]) != int(level[0]) - 1:
                problems.append(f"{where}: its skos:broader must be one level up")
    problems += [f"notation {n} is used twice: {c}" for n, c in notations.items() if len(c) > 1]
    problems += [f"label {n!r} is used twice: {c}" for n, c in labels.items() if len(c) > 1]
    used_levels = {_level(scheme, c) for c in concepts if graph.value(c, IFP.level) is not None}
    if used_levels != set(range(1, levels + 1)):
        problems.append(f"ifp:levels says {levels}, the concepts use levels {sorted(used_levels)}")
    allowed = {RDF.type, SKOS.inScheme, SKOS.notation, SKOS.prefLabel, SKOS.altLabel, SKOS.definition, SKOS.broader,
               IFP.level, IFP.standInFor, IFP.synthetic, IFP.conceptClass, IFP.levels}
    extra = set(graph.predicates()) - allowed
    if extra:
        problems.append(f"statements the contract does not know: {sorted(semlib.curie(p) for p in extra)}")
    assert not problems, "\n".join(problems)


def test_a_sector_code_starts_with_the_code_of_its_parent():
    graph = semlib.taxonomy_graph("sector-standin")
    for concept in semlib.concepts("sector-standin"):
        notation = _notation("sector-standin", concept)
        assert len(notation) == 2 * _level("sector-standin", concept), notation
        for parent in graph.objects(concept, SKOS.broader):
            assert notation.startswith(_notation("sector-standin", parent)), notation


@pytest.mark.parametrize("scheme", SCHEMES)
def test_concepts_fit_the_shape_of_their_class(scheme):
    """A concept becomes an entity of the concept class: name, code and level must fit its shape."""
    graph = semlib.taxonomy_graph(scheme)
    cls = semlib.concept_class(scheme)
    paths = semlib.shape_paths_by_class()[cls]
    assert {IFP.name, IFP.code} <= paths, f"{semlib.curie(cls)} needs ifp:name and ifp:code to hold a concept"
    levels = int(graph.value(semlib.scheme_iri(scheme), IFP.levels))
    assert (IFP.hierarchyLevel in paths) == (levels > 1), (
        f"{semlib.curie(cls)}: ifp:hierarchyLevel is needed when, and only when, the scheme has more than one level"
    )
    terms = semlib.terms_graph()
    to_parent = [
        r for r in semlib.all_relations()
        if terms.value(r, RDFS.domain) == cls and terms.value(r, RDFS.range) == cls
    ]
    assert (len(to_parent) == 1) == (levels > 1), (
        f"{semlib.curie(cls)}: a scheme with more than one level needs exactly one relation from the class to "
        f"itself, to hold skos:broader (found {sorted(semlib.curie(r) for r in to_parent)})"
    )
    data = Graph()
    table = semlib.snake(semlib.local(cls))
    for concept in semlib.concepts(scheme):
        notation = _notation(scheme, concept)
        entity = ID[f"{table}/TEST-{notation}"]
        assert semlib.ENTITY_ID_RE.fullmatch(f"TEST-{notation}")
        data.add((entity, RDF.type, cls))
        data.add((entity, IFP.name, Literal(str(graph.value(concept, SKOS.prefLabel)))))
        data.add((entity, IFP.code, Literal(notation)))
        if levels > 1:
            data.add((entity, IFP.hierarchyLevel, Literal(_level(scheme, concept))))
    conforms, _report, text = validate(data, shacl_graph=semlib.all_shapes_graph(), inference="none")
    assert conforms, f"concepts of {scheme} do not fit {semlib.curie(semlib.node_shape_of(cls))}:\n{text}"


def test_demo_world_concepts_exist():
    problems = []
    for scheme, wanted in DEMO["concepts"].items():
        graph = semlib.taxonomy_graph(scheme)
        for notation, label in wanted.items():
            concept = TAX[f"{scheme}/{notation}"]
            if concept not in semlib.concepts(scheme):
                problems.append(f"tax:{scheme}/{notation} is missing")
            elif label is not None and str(graph.value(concept, SKOS.prefLabel)) != label:
                problems.append(f"tax:{scheme}/{notation} must be labelled {label!r}")
    for scheme, count in DEMO["concept_counts"].items():
        if len(semlib.concepts(scheme)) != count:
            problems.append(f"{scheme} must have {count} concepts, has {len(semlib.concepts(scheme))}")
    assert not problems, "\n".join(problems)


# --- OLG-11: no licensed taxonomy content -----------------------------------


@pytest.mark.parametrize("path", semlib.ontology_ttl_files(), ids=semlib.rel)
def test_olg11_no_name_of_a_licensed_scheme(path, denylist):
    """No real scheme name, owner name or category name, in any ontology file."""
    text = semlib.strip_stand_in_values(path.read_text(encoding="utf-8"))
    is_taxonomy = path.parent.name == "taxonomies"
    found = semlib.scan_denylist(text, denylist, codes=is_taxonomy)
    assert not found, f"{semlib.rel(path)} holds licensed taxonomy content: {found}"


@pytest.mark.parametrize("scheme", SCHEMES)
def test_olg11_labels_are_stand_ins(scheme, denylist):
    """Every concept is labelled "Stand-in ..." and is not the name of a real category."""
    graph = semlib.taxonomy_graph(scheme)
    problems = []
    for concept in [semlib.scheme_iri(scheme)] + semlib.concepts(scheme):
        for label in semlib.strings(graph, concept, SKOS.prefLabel) + semlib.strings(graph, concept, SKOS.altLabel):
            if not label.startswith("Stand-in "):
                problems.append(f"{semlib.curie(concept)}: the label {label!r} must start with 'Stand-in '")
            if semlib.denied_label(label, denylist):
                problems.append(f"{semlib.curie(concept)}: the label {label!r} holds the name of a real category")
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("scheme", sorted(LABEL_FORMS))
def test_olg11_labels_of_a_scheme_with_levels_are_letters_and_numbers(scheme):
    """Stand-in Sector A, Stand-in Group A1, ...: a fixed form per level, and the code of the parent in the name."""
    graph = semlib.taxonomy_graph(scheme)
    assert int(graph.value(semlib.scheme_iri(scheme), IFP.levels)) == len(LABEL_FORMS[scheme])
    problems = []
    for concept in semlib.concepts(scheme):
        label = str(graph.value(concept, SKOS.prefLabel))
        form = LABEL_FORMS[scheme][_level(scheme, concept)]
        if not re.fullmatch(form, label):
            problems.append(f"{semlib.curie(concept)}: the label {label!r} must have the form {form}")
        if semlib.strings(graph, concept, SKOS.altLabel):
            problems.append(f"{semlib.curie(concept)}: a concept of this scheme has no other name")
        for parent in graph.objects(concept, SKOS.broader):
            parent_key = str(graph.value(parent, SKOS.prefLabel)).split()[-1]
            if not label.split()[-1].startswith(parent_key):
                problems.append(f"{semlib.curie(concept)}: the label {label!r} must start with the key of its parent, {parent_key}")
    assert not problems, "\n".join(problems)


def test_olg11_every_scheme_with_levels_has_a_label_form():
    """A scheme with more than one level cannot be added without a fixed label form."""
    for scheme in SCHEMES:
        graph = semlib.taxonomy_graph(scheme)
        if int(graph.value(semlib.scheme_iri(scheme), IFP.levels)) > 1:
            assert scheme in LABEL_FORMS, f"{scheme} has levels: give it a label form in LABEL_FORMS"


def test_olg11_the_structure_of_a_licensed_scheme_is_not_copied(denylist):
    for rule in denylist["forbidden_structures"]:
        graph = semlib.taxonomy_graph(rule["scheme"])
        levels = int(graph.value(semlib.scheme_iri(rule["scheme"]), IFP.levels))
        top = [c for c in semlib.concepts(rule["scheme"]) if _level(rule["scheme"], c) == 1]
        assert not (levels == rule["levels"] and len(top) == rule["top_level_count"]), (
            f"{rule['scheme']} has the level and category counts of a licensed scheme"
        )


def test_olg11_the_deny_list_finds_what_it_must(denylist):
    """The search itself works: a text with scheme names, a category name and code forms is caught.

    The sample holds no content of a licensed scheme: the two codes are made
    up in the form of real ones, and the category name is the made-up canary
    of the deny list.
    """
    sample = (
        'tax:x a skos:ConceptScheme ; ifp:standInFor "GICS" .\n'
        'tax:x\\/12345678 skos:prefLabel "Canary  category-NAME" ; skos:altLabel "see SASB code XX-YY" .\n'
        "# built with the Barra model, sorted the gics way\n"
    )
    found = " ".join(semlib.scan_denylist(semlib.strip_stand_in_values(sample), denylist, codes=True))
    for needle in ("'SASB'", "'Barra'", "'canary category name'", "'12345678'", "'XX-YY'", "'GICS'"):
        assert needle in found, f"{needle} was not found in the sample"
    quiet = semlib.strip_stand_in_values('tax:x a skos:ConceptScheme ; ifp:standInFor "GICS" .')
    assert not semlib.scan_denylist(quiet, denylist, codes=True), "the value of ifp:standInFor is the one allowed place"
    assert semlib.scan_denylist('skos:prefLabel "the GICS scheme"', denylist), "the name is caught elsewhere"
    assert semlib.scan_denylist("the sasb way", denylist), "a scheme name in small letters is caught"
    clean = "Stand-in Sector A, code 101010, rule EU-01, Stand-in Value Factor"
    assert not semlib.scan_denylist(clean, denylist, codes=True)


def test_olg11_a_real_category_word_inside_a_label_is_caught(denylist):
    """Not only a label that IS such a word: any label that holds one.

    The words used here are ordinary English words that the demo world itself
    uses in invented company names.
    """
    for label in ("Stand-in Energy", "Utilities", "Stand-in Energy Sector", "Stand-in energy-sector", "Stand-in Beta Factor"):
        assert semlib.denied_label(label, denylist), label
    for label in ("Stand-in Energy Price Index", "Stand-in Sector A", "Stand-in Value Factor", "Stand-in Alphabet Factor"):
        assert not semlib.denied_label(label, denylist), label


def test_olg11_category_names_are_held_as_hashes_only(denylist):
    """The deny list names schemes and owners in plain text, and category names only as hashes."""
    assert set(denylist) == {
        "acronyms", "names", "category_name_hashes", "label_word_hashes", "allowed_labels", "code_patterns",
        "forbidden_structures",
    }
    assert semlib.name_hash("Canary  category-NAME") == semlib.name_hash("canary category name")
    assert semlib.name_hash("Canary Category Name") in denylist["category_name_hashes"]
    # Each allowed label is really one of ours, and it needs its place on the list.
    labels = {
        label
        for scheme in SCHEMES
        for concept in semlib.concepts(scheme)
        for label in semlib.strings(semlib.taxonomy_graph(scheme), concept, SKOS.prefLabel)
    }
    for label in denylist["allowed_labels"]:
        assert label in labels, f"{label!r} is on the allowed list but is no label of a stand-in scheme"
        without = dict(denylist, allowed_labels=[])
        assert semlib.denied_label(label, without), f"{label!r} does not need to be on the allowed list"


# --- OLG-12: membership is dated --------------------------------------------


@pytest.mark.parametrize("scheme", SCHEMES)
def test_olg12_a_dated_relation_can_hold_the_membership(scheme):
    """Membership in a concept is a relation whose object is the concept class.

    A relation is a row of a record table, and every such row has valid_from
    and valid_to. So membership is dated by construction.
    """
    graph = semlib.terms_graph()
    cls = semlib.concept_class(scheme)
    relations = [r for r in semlib.all_relations() if graph.value(r, RDFS.range) == cls]
    assert relations, f"no relation points to {semlib.curie(cls)}: nothing can be a member of {scheme}"
    for relation in relations:
        assert graph.value(relation, RDFS.domain) in semlib.all_classes()


def test_olg12_the_membership_relation_says_it_is_dated():
    graph = semlib.terms_graph()
    relation = IFP[MEMBERSHIP["relation"]]
    assert graph.value(relation, RDFS.range) == semlib.concept_class(MEMBERSHIP["scheme"])
    definition = " ".join(semlib.strings(graph, relation, SKOS.definition))
    assert "dated" in definition, "the definition of the membership relation must say that it is dated"
    for attribute in semlib.attributes(relation):
        assert semlib.snake(attribute["names"][0]) not in ("valid_from", "valid_to")


def test_olg12_good_membership_rows_are_consistent():
    """Every row has a from-date; a member that moves has two dated rows."""
    known = {_notation(MEMBERSHIP["scheme"], c) for c in semlib.concepts(MEMBERSHIP["scheme"])}
    rows = MEMBERSHIP["good"]
    assert semlib.check_membership(rows, known) == []
    assert all(row["valid_from"] for row in rows)
    for member in MEMBERSHIP["moved"]:
        own = sorted((r for r in rows if r["member"] == member), key=lambda r: r["valid_from"])
        assert len(own) >= 2, f"{member} moved: it needs two dated rows"
        assert len({r["concept"] for r in own}) == len(own), f"{member} moved: the rows name different concepts"
        assert all(r["valid_to"] for r in own[:-1]), f"{member} moved: the old row must have an end date"
        for old, new in zip(own, own[1:]):
            assert old["valid_to"] <= new["valid_from"]


@pytest.mark.parametrize("case", MEMBERSHIP["bad"], ids=lambda case: case["case"])
def test_olg12_bad_membership_rows_are_reported(case):
    known = {_notation(MEMBERSHIP["scheme"], c) for c in semlib.concepts(MEMBERSHIP["scheme"])}
    problems = semlib.check_membership(case["rows"], known)
    assert [code for code, _member in problems] == [case["expect"]], problems


def test_olg12_bad_membership_cases_cover_every_rule():
    assert {case["expect"] for case in MEMBERSHIP["bad"]} == {
        "missing_from_date",
        "bad_date",
        "unknown_concept",
        "end_not_after_start",
        "overlap",
    }
