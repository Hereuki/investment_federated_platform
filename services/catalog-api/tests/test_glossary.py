"""The glossary and the owners (api/catalog-api.md, 5.9 and 5.10): CAT-13 (also at L2) and
contract test 20."""

from __future__ import annotations

import pytest

import demo
from conftest import error_code


def test_cat_13_a_term_with_its_definition_domain_and_fibo_link(loaded):
    answer = loaded.read("/v1/glossary/ifp:Issuer", "eu-m001")
    assert answer.status_code == 200
    term = answer.json()
    expected = next(item for item in demo.glossary_body()["terms"] if item["term"] == "ifp:Issuer")
    assert term == expected
    assert term["kind"] == "class" and term["definition"] and term["domain"]
    assert term["fibo_iri"].startswith("https://spec.edmcouncil.org/fibo/")


def test_a_concept_with_a_slash_and_a_percent_encoded_term(loaded):
    concept = next(item for item in demo.glossary_body()["terms"] if "/" in item["term"])
    assert loaded.read(f"/v1/glossary/{concept['term']}", "eu-public").json() == concept
    encoded = concept["term"].replace(":", "%3A").replace("/", "%2F")
    assert loaded.read(f"/v1/glossary/{encoded}", "eu-public").json() == concept
    answer = loaded.read("/v1/glossary/ifp:Nothing", "eu-public")
    assert (answer.status_code, error_code(answer)) == (404, "not_found")


def test_contract_20_glossary_search_in_every_scope_and_the_person_marks(loaded):
    for scope, identity in (("eu-public", "query-api"), ("eu-m001", "query-api"), ("eu-m002", "query-api"),
                            ("eu-rl01", "query-api"), ("eu-all", "oversight-service"), ("eu-public", "systems-query")):
        claims = {"kind": "system"} if identity == "systems-query" else {}
        answer = loaded.read("/v1/glossary", scope, identity=identity, params={"q": "issuer", "limit": "200"},
                             **claims)
        assert answer.status_code == 200, (scope, identity)
        terms = [item["term"] for item in answer.json()["items"]]
        assert "ifp:Issuer" in terms, scope
    people = loaded.read("/v1/glossary", "eu-public", params={"q": "person", "limit": "200"}).json()["items"]
    marks = {item["term"]: item["describes_person"] for item in people}
    assert marks.get("ifp:Person") is True
    contact = loaded.read("/v1/glossary/ifp:ClientContact", "eu-public").json()
    assert contact["describes_person"] is True


def test_search_matches_other_names_case_insensitively(loaded):
    items = loaded.read("/v1/glossary", "eu-public", params={"q": "ISSUING COMPANY"}).json()["items"]
    assert "ifp:Issuer" in [item["term"] for item in items]


def test_filters_and_pages_of_the_glossary(loaded):
    classes = loaded.read("/v1/glossary", "eu-public", params={"kind": "class", "limit": "200"}).json()["items"]
    assert classes and all(item["kind"] == "class" for item in classes)
    risk = loaded.read("/v1/glossary", "eu-public", params={"domain": "risk", "limit": "200"}).json()["items"]
    assert risk and all(item["domain"] == "risk" for item in risk)
    seen, cursor = [], None
    while True:
        params = {"limit": "50", **({"cursor": cursor} if cursor else {})}
        answer = loaded.read("/v1/glossary", "eu-public", params=params).json()
        seen += [item["term"] for item in answer["items"]]
        cursor = answer["next_cursor"]
        if cursor is None:
            break
    assert seen == sorted(item["term"] for item in demo.glossary_body()["terms"])


@pytest.mark.parametrize("params", [{"kind": "noun"}, {"q": ""}, {"limit": "500"}, {"term": "x"}])
def test_wrong_glossary_questions(loaded, params):
    answer = loaded.read("/v1/glossary", "eu-public", params=params)
    assert (answer.status_code, error_code(answer)) == (422, "validation_failed")


def test_owners_list(loaded):
    answer = loaded.read("/v1/owners", "eu-public").json()
    assert answer["items"][0] == {"owner": "alternative-data", "name": "Alternative data", "kind": "data-domain"}
    assert [item["owner"] for item in answer["items"]] == sorted(o["owner"] for o in demo.owners_body()["owners"])
    assert answer["next_cursor"] is None
