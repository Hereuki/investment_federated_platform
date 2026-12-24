"""Data products: every mapping points at terms the ontology has.

Test case DPR-02 of docs/test-plans/data-products.md, and the parts of DPR-13
that need the ontology. The format is docs/contracts/generated-layout.md,
section 3.3. The half of DPR-02 that runs the schema compiler is skipped: a
later branch (08) writes the compiler.
"""

import jsonschema
import pytest
from rdflib.namespace import RDFS, XSD

import dplib
import semlib
from semlib import HERE, IFP

semlib.require_folder("data-products")
semlib.require_folder("ontology")

WORLD = dplib.world()
PRODUCTS = dplib.products()
SCHEMAS = semlib.load_yaml(HERE / "schemas" / "dataproducts.yaml")
TERMS = semlib.terms_graph()
CLASSES = {semlib.curie(cls) for cls in semlib.all_classes()}
RELATIONS = {semlib.curie(relation) for relation in semlib.all_relations()}
PROPERTIES = {semlib.local(prop) for prop in semlib.all_properties()}

NEEDS_COMPILER = ("runs in the schema compiler's test image (docker build -f compiler/Dockerfile --target test .: tests/test_outputs.py compiles every real mapping into its ingestion plan); not in this checker (relabelled in branch 37)")

# Ontology datatype -> the logical types of a contract column that can carry it.
LOGICAL_TYPES = {
    XSD.string: {"string"},
    XSD.decimal: {"number", "integer"},
    XSD.integer: {"integer"},
    XSD.boolean: {"boolean"},
    XSD.date: {"date"},
    XSD.dateTime: {"timestamp"},
}

OBJECTS = [(ident, name) for ident in PRODUCTS for name in PRODUCTS[ident]["mapping"]["objects"]]
OBJECT_IDS = [f"{ident}/{name}" for ident, name in OBJECTS]


def mapping_object(ident, name):
    return PRODUCTS[ident]["mapping"]["objects"][name]


def required_values(cls) -> set[str]:
    """The values a record of a class must have: the shape says at least one, and it is a value, not a link."""
    return {
        semlib.local(shape["path"])
        for shape in semlib.property_shapes(semlib.node_shape_of(cls))
        if shape["datatype"] is not None and shape["min_count"] is not None and int(shape["min_count"]) >= 1
    }


def used_columns(ident, name) -> set[str]:
    """Every source column the mapping of one object reads."""
    item = mapping_object(ident, name)
    used = {column for column in item["time"].values() if column}
    for entity in item["entities"]:
        used |= set(dplib.placeholders(entity["id"])) | set(entity["properties"].values())
    for relation in item["relations"]:
        used |= set(dplib.placeholders(relation["from"]["id"])) | set(dplib.placeholders(relation["to"]["id"]))
        used |= set((relation.get("attributes") or {}).values())
    for series in item["series"]:
        used |= set(dplib.placeholders(series["series_id"])) | set(dplib.placeholders(series["subject"]["id"]))
        used |= {series["ts"], series["value"]} | set(dplib.placeholders(series["unit"]))
    return used


@pytest.mark.parametrize("ident", list(PRODUCTS))
def test_mapping_file_has_the_contract_form(ident):
    validator = jsonschema.Draft202012Validator(SCHEMAS["mapping"])
    errors = sorted(validator.iter_errors(PRODUCTS[ident]["mapping"]), key=lambda error: list(map(str, error.path)))
    assert not errors, "\n".join(f"{'/'.join(map(str, e.path))}: {e.message}" for e in errors)


@pytest.mark.parametrize(("ident", "name"), OBJECTS, ids=OBJECT_IDS)
def test_dpr02_every_class_relation_and_property_exists_in_the_ontology(ident, name):
    item = mapping_object(ident, name)
    for entity in item["entities"]:
        assert entity["class"] in CLASSES, f"{entity['class']} is not a class of the ontology"
        allowed = {semlib.local(path) for path in semlib.shape_paths_by_class()[dplib.term(entity["class"])]}
        for prop in entity["properties"]:
            assert prop in PROPERTIES, f"ifp:{prop} is not a property of the ontology"
            assert prop in allowed, f"ifp:{prop} is not a value of {entity['class']} (its shape does not list it)"
    for relation in item["relations"]:
        assert relation["relation"] in RELATIONS, f"{relation['relation']} is not a relation of the ontology"
        for end in ("from", "to"):
            assert relation[end]["class"] in CLASSES, relation[end]["class"]
        declared = {name for attribute in semlib.attributes(dplib.term(relation["relation"])) for name in attribute["names"]}
        for attribute in relation.get("attributes") or {}:
            assert attribute in declared, f"{relation['relation']} has no attribute {attribute}"
    for series in item["series"]:
        assert series["subject"]["class"] in CLASSES, series["subject"]["class"]


@pytest.mark.parametrize(("ident", "name"), OBJECTS, ids=OBJECT_IDS)
def test_dpr02_relation_ends_are_the_ends_the_ontology_gives(ident, name):
    """from = the class the relation starts at, to = the class it points to."""
    for relation in mapping_object(ident, name)["relations"]:
        address = dplib.term(relation["relation"])
        assert dplib.term(relation["from"]["class"]) in set(TERMS.objects(address, RDFS.domain)), relation["relation"]
        assert dplib.term(relation["to"]["class"]) in set(TERMS.objects(address, RDFS.range)), relation["relation"]


@pytest.mark.parametrize(("ident", "name"), OBJECTS, ids=OBJECT_IDS)
def test_dpr02_every_source_column_exists_in_the_contract(ident, name):
    known = set(dplib.columns(ident, name))
    assert used_columns(ident, name) <= known, sorted(used_columns(ident, name) - known)


@pytest.mark.parametrize(("ident", "name"), OBJECTS, ids=OBJECT_IDS)
def test_dpr02_every_contract_column_is_mapped_or_is_a_tag(ident, name):
    """A column that nothing reads would be loaded nowhere."""
    product = PRODUCTS[ident]["product"]
    tags = set()
    if product["walls"]["kind"] in ("column", "rows"):
        tags.add(product["walls"]["column"])
    if product["residency"]["kind"] == "column":
        tags.add(product["residency"]["column"])
    # Fields of the tick message that route it or order it; they are no values of an entity
    # (docs/contracts/api/stream.md, section 4).
    envelope = {"schema_version", "subject_class", "kind", "seq"} if ident == "market.ticks" else set()
    unread = set(dplib.columns(ident, name)) - used_columns(ident, name) - tags - envelope
    assert not unread, sorted(unread)


@pytest.mark.parametrize(("ident", "name"), OBJECTS, ids=OBJECT_IDS)
def test_dpr02_column_types_fit_the_ontology_types(ident, name):
    for entity in mapping_object(ident, name)["entities"]:
        for prop, source in entity["properties"].items():
            datatype = TERMS.value(IFP[prop], RDFS.range)
            logical = dplib.column(ident, name, source)["logicalType"]
            assert logical in LOGICAL_TYPES[datatype], f"{source} ({logical}) cannot carry ifp:{prop} ({semlib.curie(datatype)})"
    for relation in mapping_object(ident, name)["relations"]:
        declared = {
            attribute["names"][0]: attribute["datatypes"][0]
            for attribute in semlib.attributes(dplib.term(relation["relation"]))
        }
        for attribute, source in (relation.get("attributes") or {}).items():
            logical = dplib.column(ident, name, source)["logicalType"]
            assert logical in LOGICAL_TYPES[declared[attribute]], f"{source} cannot carry {attribute}"


@pytest.mark.parametrize(("ident", "name"), OBJECTS, ids=OBJECT_IDS)
def test_dpr02_every_required_value_of_a_class_is_supplied(ident, name):
    """ontology/README.md, section 9: a row that lacks a required value is a shape violation."""
    for entity in mapping_object(ident, name)["entities"]:
        needed = required_values(dplib.term(entity["class"]))
        missing = needed - set(entity["properties"])
        assert not missing, f"{entity['class']}: no column for {sorted(missing)}"
        for prop in needed:
            source = entity["properties"][prop]
            assert dplib.column(ident, name, source)["required"] is True, (
                f"{source} carries the required value ifp:{prop} and must be required in the contract"
            )
        for column_name in dplib.placeholders(entity["id"]):
            assert dplib.column(ident, name, column_name)["required"] is True


@pytest.mark.parametrize(("ident", "name"), OBJECTS, ids=OBJECT_IDS)
def test_dpr02_time_columns_follow_the_rules(ident, name):
    """valid_from always; known_at exactly when the source states when a row became available."""
    item = mapping_object(ident, name)
    time = item["time"]
    product = PRODUCTS[ident]["product"]
    valid_from = dplib.column(ident, name, time["valid_from"])
    assert valid_from["required"] is True
    assert valid_from["logicalType"] in (("date", "timestamp") if item["series"] else ("date",))
    if time["valid_to"]:
        assert dplib.column(ident, name, time["valid_to"])["logicalType"] == "date"
        assert dplib.column(ident, name, time["valid_to"])["required"] is False, "an open row has no end date"
    if product["records_availability"]:
        assert time["known_at"], "records_availability is true, so known_at is required"
        known_at = dplib.column(ident, name, time["known_at"])
        assert known_at["logicalType"] == "timestamp" and known_at["required"] is True
    else:
        assert time["known_at"] is None, "the source states no availability date; ingestion uses the batch start"


@pytest.mark.parametrize(("ident", "name"), OBJECTS, ids=OBJECT_IDS)
def test_dpr02_every_end_the_row_does_not_write_must_exist(ident, name):
    """Both ends of a relation: an end the same row does not write says must_exist.

    A link from or to an entity nobody loads is otherwise not noticed
    (docs/contracts/generated-layout.md, 3.3). An end the row writes itself
    needs no check, and these mappings ask for none there. The stream is the
    one exception: a tick names its subject, and tick ingestion does not look
    it up in a landing file.
    """
    item = mapping_object(ident, name)
    own = {(entity["class"], entity["id"]) for entity in item["entities"]}
    for relation in item["relations"]:
        for end in ("from", "to"):
            same_row = (relation[end]["class"], relation[end]["id"]) in own
            found = relation[end].get("resolve", "none")
            assert found == ("none" if same_row else "must_exist"), f"{relation['relation']}: the {end} end"
    for series in item["series"]:
        expected = "none" if ident == "market.ticks" else "must_exist"
        assert series["subject"]["resolve"] == expected


def test_dpr02_the_from_end_must_exist_in_the_relations_that_write_no_entity():
    """The relations whose from entity another line writes (docs/contracts/CHANGES-AFTER-SEMANTICS.md, B-14), and the topic hierarchy."""
    found = sorted(
        (ident, name, relation["relation"][4:], relation["from"]["class"][4:])
        for ident, name in OBJECTS
        for relation in mapping_object(ident, name)["relations"]
        if relation["from"].get("resolve") == "must_exist"
    )
    assert found == [
        ("alternative.macro_linkages", "sensitivities", "sensitiveTo", "Issuer"),
        ("alternative.supply_chain", "peer_links", "peerOf", "Issuer"),
        ("alternative.supply_chain", "supplier_links", "suppliesTo", "Issuer"),
        ("internal.engagements", "esg_topic_hierarchy", "partOfTopic", "EsgTopic"),
        ("internal.mandates", "restriction_sectors", "excludesSector", "MandateRestriction"),
        ("reference.officers", "roles", "holdsRoleAt", "Person"),
        ("reference.sector_classification", "issuer_sectors", "classifiedAs", "Issuer"),
        ("reference.sector_classification", "sector_hierarchy", "partOfSector", "SectorNode"),
    ]


@pytest.mark.parametrize(("ident", "name"), OBJECTS, ids=OBJECT_IDS)
def test_dpr02_a_link_column_is_required(ident, name):
    """A link that must exist is enforced by the contract: the columns of both ids are required.

    A relation whose id is built from an empty column would write no link,
    without an error (docs/contracts/generated-layout.md, 3.3). No link of
    the demo is optional, so every such column is required.
    """
    for relation in mapping_object(ident, name)["relations"]:
        for end in ("from", "to"):
            for column_name in dplib.placeholders(relation[end]["id"]):
                assert dplib.column(ident, name, column_name)["required"] is True, (
                    f"{relation['relation']}: {column_name} may be empty"
                )


def test_dpr02_series_products_fill_series_and_nothing_else():
    kinds = {}
    for ident, name in OBJECTS:
        item = mapping_object(ident, name)
        if item["series"]:
            assert not item["entities"] and not item["relations"], f"{ident}/{name} mixes series and entities"
            assert PRODUCTS[ident]["family"] == "market"
            kinds[ident] = sorted(series["kind"] for series in item["series"])
            for series in item["series"]:
                assert series["kind"] in dplib.SERIES_KINDS
        else:
            assert item["entities"] or item["relations"], f"{ident}/{name} maps nothing"
    assert kinds == {
        "market.eod_prices": ["eod_close"],
        "market.factor_returns": ["factor_return"],
        "market.macro_series": ["macro_value"],
        "market.ticks": ["mandate_mark", "trade_price"],
    }
    for ident, expected in WORLD["products"].items():
        if "series" in expected:
            assert kinds[ident] == [expected["series"]["kind"]]


@pytest.mark.parametrize("ident", sorted(WORLD["products"]))
def test_product_feeds_the_classes_of_the_demo_world(ident):
    """The "Feeds" column of docs/contracts/demo-world.md, section 6."""
    expected = WORLD["products"][ident]
    objects = PRODUCTS[ident]["mapping"]["objects"].values()
    classes = {entity["class"][4:] for item in objects for entity in item["entities"]}
    relations = {relation["relation"][4:] for item in objects for relation in item["relations"]}
    assert classes == set(expected.get("feeds", {}))
    assert set(expected.get("links", {})) <= relations


@pytest.mark.parametrize("ident", list(PRODUCTS))
def test_dpr13_product_feeds_the_core_graphs_it_names(ident):
    """Each core graph a product names holds a class or a relation the product maps, and the reverse."""
    item = PRODUCTS[ident]
    objects = item["mapping"]["objects"].values()
    classes = {dplib.term(entity["class"]) for obj in objects for entity in obj["entities"]}
    relations = {dplib.term(relation["relation"]) for obj in objects for relation in obj["relations"]}
    graph_of_relation = {relation: set(semlib.strings(TERMS, relation, IFP.coreGraph)) for relation in relations}
    for name in item["product"]["core_graphs"]:
        members = semlib.core_graph_classes(name)
        fed = (classes & (members["named"] | members["implied"])) or [
            relation for relation, graphs in graph_of_relation.items() if name in graphs
        ]
        assert fed, f"{ident} names the core graph {name} and maps nothing of it"
    named = set(item["product"]["core_graphs"])
    for cls in classes:
        homes = {
            name
            for name in semlib.CORE_GRAPHS
            if cls in semlib.core_graph_classes(name)["named"] | semlib.core_graph_classes(name)["implied"]
        }
        assert homes & named, f"{ident} maps {semlib.curie(cls)}, which is in {sorted(homes)}, and names {sorted(named)}"


def test_the_classes_the_demo_world_uses_are_all_fed():
    """Section 6, "Classes used": every one is written by some product."""
    terms = semlib.load_yaml(semlib.FIXTURES / "ontology" / "demo_world_terms.yaml")
    wanted = {name for names in terms["classes"].values() for name in names}
    fed = {
        entity["class"][4:]
        for item in PRODUCTS.values()
        for obj in item["mapping"]["objects"].values()
        for entity in obj["entities"]
    }
    assert wanted <= fed, sorted(wanted - fed)


@pytest.mark.skip(reason=NEEDS_COMPILER)
def test_dpr02_the_compiler_accepts_every_mapping():
    """DPR-02, "through the compiler": the compiler turns every mapping into an ingestion plan."""
