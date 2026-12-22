"""Data products: the contract and the tags of every product.

Test cases DPR-01, DPR-03, DPR-04, DPR-05, DPR-13, DPR-17 and DPR-19 of
docs/test-plans/data-products.md. The formats are those of
docs/contracts/generated-layout.md, sections 3.2 and 3.4; the list of
products is the table of docs/contracts/demo-world.md, section 6.
"""

import copy
import decimal
import hashlib
import json
import re

import jsonschema
import pytest

import dplib
import semlib
from dplib import FIXTURES
from semlib import HERE

semlib.require_folder("data-products")

WORLD = dplib.world()
PRODUCTS = dplib.products()
SCHEMAS = semlib.load_yaml(HERE / "schemas" / "dataproducts.yaml")
ODCS_FILE = HERE / "schemas" / "odcs-json-schema-v3.2.0.json"
ODCS = json.loads(ODCS_FILE.read_text(encoding="ascii"))
# The file of the release tag v3.2.0 of the public repository (commit
# f0bdad95346905d500be5ef4b2c2d9b1d95223b7), written again as plain ASCII
# with an indent of two spaces. tests/semantics/README.md says how to renew it.
ODCS_SHA256 = "f16a70e21518250ace294bc964d4bd3f255cba8157b693d8657079684d9f7c0b"
BAD = semlib.load_yaml(FIXTURES / "bad_products.yaml")["cases"]
REGISTERED = {ident: item["product"] for ident, item in PRODUCTS.items()}

NEEDS_AGENT_CONTRACTS = "needs the agent contracts (agents/<agent>/contract.yaml): the folder agents/ is not there"
AGENTS_DIR = semlib.ROOT / "agents"
NEEDS_CATALOG = (
    "runs in the database tests of branch 12 (services/ingest/l2/tests/test_main.py, "
    "test_dpr16_every_product_is_registered_synthetic_and_each_build_sees_all_synthetic): it needs the "
    "products registered by ingest-batch in a running catalog-api, which this checker does not start"
)


def errors_of(schema: dict, document) -> list[str]:
    validator = jsonschema.Draft202012Validator(schema)
    return [
        f"{'/'.join(map(str, error.path))}: {error.message}"
        for error in sorted(validator.iter_errors(document), key=lambda error: list(map(str, error.path)))
    ]


def odcs_errors(document) -> list[str]:
    """The public ODCS schema says it is written for draft 2019-09."""
    validator = jsonschema.Draft201909Validator(ODCS)
    return [
        f"{'/'.join(map(str, error.path))}: {error.message}"
        for error in sorted(validator.iter_errors(document), key=lambda error: list(map(str, error.path)))
    ]


# --- The schemas themselves ---------------------------------------------------------


def test_the_schemas_are_valid_schemas():
    assert ODCS["$schema"] == "https://json-schema.org/draft/2019-09/schema"
    jsonschema.Draft201909Validator.check_schema(ODCS)
    for schema in SCHEMAS.values():
        jsonschema.Draft202012Validator.check_schema(schema)


def test_the_odcs_schema_is_the_schema_of_version_3_2_0():
    assert "v3.2.0" in ODCS["properties"]["apiVersion"]["enum"]
    assert ODCS["properties"]["apiVersion"]["default"] == "v3.2.0"


def test_the_odcs_schema_is_the_file_of_the_release_tag():
    """The file is pinned: a copy of another state of the public repository does not pass unseen."""
    raw = ODCS_FILE.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == ODCS_SHA256
    assert raw.decode("ascii") == json.dumps(ODCS, indent=2, ensure_ascii=True) + "\n", "ASCII, indent of two spaces"
    # The one place where the release tag and the later state of the repository differ.
    assert "oneOf" in ODCS["$defs"]["DataQualityOperators"]


# --- DPR-01: every contract is valid ODCS and has the project's fields ----------------


@pytest.mark.parametrize("ident", list(PRODUCTS))
def test_dpr01_contract_is_valid_odcs(ident):
    assert odcs_errors(PRODUCTS[ident]["contract"]) == []


@pytest.mark.parametrize("ident", list(PRODUCTS))
def test_dpr01_contract_has_the_fields_the_compiler_reads(ident):
    assert errors_of(SCHEMAS["contract"], PRODUCTS[ident]["contract"]) == []


@pytest.mark.parametrize("ident", list(PRODUCTS))
def test_dpr01_product_file_has_the_contract_form(ident):
    assert errors_of(SCHEMAS["product"], PRODUCTS[ident]["product"]) == []


@pytest.mark.parametrize("ident", list(PRODUCTS))
def test_dpr01_wall_rule_residency_owner_and_synthetic_flag_are_present(ident):
    document = PRODUCTS[ident]["product"]
    assert dplib.product_problems(document, REGISTERED) == []
    assert document["synthetic"] is True, "all data of the demo is synthetic"


@pytest.mark.parametrize(
    "key", ["apiVersion", "kind", "id", "version"], ids=lambda key: f"without-{key}"
)
def test_dpr01_the_odcs_check_finds_a_missing_field(key):
    """The same contract with one required field removed is reported: the check is not empty."""
    document = copy.deepcopy(PRODUCTS["internal.holdings"]["contract"])
    del document[key]
    assert any(key in error for error in odcs_errors(document))


def test_dpr01_the_odcs_check_finds_a_wrong_value():
    document = copy.deepcopy(PRODUCTS["internal.holdings"]["contract"])
    document["schema"][0]["properties"][0]["logicalType"] = "decimal128"
    assert odcs_errors(document)
    document = copy.deepcopy(PRODUCTS["internal.holdings"]["contract"])
    document["apiVersion"] = "v9.9.9"
    assert odcs_errors(document)


@pytest.mark.parametrize("ident", list(PRODUCTS))
def test_dpr01_the_three_files_name_the_same_product(ident):
    item = PRODUCTS[ident]
    contract, mapping, product = item["contract"], item["mapping"], item["product"]
    assert contract["id"] == contract["dataProduct"] == mapping["product"] == product["product"] == ident
    assert contract["domain"] == product["family"] == item["family"]
    assert mapping["version"] == contract["version"], "the mapping is written for one version of the contract"
    assert sorted(mapping["objects"]) == sorted(dplib.objects(ident)), "one mapping object per schema object"


@pytest.mark.parametrize("ident", list(PRODUCTS))
def test_dpr01_schema_objects_are_well_formed(ident):
    stream = PRODUCTS[ident]["product"]["ingest"]["mode"] == "stream"
    names = list(dplib.objects(ident))
    assert len(names) == len(set(names))
    for name, schema_object in dplib.objects(ident).items():
        if not stream:
            assert schema_object["physicalName"] == f"{name}.jsonl", "the landing file is <object>.jsonl (section 3.6)"
        found = dplib.columns(ident, name)
        assert len(found) == len(set(found)), f"{name}: a column is listed twice"
        key = dplib.primary_key(ident, name)
        assert key, f"{name}: no primary key"
        positions = sorted(
            prop["primaryKeyPosition"] for prop in schema_object["properties"] if prop.get("primaryKey")
        )
        assert positions == list(range(1, len(key) + 1))
        for column_name in key:
            assert dplib.column(ident, name, column_name)["required"] is True


@pytest.mark.parametrize("ident", list(PRODUCTS))
def test_dpr01_tag_columns_exist_and_are_required(ident):
    """A wall or residency rule that reads a column needs that column in every schema object."""
    product = PRODUCTS[ident]["product"]
    needed = []
    if product["walls"]["kind"] in ("column", "rows"):
        needed.append(product["walls"]["column"])
    if product["residency"]["kind"] == "column":
        needed.append(product["residency"]["column"])
    for name in dplib.objects(ident):
        for column_name in needed:
            assert column_name in dplib.columns(ident, name), f"{name} has no column {column_name}"
            assert dplib.column(ident, name, column_name)["required"] is True
    if product["walls"]["kind"] == "rows":
        for name in dplib.objects(ident):
            assert dplib.column(ident, name, product["walls"]["column"])["logicalType"] == "array"


@pytest.mark.parametrize("case", BAD, ids=[case["case"] for case in BAD])
def test_dpr01_dpr03_dpr04_dpr05_a_bad_product_file_is_reported(case):
    """What the element must refuse, and the neighbours that must pass (fixtures/data-products/bad_products.yaml)."""
    document = copy.deepcopy(REGISTERED[case["base"]])
    for key in case.get("drop", []):
        del document[key]
    document.update(copy.deepcopy(case.get("set", {})))
    assert dplib.product_problems(document, REGISTERED) == sorted(case["expect"])
    structural = {"no_wall_rule", "no_residency", "no_owner", "no_synthetic_flag"}
    if structural & set(case["expect"]):
        assert errors_of(SCHEMAS["product"], document), "the schema of product.yaml lets this file through"


def test_the_bad_product_fixture_covers_every_code():
    codes = {code for case in BAD for code in case["expect"]}
    assert codes == {
        "no_wall_rule",
        "no_residency",
        "no_owner",
        "no_synthetic_flag",
        "derived_without_inputs",
        "unknown_input",
        "weaker_wall_rule",
        "missing_public_approval",
    }
    assert any(case["expect"] == [] for case in BAD)


# --- The table of the demo world ------------------------------------------------------


@pytest.mark.parametrize("ident", sorted(WORLD["products"]))
def test_product_carries_the_tags_of_the_demo_world(ident):
    """Residency, wall rule, core graphs, lineage and approval as the contract's table says."""
    expected = WORLD["products"][ident]
    product = PRODUCTS[ident]["product"]
    assert product["family"] == expected["family"]
    assert product["residency"] == expected["residency"]
    if expected["walls"]["kind"] == "rows":
        assert product["walls"]["kind"] == "rows"
    else:
        assert product["walls"] == expected["walls"]
    assert sorted(product["core_graphs"]) == sorted(expected["core_graphs"])
    assert product["lineage"]["inputs"] == expected.get("inputs", [])
    assert product["public_approved_by"] == expected.get("public_approved_by")
    assert product["records_availability"] is (ident not in WORLD["no_records_availability"])
    assert product["ingest"]["mode"] == ("stream" if expected.get("stream") else "batch")


def test_exactly_one_product_is_a_stream():
    streams = [ident for ident, item in PRODUCTS.items() if item["product"]["ingest"]["mode"] == "stream"]
    assert streams == ["market.ticks"]


# --- DPR-03, DPR-04, DPR-05 on the real products --------------------------------------


def test_dpr03_every_derived_product_declares_registered_inputs():
    derived = [ident for ident, item in PRODUCTS.items() if item["family"] == "derived"]
    assert derived == ["derived.factor_exposures"]
    for ident in derived:
        inputs = REGISTERED[ident]["lineage"]["inputs"]
        assert inputs, f"{ident} declares no input"
        assert set(inputs) <= set(REGISTERED), sorted(set(inputs) - set(REGISTERED))
        assert ident not in inputs
    for ident, document in REGISTERED.items():
        assert set(document["lineage"]["inputs"]) <= set(REGISTERED), ident


def test_dpr04_no_derived_product_is_weaker_than_its_inputs():
    for ident, document in REGISTERED.items():
        for name in document["lineage"]["inputs"]:
            assert dplib.covers(document["walls"], REGISTERED[name]["walls"]), f"{ident} is weaker than {name}"
    # The planted case: class 2, key mandate, over two walled inputs and two open ones.
    rule = REGISTERED["derived.factor_exposures"]["walls"]
    classes = {name: dplib.strength(REGISTERED[name]["walls"]) for name in REGISTERED["derived.factor_exposures"]["lineage"]["inputs"]}
    assert dplib.strength(rule) == 2 and rule["wall_key"] == "mandate"
    assert classes == {
        "internal.holdings": 2,
        "internal.mandates": 2,
        "reference.security_master": 0,
        "market.factor_returns": 0,
    }


def test_dpr04_the_strength_rule_is_the_rule_of_the_contract():
    """Every pair of rule classes, as section 3.4 lists them."""
    none = {"kind": "none"}
    const_a = {"kind": "constant", "walls": ["RL-EU-01"]}
    const_ab = {"kind": "constant", "walls": ["RL-EU-01", "M-EU-001"]}
    const_b = {"kind": "constant", "walls": ["M-EU-001"]}
    mandate = {"kind": "column", "column": "mandate_id", "wall_key": "mandate"}
    listed = {"kind": "column", "column": "restricted_list_id", "wall_key": "restricted_list"}
    per_row = {"kind": "rows", "column": "walls"}
    everything = [none, const_a, const_ab, const_b, mandate, listed, per_row]
    assert all(dplib.covers(rule, none) for rule in everything), "an input of class 0 allows any rule"
    assert [dplib.covers(rule, const_a) for rule in everything] == [False, True, True, False, True, True, True]
    assert [dplib.covers(rule, mandate) for rule in everything] == [False, False, False, False, True, False, True]
    assert [dplib.covers(rule, per_row) for rule in everything] == [False, False, False, False, False, False, True]


def test_dpr05_internal_products_behind_no_wall_name_an_approval():
    open_internal = [
        ident
        for ident, document in REGISTERED.items()
        if document["family"] == "internal" and document["walls"]["kind"] == "none"
    ]
    assert open_internal == ["internal.engagements"]
    for ident in open_internal:
        assert REGISTERED[ident]["public_approved_by"] == "compliance-demo-approval-0003"
    for ident, document in REGISTERED.items():
        if ident not in open_internal:
            assert document["public_approved_by"] is None, f"{ident} needs no approval and must not claim one"


# --- DPR-13: families and core graphs -------------------------------------------------


def test_dpr13_all_five_families_are_used():
    assert {item["family"] for item in PRODUCTS.values()} == set(dplib.FAMILIES)


def test_dpr13_every_product_feeds_a_core_graph_or_the_series_store():
    for ident, item in PRODUCTS.items():
        has_series = any(obj["series"] for obj in item["mapping"]["objects"].values())
        assert item["product"]["core_graphs"] or has_series, f"{ident} feeds nothing"
        if not item["product"]["core_graphs"]:
            assert item["family"] == "market", f"{ident}: only market series feed no core graph"


def test_dpr13_all_eight_core_graphs_are_fed():
    fed = {name for item in PRODUCTS.values() for name in item["product"]["core_graphs"]}
    assert fed == set(semlib.CORE_GRAPHS)


# --- DPR-17: freshness and quality targets --------------------------------------------


@pytest.mark.parametrize("ident", list(PRODUCTS))
def test_dpr17_freshness_and_quality_targets_are_present(ident):
    item = PRODUCTS[ident]
    target = item["product"]["freshness_target_seconds"]
    assert isinstance(target, int) and target > 0
    frequency = dplib.sla_seconds(item["contract"], "frequency")
    latency = dplib.sla_seconds(item["contract"], "latency")
    assert frequency is not None and latency is not None
    if item["product"]["ingest"]["mode"] == "batch":
        assert frequency == target, "the freshness target is the promised frequency of the contract"
    else:
        # A stream delivers all the time. Its target says how old the latest value may be.
        assert latency == target, "the freshness target of a stream is the promised latency of the contract"
        assert frequency < target, "a stream delivers more often than its latest value may be old"
        assert WORLD["ticks"]["per_second"] >= 1 and frequency == 1, (
            "several messages per second: one second is the shortest frequency in whole seconds"
        )
    assert item["product"]["quality_target"] == WORLD["quality_case"]["target"]
    for schema_object in item["contract"]["schema"]:
        assert schema_object["quality"], "every schema object states at least one quality rule"


def test_dpr17_the_quality_check_of_the_planted_case_is_stated():
    """alternative.esg_scores states the check not_future on assessed_on, counted for the score only."""
    case = WORLD["quality_case"]
    prop = dplib.column(case["product"], "assessments", "assessed_on")
    rules = prop.get("quality") or []
    assert [rule.get("implementation") for rule in rules] == [case["check"]]
    assert rules[0]["severity"] == "score", "a failed score check never rejects a row"
    others = [
        (ident, name, prop["name"])
        for ident in PRODUCTS
        for name, schema_object in dplib.objects(ident).items()
        for prop in schema_object["properties"]
        if any(rule.get("implementation") == "not_future" for rule in prop.get("quality") or [])
    ]
    assert others == [(case["product"], "assessments", "assessed_on")]


def _agent_documents() -> dict[str, dict]:
    """agent -> its contract.yaml and projection.yaml, for every agent folder that has both."""
    out = {}
    if AGENTS_DIR.is_dir():
        for folder in sorted(AGENTS_DIR.iterdir()):
            if (folder / "contract.yaml").is_file() and (folder / "projection.yaml").is_file():
                out[folder.name] = {
                    "contract": semlib.load_yaml(folder / "contract.yaml"),
                    "projection": semlib.load_yaml(folder / "projection.yaml"),
                }
    return out


def _reads(item: dict, contract: dict, projection: dict) -> bool:
    """An agent contract reads a product when a build or a call of the agent can hold a row of it.

    A batch product: the contract has a class or a relation the mapping
    writes, or the projection holds a series kind the mapping writes. A
    stream product is in no build; its values are read with latest_value.
    """
    objects = list(item["mapping"]["objects"].values())
    kinds = {series["kind"] for mapping_object in objects for series in mapping_object["series"]}
    if item["product"]["ingest"]["mode"] == "stream":
        return bool(kinds) and "latest_value" in contract["platform_operations"]
    classes = {entity["class"] for mapping_object in objects for entity in mapping_object["entities"]}
    relations = {relation["relation"] for mapping_object in objects for relation in mapping_object["relations"]}
    return bool(
        classes & set(contract["terms"]["classes"])
        or relations & set(contract["terms"]["relations"])
        or kinds & {series["kind"] for series in projection["series"]}
    )


def _guarantee_problems(ident: str, item: dict, documents: dict[str, dict]) -> list[str]:
    """What keeps the targets of a product from being used by the guarantee of an agent contract."""
    readers = {
        agent: found["contract"]
        for agent, found in documents.items()
        if _reads(item, found["contract"], found["projection"])
    }
    if not readers:
        return [f"{ident}: no agent contract reads this product, so no guarantee uses its targets"]
    out = []
    target = decimal.Decimal(item["product"]["quality_target"])
    for agent, contract in readers.items():
        guarantees = contract.get("guarantees") or {}
        floor, age = guarantees.get("min_quality_score"), guarantees.get("max_build_age_hours")
        if not isinstance(floor, str) or not isinstance(age, int) or isinstance(age, bool) or age <= 0:
            out.append(f"{ident}: the contract of {agent} reads it and states no whole guarantee")
        elif not 0 < decimal.Decimal(floor) <= target:
            out.append(
                f"{ident}: the floor {floor} of the contract of {agent} is not between 0 and the quality target "
                f"{target} of the product: a product that meets its target would still be shown as below the floor"
            )
    return out


@pytest.mark.parametrize("ident", list(PRODUCTS))
def test_dpr17_targets_are_used_by_an_agent_contract(ident):
    """Second half of DPR-17: at least one agent contract's guarantee uses these targets.

    "Used" is read as: at least one agent contract reads the product, and
    every contract that reads it states both guarantees
    (generated-layout.md, 4.2). The quality target of the product is held
    against min_quality_score: a source below that floor is flagged in every
    fact's provenance, so the floor may not be above the target. The
    freshness target is carried into the stamp "freshness_ok" of each fact;
    the contract adds the largest age of a build, max_build_age_hours.
    """
    documents = _agent_documents()
    if not documents:
        pytest.skip(NEEDS_AGENT_CONTRACTS)
    problems = _guarantee_problems(ident, PRODUCTS[ident], documents)
    assert not problems, "\n".join(problems)


def test_dpr17_a_product_without_a_reader_or_under_a_higher_floor_is_found():
    """The check of the second half of DPR-17 finds the three mistakes it is meant to find."""
    documents = _agent_documents()
    if not documents:
        pytest.skip(NEEDS_AGENT_CONTRACTS)
    ident = "alternative.esg_scores"
    item = PRODUCTS[ident]
    assert not _guarantee_problems(ident, item, documents)

    # No contract has a term of the mapping: nobody reads the product.
    unread = copy.deepcopy(item)
    for mapping_object in unread["mapping"]["objects"].values():
        for entity in mapping_object["entities"]:
            entity["class"] = "ifp:NoSuchClass"
        for relation in mapping_object["relations"]:
            relation["relation"] = "ifp:noSuchRelation"
    assert any("no agent contract reads" in problem for problem in _guarantee_problems(ident, unread, documents))

    # The floor of a reading contract is above the target of the product.
    higher = copy.deepcopy(documents)
    for found in higher.values():
        found["contract"]["guarantees"]["min_quality_score"] = "0.990"
    assert any("floor 0.990" in problem for problem in _guarantee_problems(ident, item, higher))

    # A reading contract without its guarantees.
    without = copy.deepcopy(documents)
    for found in without.values():
        del found["contract"]["guarantees"]
    assert any("no whole guarantee" in problem for problem in _guarantee_problems(ident, item, without))

    # A stream product is read through latest_value only.
    stream = next(name for name, found in PRODUCTS.items() if found["product"]["ingest"]["mode"] == "stream")
    assert not _guarantee_problems(stream, PRODUCTS[stream], documents)
    no_live = copy.deepcopy(documents)
    for found in no_live.values():
        found["contract"]["platform_operations"] = [
            operation for operation in found["contract"]["platform_operations"] if operation != "latest_value"
        ]
    problems = _guarantee_problems(stream, PRODUCTS[stream], no_live)
    assert any("no agent contract reads" in problem for problem in problems)


# --- DPR-19: the owner is a team --------------------------------------------------------


@pytest.mark.parametrize("ident", list(PRODUCTS))
def test_dpr19_owner_is_a_team_not_a_person(ident):
    item = PRODUCTS[ident]
    owner = item["product"]["owner"]
    assert re.fullmatch(r"[a-z]+(-[a-z]+)*-data", owner), owner
    assert dplib.custom_property(item["contract"], "ifpOwner") == owner
    family_owner = {
        "market": "market-data",
        "reference": "reference-data",
        "alternative": "alternative-data",
        "internal": "internal-data",
        "derived": "risk-data",
    }
    assert owner == family_owner[item["family"]]
    text = json.dumps(item["contract"]) + json.dumps(item["product"])
    assert "@" not in text, "no person and no mailbox is named"


# --- DPR-16: registration in the catalog --------------------------------------------------


@pytest.mark.skip(reason=NEEDS_CATALOG)
def test_dpr16_every_product_is_registered_synthetic_in_the_catalog():
    """DPR-16: register all products; ask "all synthetic?" for each demo build's sources."""
