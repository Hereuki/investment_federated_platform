"""Registration of data products (api/catalog-api.md, 5.1 and 5.2): CAT-01 (also at L2), CAT-02,
CAT-03 and contract tests 1 to 5."""

from __future__ import annotations

import copy

import pytest

import demo
from conftest import error_code


def body(pid: str) -> dict:
    return dict(demo.in_lineage_order())[pid]


def put(call, pid: str, payload: dict, identity: str = "ingest-batch"):
    return call.request(identity, "PUT", f"/v1/products/{pid}", json=payload)


def test_cat_01_contract_01_the_21_demo_products_in_lineage_order_twice(call, parts):
    """201 the first time, 200 the second; one row each; every part is stored."""
    _, _, store, _ = parts
    call.load_lists()
    order = demo.in_lineage_order()
    assert len(order) == 21
    for pid, payload in order:
        answer = put(call, pid, payload)
        assert answer.status_code == 201, (pid, answer.text)
        view = answer.json()
        for name in ("family", "name", "owner", "contract_version", "residency", "synthetic",
                     "records_availability", "wall_rule", "walls", "core_graphs", "lineage_inputs",
                     "public_approved_by"):
            assert view[name] == payload[name], (pid, name)
        assert view["product_id"] == pid and view["quality"] is None and view["freshness"] is None
    before = copy.deepcopy(store.product_rows)
    for pid, payload in order:
        assert put(call, pid, payload).status_code == 200
    assert store.product_rows == before and len(store.product_rows) == 21


def test_registering_with_a_changed_body_updates_the_one_row_and_keeps_registered_at(loaded, parts):
    _, _, store, _ = parts
    first = store.product_rows["reference.issuers"]["registered_at"]
    changed = body("reference.issuers")
    changed["name"] = "Issuers (renamed)"
    changed["freshness_target_seconds"] = 3600
    answer = put(loaded, "reference.issuers", changed)
    assert answer.status_code == 200 and answer.json()["name"] == "Issuers (renamed)"
    assert store.product_rows["reference.issuers"]["registered_at"] == first
    assert store.fresh_rows["reference.issuers"]["target_seconds"] == 3600


def test_the_response_has_the_fields_of_5_7(loaded):
    answer = put(loaded, "alternative.esg_scores", body("alternative.esg_scores"))
    assert set(answer.json()) == {
        "product_id", "family", "name", "owner", "owner_name", "contract_version", "residency", "synthetic",
        "records_availability", "wall_rule", "walls", "core_graphs", "lineage_inputs", "public_approved_by",
        "registered_at", "quality", "freshness"}
    assert answer.json()["owner_name"] == "Alternative data"


# ------------------------------------------------------------------ CAT-02: the shape


@pytest.mark.parametrize("missing", ["wall_rule", "residency", "contract", "owner", "walls",
                                     "freshness_target_seconds", "synthetic"])
def test_cat_02_a_registration_without_a_part_is_refused_and_the_part_is_named(call, missing):
    call.load_lists()
    payload = body("reference.issuers")
    del payload[missing]
    answer = put(call, "reference.issuers", payload)
    assert (answer.status_code, error_code(answer)) == (422, "validation_failed")
    assert missing in answer.json()["error"]["message"]


@pytest.mark.parametrize("breaking", [
    lambda c: c.pop("apiVersion"),
    lambda c: c.update(kind="NotAContract"),
    lambda c: c.update(status=17),
    lambda c: c.update(schema="not a list"),
    lambda c: c.pop("version"),
])
def test_cat_02_a_contract_that_breaks_the_odcs_schema_is_refused(call, breaking):
    call.load_lists()
    payload = body("reference.issuers")
    breaking(payload["contract"])
    answer = put(call, "reference.issuers", payload)
    assert (answer.status_code, error_code(answer)) == (422, "validation_failed")
    assert "contract" in answer.json()["error"]["message"]


@pytest.mark.parametrize("rule", [None, {}, {"kind": "default"}, {"kind": "column", "column": "mandate_id"},
                                  {"kind": "constant", "walls": []}, {"kind": "none", "column": "x"}])
def test_cat_02_a_wall_rule_that_is_not_one_of_the_four_forms_is_refused(call, rule):
    """There is no default rule: no wall rule is never "public"."""
    call.load_lists()
    payload = body("reference.issuers")
    payload["wall_rule"] = rule
    answer = put(call, "reference.issuers", payload)
    assert (answer.status_code, error_code(answer)) == (422, "validation_failed")
    assert "wall_rule" in answer.json()["error"]["message"]


@pytest.mark.parametrize("change,field", [
    (lambda b: b.update(residency="MARS"), "residency"),
    (lambda b: b.update(family="market"), "family"),
    (lambda b: b.update(walls=["M-EU-002", "M-EU-001"]), "walls"),   # not sorted
    (lambda b: b.update(walls=["M-EU-001"]), "walls"),               # a rule "none" with a wall
    (lambda b: b.update(contract_version="2.0.0"), "contract_version"),
    (lambda b: b["contract"].update(id="reference.funds"), "contract"),
    (lambda b: b.update(lineage_inputs=["reference.issuers"]), "lineage_inputs"),
    (lambda b: b.update(freshness_target_seconds=0), "freshness_target_seconds"),
    (lambda b: b.update(synthetic="yes"), "synthetic"),
    (lambda b: b.update(public_approved_by=""), "public_approved_by"),
])
def test_cat_02_contract_a_wrong_field_is_named(call, change, field):
    call.load_lists()
    payload = body("reference.issuers")
    change(payload)
    answer = put(call, "reference.issuers", payload)
    assert (answer.status_code, error_code(answer)) == (422, "validation_failed")
    assert field in answer.json()["error"]["message"]


def test_a_field_the_route_does_not_take_is_refused_without_naming_it(call):
    call.load_lists()
    payload = body("reference.issuers")
    payload["quality_target"] = "0.980"
    answer = put(call, "reference.issuers", payload)
    assert (answer.status_code, error_code(answer)) == (422, "validation_failed")
    assert "quality_target" not in answer.json()["error"]["message"]


def test_an_unknown_owner_is_refused(call):
    call.load_lists()
    payload = body("reference.issuers")
    payload["owner"] = "nobody-team"
    answer = put(call, "reference.issuers", payload)
    assert (answer.status_code, error_code(answer)) == (422, "validation_failed")
    assert "owner" in answer.json()["error"]["message"]


def test_a_body_that_is_not_json_is_refused(call):
    call.load_lists()
    answer = call.request("ingest-batch", "PUT", "/v1/products/reference.issuers",
                          headers={"Content-Type": "application/json"}, json=None)
    assert (answer.status_code, error_code(answer)) == (422, "validation_failed")


# ------------------------------------------------------------------ the barriers of 5.2


def test_contract_02_a_derived_product_before_its_inputs(call, parts):
    _, _, store, _ = parts
    call.load_lists()
    answer = put(call, "derived.factor_exposures", body("derived.factor_exposures"))
    assert (answer.status_code, error_code(answer)) == (422, "lineage_input_unknown")
    assert store.product_rows == {}


def test_contract_03_a_derived_product_weaker_than_an_input(loaded, parts):
    _, _, store, _ = parts
    payload = body("derived.factor_exposures")
    payload["wall_rule"], payload["walls"] = {"kind": "none"}, []
    answer = put(loaded, "derived.factor_exposures", payload)
    assert (answer.status_code, error_code(answer)) == (422, "weaker_wall_rule")
    assert store.product_rows["derived.factor_exposures"]["wall_rule"]["kind"] == "column"  # unchanged


def test_a_derived_product_with_another_wall_key_than_its_input_is_weaker(loaded):
    payload = body("derived.factor_exposures")
    payload["wall_rule"] = {"kind": "column", "column": "restricted_list_id", "wall_key": "restricted_list"}
    payload["walls"] = ["RL-EU-01"]
    answer = put(loaded, "derived.factor_exposures", payload)
    assert (answer.status_code, error_code(answer)) == (422, "weaker_wall_rule")


def test_a_derived_product_with_a_stronger_rule_is_accepted(loaded):
    payload = body("derived.factor_exposures")
    payload["wall_rule"] = {"kind": "rows", "column": "walls"}
    payload["walls"] = ["M-EU-001", "M-EU-002", "RL-EU-01"]
    assert put(loaded, "derived.factor_exposures", payload).status_code == 200


def test_cat_03_contract_04_an_internal_product_behind_no_wall_needs_a_named_approval(call, parts):
    _, _, store, _ = parts
    call.load_lists()
    payload = body("internal.engagements")
    assert payload["wall_rule"] == {"kind": "none"} and payload["public_approved_by"]
    without = dict(payload, public_approved_by=None)
    answer = put(call, "internal.engagements", without)
    assert (answer.status_code, error_code(answer)) == (422, "public_approval_missing")
    assert "internal.engagements" not in store.product_rows
    answer = put(call, "internal.engagements", payload)
    assert answer.status_code == 201
    assert answer.json()["public_approved_by"] == "compliance-demo-approval-0003"
    assert store.product_rows["internal.engagements"]["public_approved_by"] == "compliance-demo-approval-0003"


def test_contract_05_a_product_resident_in_the_other_region(call):
    call.load_lists()
    payload = body("internal.holdings")
    payload["residency"] = "US"
    answer = put(call, "internal.holdings", payload)
    assert (answer.status_code, error_code(answer)) == (422, "wrong_residency")
    payload["residency"] = "GLOBAL"
    assert put(call, "internal.holdings", payload).status_code == 201


def test_the_checks_come_in_the_order_of_the_contract(call):
    """Unknown input before weaker rule before missing approval before residency."""
    call.load_lists()
    payload = body("internal.engagements")
    payload.update(public_approved_by=None, residency="US", lineage_inputs=["internal.holdings"])
    assert error_code(put(call, "internal.engagements", payload)) == "lineage_input_unknown"
    payload["lineage_inputs"] = []
    assert error_code(put(call, "internal.engagements", payload)) == "public_approval_missing"
    payload["public_approved_by"] = "x"
    assert error_code(put(call, "internal.engagements", payload)) == "wrong_residency"


# ------------------------------------------------------------------ 5.1 the lists


def test_owners_and_glossary_are_replaced_whole(call, parts):
    _, _, store, _ = parts
    answer = call.ingest("PUT", "/v1/owners", demo.owners_body())
    assert answer.json() == {"count": 11}
    answer = call.ingest("PUT", "/v1/glossary", demo.glossary_body())
    assert answer.json() == {"count": len(demo.glossary_body()["terms"])}
    smaller = {"terms": demo.glossary_body()["terms"][:3]}
    assert call.ingest("PUT", "/v1/glossary", smaller).json() == {"count": 3}
    assert len(store.term_rows) == 3


def test_an_owner_still_named_by_a_product_cannot_be_dropped(loaded, parts):
    _, _, store, _ = parts
    fewer = {"owners": [owner for owner in demo.owners_body()["owners"] if owner["owner"] != "internal-data"]}
    answer = loaded.ingest("PUT", "/v1/owners", fewer)
    assert (answer.status_code, error_code(answer)) == (409, "owner_in_use")
    assert "internal-data" in store.owner_rows
    unused = {"owners": [owner for owner in demo.owners_body()["owners"] if owner["owner"] != "ops-team"]}
    assert loaded.ingest("PUT", "/v1/owners", unused).json() == {"count": 10}


@pytest.mark.parametrize("payload", [
    {"owners": [{"owner": "x-team", "name": "X", "kind": "squad"}]},
    {"owners": [{"owner": "X Team", "name": "X", "kind": "platform"}]},
    {"owners": [{"owner": "x", "name": "X", "kind": "platform"}, {"owner": "x", "name": "Y", "kind": "platform"}]},
    {"owners": "x"},
    [],
])
def test_a_wrong_owner_list_is_refused(call, payload):
    answer = call.ingest("PUT", "/v1/owners", payload)
    assert (answer.status_code, error_code(answer)) == (422, "validation_failed")


@pytest.mark.parametrize("change", [
    lambda t: t.update(kind="verb"),
    lambda t: t.update(other_names="company"),
    lambda t: t.update(describes_person="no"),
    lambda t: t.pop("domain"),
    lambda t: t.update(term="Issuer"),
])
def test_a_wrong_glossary_term_is_refused(call, change):
    terms = demo.glossary_body()["terms"]
    change(terms[0])
    answer = call.ingest("PUT", "/v1/glossary", {"terms": terms})
    assert (answer.status_code, error_code(answer)) == (422, "validation_failed")


def test_a_term_that_is_not_a_class_has_no_fibo_link(call):
    terms = demo.glossary_body()["terms"]
    relation = next(term for term in terms if term["kind"] == "relation")
    relation["fibo_iri"] = "https://spec.edmcouncil.org/fibo/ontology/x"
    answer = call.ingest("PUT", "/v1/glossary", {"terms": terms})
    assert (answer.status_code, error_code(answer)) == (422, "validation_failed")
