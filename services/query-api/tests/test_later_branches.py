"""Cases of docs/test-plans/query-api.md and api/query-api.md, section 14, that need a later
branch. Each is written against the contract and marked "expected to fail until <branch>";
strict, so that the branch that builds it sees the mark go."""

from __future__ import annotations

import pytest

from conftest import OTHER_BUILD_ID, a_build

until = lambda branch: pytest.mark.xfail(strict=True, reason=f"expected to fail until {branch}")  # noqa: E731


def code_of(response) -> str:
    return response.json()["error"]["code"]


@until("26 feat/access-query-api-mcp-and-platform-ops")
def test_qry_13_semantic_search_and_series_at_on_a_wrong_build_are_refused(instance):
    instance.registry.builds[("risk", "eu-m001", "latest")] = a_build(OTHER_BUILD_ID, scope="eu-m001")
    for operation, body in (("semantic_search", {"text": "Halcyon"}), ("series_at", {"series": "EOD-INS-GL-0001"})):
        response = instance.ask(operation, body)
        assert response.status_code == 409 and code_of(response) == "build_identity_mismatch"


@until("26 feat/access-query-api-mcp-and-platform-ops")
def test_qry_15_semantic_search_answers_a_search_envelope(instance):
    response = instance.ask("semantic_search", {"text": "pending deals in utilities", "limit": 3})
    assert response.status_code == 200 and response.json()["body"]["kind"] == "search"


@until("30 feat/stream-ticks-and-live-db")
def test_qry_16_latest_value_needs_the_latest_time_pair(instance):
    tp = {"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"}
    token, claims = instance.session(agent="trading", scope="eu-m001", holder="agent-trading-m001", tp=tp)
    response = instance.ask("latest_value", {"series": "TICK-INS-GL-0001"}, contract="trading", token=token,
                            claims=claims)
    assert response.status_code == 409 and code_of(response) == "live_needs_latest"


@until("30 feat/stream-ticks-and-live-db")
def test_qry_17_latest_value_is_read_under_row_level_security(instance):
    token, claims = instance.session(agent="trading", scope="eu-m001", holder="agent-trading-m001")
    response = instance.ask("latest_value", {"series": "MARK-PRT-EU-M002"}, contract="trading", token=token,
                            claims=claims)
    assert response.status_code == 200 and response.json()["body"]["facts"] == []


@until("26 feat/access-query-api-mcp-and-platform-ops")
def test_qry_18_19_the_mcp_tool_list_and_the_same_facts_over_mcp(instance):
    token, claims = instance.session()
    response = instance("agent-risk-m001", "POST", "/mcp/risk",
                        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, bearer=token)
    assert response.status_code == 200 and response.json()["result"]["tools"]


@until("32 feat/portal-history-and-reopen")
def test_qry_21_reopen_answer_by_the_owner(instance):
    token, claims = instance.session()
    response = instance("agent-risk-m001", "POST", "/v1/risk/reopen_answer", json={"ref": "x"}, bearer=token)
    assert response.status_code == 200


@until("27 feat/serving-builds-on-request")
def test_qry_22_case_23_request_build_queues_a_build(instance):
    token, claims = instance.session()
    response = instance("agent-risk-m001", "POST", "/v1/risk/request_build",
                        json={"as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"}, bearer=token)
    assert response.status_code == 202 and response.json()["status"] == "queued"


@until("26 feat/access-query-api-mcp-and-platform-ops")
def test_qry_28_case_22_catalog_lookup(instance):
    response = instance.ask("catalog_lookup", {"kind": "quality_below_target", "product": None, "term": None})
    assert response.status_code == 200 and response.json()["body"]["kind"] == "catalog"


@until("26 feat/access-query-api-mcp-and-platform-ops (and a compiler run with --translate)")
def test_qry_29_case_34_the_stored_sql_of_fund_holding_weight_exists():
    import json

    template = json.load(open("/app/generated/templates/risk/fund_holding_weight.json"))
    assert isinstance(template.get("translated_sql"), dict)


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
