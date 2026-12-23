"""Cases of docs/test-plans/query-api.md and api/query-api.md, section 14, that need a later
branch. Each is written against the contract and marked "expected to fail until <branch>";
strict, so that the branch that builds it sees the mark go."""

from __future__ import annotations

import pytest

until = lambda branch: pytest.mark.xfail(strict=True, reason=f"expected to fail until {branch}")  # noqa: E731


def code_of(response) -> str:
    return response.json()["error"]["code"]


@until("32 feat/portal-history-and-reopen")
def test_qry_21_reopen_answer_by_the_owner(instance):
    token, claims = instance.session()
    response = instance("agent-risk-m001", "POST", "/v1/risk/reopen_answer", json={"ref": "x"}, bearer=token)
    assert response.status_code == 200


@until("34 feat/xregion-broker")
def test_case_32_other_region_answers_a_home_envelope(instance):
    token, claims = instance.session()
    response = instance("agent-risk-m001", "POST", "/v1/risk/holding_totals/other-region", json={}, bearer=token)
    assert response.status_code == 200 and response.json()["body"]["origin"] is not None


@until("33 feat/systems-door")
def test_qry_25_case_27_the_systems_instance_serves_its_contract(start):
    client = start("systems")
    assert client.get("/v1/keys/envelope").status_code != 501


@until("31 feat/steward-route-and-oversight")
def test_qry_24_case_28_31_the_steward_instance(start):
    client = start("steward")
    assert client.post("/v1/steward/sparql", json={}).status_code != 501


@until("34 feat/xregion-broker")
def test_case_29_the_xregion_instance(start):
    client = start("xregion")
    assert client.post("/v1/risk/holding_totals", json={}).status_code != 501
