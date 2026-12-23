"""Branch 26 (level L1): the MCP surface (api/query-api.md 5.2, 5.4), the platform operations
semantic_search, series_at and catalog_lookup (6.1, 6.2, 6.5) and the reserved fall-back
QUERY_ENGINE=translated_sql (decision D14). See TESTPLAN.md for the map to the test plan."""

from __future__ import annotations

import copy
import json
import os

import pytest

from ifp_common.envelope import verify_envelope

from conftest import BUILD_ID, CONTRACTS, MANIFEST, OTHER_BUILD_ID, a_build, literal

SLICE = {"portfolio": "PRT-EU-M001"}
PARITY_FREE = ("envelope_id", "issued_at", "audit_ref")


def error_of(response) -> dict:
    body = response.json()
    assert set(body) == {"error"} and set(body["error"]) == {"code", "message", "audit_ref"}, body
    return body["error"]


def code_of(response) -> str:
    return error_of(response)["code"]


def result_of(response) -> dict:
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/json")
    message = response.json()
    assert message["jsonrpc"] == "2.0" and "result" in message, message
    return message["result"]


def comparable(body: dict) -> dict:
    """An envelope body without what the parity rule lets differ (5.2): envelope_id, issued_at,
    audit_ref, the fact_id prefixes and operation.surface."""
    out = copy.deepcopy(body)
    for name in PARITY_FREE:
        out.pop(name)
    out["operation"].pop("surface")
    for fact in out["facts"]:
        fact["fact_id"] = fact["fact_id"].split(":", 1)[1]
    return out


# ------------------------------------------------------------------ MCP: tools/list (case 2, case 3, QRY-18)


def test_case_2_tools_list_is_the_generated_file_unchanged(instance):
    result = result_of(instance.mcp("tools/list"))
    generated = json.load(open("/app/generated/mcp/risk.tools.json"))
    assert result["tools"] == generated["tools"]
    assert instance.audit.events == []  # a tool list writes no audit pair (as the OpenAPI document)


@pytest.mark.parametrize("contract", sorted(c for c, d in CONTRACTS.items() if d["caller"]["kind"] == "agent"))
def test_qry_18_case_3_parity_tool_names_and_schemas_equal_the_rest_operations(instance, contract):
    """For every agent contract: the tools/list answer names exactly the REST operations of the
    OpenAPI document (an other-region tool for its other-region path), each with the same input
    schema."""
    agent = CONTRACTS[contract]["agent"]
    scope = {"research": "eu-public", "ops": "eu-public"}.get(agent, "eu-m001")
    slug = scope.split("-", 1)[1]
    token, claims = instance.session(agent=agent, scope=scope, holder=f"agent-{agent}-{slug}")
    tools = {t["name"]: t["inputSchema"] for t in result_of(instance.mcp(
        "tools/list", contract=contract, token=token, claims=claims))["tools"]}
    document = json.load(open(f"/app/generated/openapi/{contract}.openapi.json"))
    rest = {}
    for path, item in document["paths"].items():
        post = item["post"]
        name = post["operationId"]
        assert path in (f"/v1/{contract}/{name}", f"/v1/{contract}/{name.removesuffix('__other_region')}/other-region")
        rest[name] = post["requestBody"]["content"]["application/json"]["schema"]
    assert sorted(tools) == sorted(rest)
    for name, schema in rest.items():
        if "$ref" in schema:
            schema = document["components"]["schemas"][schema["$ref"].rsplit("/", 1)[1]]
        assert tools[name] == schema, name
    contract_doc = CONTRACTS[contract]
    expected = {op["name"] for op in contract_doc["operations"]} | set(contract_doc["platform_operations"])
    assert {n for n in tools if not n.endswith("__other_region")} == expected


def test_server_discover_names_the_server_and_tools_only(instance):
    result = result_of(instance.mcp("server/discover"))
    assert result["supportedVersions"] == ["2026-07-28"]
    assert set(result["capabilities"]) == {"tools"}
    assert result["_meta"]["io.modelcontextprotocol/serverInfo"]["name"] == "ifp-query-api"


@pytest.mark.parametrize("method", ["resources/list", "prompts/list", "ping", "anything/else"])
def test_any_other_method_is_json_rpc_method_not_found(instance, method):
    response = instance.mcp(method)
    assert response.json()["error"]["code"] == -32601
    assert instance.audit.events == []


# ------------------------------------------------------------------ MCP: tools/call (case 2, QRY-19)


def test_qry_19_case_2_the_same_operation_over_rest_and_mcp_gives_the_same_body(instance):
    token, claims = instance.session()
    rest = instance.ask(token=token, claims=claims).json()
    result = result_of(instance.call_tool("factor_exposure_changes", SLICE, token=token, claims=claims))
    assert result["isError"] is False
    envelope = result["structuredContent"]
    assert json.loads(result["content"][0]["text"]) == envelope and result["content"][0]["type"] == "text"
    body = verify_envelope(envelope, instance.keys.keyset(), signer="query-api", session_id=claims["sid"],
                           run_id=claims["run"])
    assert body["operation"]["surface"] == "mcp" and rest["body"]["operation"]["surface"] == "rest"
    assert comparable(body) == comparable(rest["body"])
    assert len(body["facts"]) == 8
    # its own audit pair, with the surface mcp; the policy was asked with surface mcp
    opened = instance.audit.of_type("query.opened")
    assert [e["fields"]["surface"] for e in opened] == ["rest", "mcp"]
    assert body["audit_ref"] == opened[1]["event_id"]
    assert opened[1]["payloads"] == [{"kind": "parameters", "subjects": [], "json": SLICE}]
    assert instance.audit.of_type("query.closed")[1]["pair_of"] == opened[1]["event_id"]


@pytest.mark.parametrize("operation,arguments", [
    ("semantic_search", {"text": "Halcyon Robotics", "limit": 2}),
    ("series_at", {"series": "EOD-INS-GL-0001", "limit": 2}),
    ("catalog_lookup", {"kind": "quality_below_target", "product": None, "term": None}),
])
def test_qry_19_platform_operations_give_the_same_body_on_both_surfaces(instance, operation, arguments):
    token, claims = instance.session()
    rest = instance.ask(operation, arguments, token=token, claims=claims)
    assert rest.status_code == 200, rest.text
    result = result_of(instance.call_tool(operation, arguments, token=token, claims=claims))
    assert result["isError"] is False
    one, other = comparable(rest.json()["body"]), comparable(result["structuredContent"]["body"])
    if operation == "catalog_lookup":  # the moment of a catalog answer is the moment it is made
        one.pop("time_pair"), other.pop("time_pair")
    assert one == other


def test_a_refusal_inside_tools_call_is_a_tool_result_with_the_rest_status(instance):
    token, claims = instance.session()
    result = result_of(instance.call_tool("factor_exposure_changes", {"portfolio": "PRT-EU-M001", "wall_scope": "x"},
                                          token=token, claims=claims))
    assert result["isError"] is True
    refusal = result["structuredContent"]
    assert refusal["status"] == 422 and refusal["error"]["code"] == "validation_failed"
    assert refusal["error"]["audit_ref"] == instance.audit.of_type("query.opened")[0]["event_id"]
    assert json.loads(result["content"][0]["text"]) == refusal
    assert instance.audit.of_type("query.closed")[0]["outcome"] == "refused"
    # the policy says no; the build is stale; the slot refuses: the codes of the REST surface
    instance.registry.builds[("risk", "eu-m001", "latest")] = a_build(published_at="2026-01-01T00:00:00Z")
    refusal = result_of(instance.call_tool("factor_exposure_changes", SLICE, token=token, claims=claims))
    assert refusal["structuredContent"]["status"] == 409
    assert refusal["structuredContent"]["error"]["code"] == "build_too_stale"


def test_case_9_an_unknown_tool_and_another_contracts_tool_are_404_tool_results(instance):
    token, claims = instance.session()
    for name in ("mandate_client", "no_such_tool", "issuer_peers"):
        result = result_of(instance.call_tool(name, {}, token=token, claims=claims))
        assert result["isError"] is True
        assert result["structuredContent"]["status"] == 404
        assert result["structuredContent"]["error"]["code"] == "not_found"
    assert [e["event_type"] for e in instance.audit.events] == ["call.refused"] * 3
    assert instance.audit.of_type("query.opened") == []


def test_case_9_the_tool_list_of_another_contract_is_404_at_the_http_level(instance):
    token, claims = instance.session()
    response = instance.mcp("tools/list", contract="client", token=token, claims=claims)
    assert response.status_code == 404 and code_of(response) == "not_found"


def test_the_other_region_tool_answers_as_its_rest_path_until_branch_34(instance):
    result = result_of(instance.call_tool("holding_totals__other_region", {}))
    assert result["isError"] is True and result["structuredContent"]["status"] == 501
    assert "34" in result["structuredContent"]["error"]["message"]


def test_latest_value_is_a_501_tool_result_until_branch_30(instance):
    token, claims = instance.session(agent="trading", scope="eu-m001", holder="agent-trading-m001")
    result = result_of(instance.call_tool("latest_value", {"series": "TICK-INS-GL-0001"}, contract="trading",
                                          token=token, claims=claims))
    assert result["isError"] is True and result["structuredContent"]["status"] == 501


# ------------------------------------------------------------------ MCP: credentials and headers (5.2)


def test_steps_1_to_4_refuse_at_the_http_level_with_the_bearer_challenge(instance):
    token, claims = instance.session()
    response = instance.mcp("tools/list", token="not-a-token", claims=claims)
    assert response.status_code == 401 and code_of(response) == "session_invalid"
    assert response.headers["WWW-Authenticate"] == (
        'Bearer resource_metadata="http://query-api-eu:8000/.well-known/oauth-protected-resource/mcp/risk"')
    instance.sessions.closed.add(claims["sid"])
    response = instance.call_tool("factor_exposure_changes", SLICE, token=token, claims=claims)
    assert response.status_code == 401 and code_of(response) == "session_closed"
    assert "WWW-Authenticate" in response.headers
    other, other_claims = instance.session()
    response = instance.mcp("tools/list", token=other, claims=other_claims, identity="agent-client-m001")
    assert response.status_code == 403 and code_of(response) == "session_holder_mismatch"
    # no assertion at all
    response = instance(None, "POST", "/mcp/risk", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                        bearer=other)
    assert response.status_code == 401 and code_of(response) == "assertion_missing"
    # ask-service may not use the MCP surface
    response = instance.mcp("tools/list", token=other, claims=other_claims, identity="ask-service")
    assert response.status_code == 403 and code_of(response) == "caller_not_allowed"


def test_an_mcp_method_header_that_differs_from_the_body_is_400(instance):
    response = instance.mcp("tools/list", headers={"Mcp-Method": "tools/call"})
    assert response.status_code == 400 and code_of(response) == "validation_failed"
    response = instance.mcp("tools/list", headers={"Mcp-Method": None})
    assert response.status_code == 400 and code_of(response) == "validation_failed"


def test_another_protocol_revision_is_refused(instance):
    response = instance.mcp("tools/list", headers={"MCP-Protocol-Version": "2025-06-18"})
    assert response.status_code == 400 and code_of(response) == "validation_failed"


def test_case_5_4_the_metadata_document_needs_the_assertion_only(instance):
    response = instance("agent-risk-m001", "GET", "/.well-known/oauth-protected-resource/mcp/risk")
    assert response.status_code == 200
    assert response.json() == {"resource": "http://query-api-eu:8000/mcp/risk", "authorization_servers": [],
                               "bearer_methods_supported": ["header"], "resource_name": "IFP query API - contract risk"}
    assert instance(None, "GET", "/.well-known/oauth-protected-resource/mcp/risk").status_code == 401
    assert instance("agent-risk-m001", "GET", "/.well-known/oauth-protected-resource/mcp/nope").status_code == 404


def test_a_float_argument_passes_through_no_binary_floating_point(instance):
    """MCP arguments are read from the body with decimals, as on REST: 1.5 is not an integer."""
    result = result_of(instance.call_tool("semantic_search", {"text": "x", "limit": 1.5}))
    assert result["isError"] is True and result["structuredContent"]["status"] == 422
    payload = instance.audit.of_type("query.opened")[0]["payloads"][0]
    assert payload["json"] == {"text": "x", "limit": "1.5"}


# ------------------------------------------------------------------ semantic_search (6.1)


def test_qry_15_semantic_search_answers_a_search_envelope_nearest_first(instance):
    token, claims = instance.session()
    response = instance.ask("semantic_search", {"text": "Halcyon Robotics", "limit": 3}, token=token, claims=claims)
    assert response.status_code == 200, response.text
    body = verify_envelope(response.json(), instance.keys.keyset(), signer="query-api", session_id=claims["sid"])
    assert body["kind"] == "search" and body["truncated"] is False
    assert body["operation"] == {"contract": "risk", "name": "semantic_search", "template_version": "platform",
                                 "surface": "rest"}
    assert body["build"]["build_id"] == BUILD_ID and body["build"]["manifest_ref"] == "sha256:" + MANIFEST
    assert [f["values"]["chunk_id"] for f in body["facts"]] == [
        "instrument_profile:instrument/INS-GL-0042", "holding_summary:holding/HLD-PRT-EU-M001-INS-GL-0042",
        "instrument_profile:instrument/INS-GL-0007"]
    first = body["facts"][0]
    assert first["statement"] == "Halcyon Robotics AG ordinary share, industrial robots, Germany."
    assert first["subject"] == {"class": "ifp:Instrument", "id": "INS-GL-0042", "label": "INS-GL-0042"}
    assert first["values"] == {"chunk_id": "instrument_profile:instrument/INS-GL-0042",
                               "profile": "instrument_profile", "similarity": "0.910",
                               "refs": "instrument/INS-GL-0042 issuer/ISS-GL-0042"}
    assert first["provenance"]["data_product"] == "reference.security_master"
    assert first["provenance"]["valid_to"] is None and first["provenance"]["valid_from"] == "2026-12-18"
    assert first["provenance"]["known_at"] == "2026-12-18T18:00:00Z"
    second = body["facts"][1]
    assert second["values"]["refs"] == ("holding/HLD-PRT-EU-M001-INS-GL-0042 instrument/INS-GL-0042 "
                                        "issuer/ISS-GL-0042 mandate/MND-EU-001 portfolio/PRT-EU-M001")
    # the text went to the embedding server, after query.opened and the policy decision
    assert instance.embedding.calls == [{"inputs": ["Halcyon Robotics"], "normalize": True, "truncate": True}]
    assert instance.audit.types() == ["query.opened", "query.closed"]
    closed = instance.audit.of_type("query.closed")[0]
    assert closed["fields"]["kind"] == "search" and closed["fields"]["template_version"] == "platform"
    assert closed["ids"]["build_id"] == BUILD_ID and closed["ids"]["decision_id"]
    # the identity probe ran (SQL form); the slot was not asked
    assert instance.build_db.reads == [BUILD_ID] and instance.slot.queries == []


def test_semantic_search_filters_by_profile_and_class(instance):
    response = instance.ask("semantic_search", {"text": "x", "profile": "instrument_profile",
                                                "subject_class": "ifp:Instrument"})
    facts = response.json()["body"]["facts"]
    assert [f["subject"]["id"] for f in facts] == ["INS-GL-0042", "INS-GL-0007"]
    assert instance.build_db.searches[0]["classes"] == ["Instrument", "ifp:Instrument", "instrument"]
    assert instance.build_db.searches[0]["profile"] == "instrument_profile"
    assert instance.build_db.searches[0]["limit"] == 5


def test_case_19_a_chunk_that_references_a_restricted_entity_is_removed_before_the_limit(instance):
    instance.registry.restricted = [{"class": "ifp:Issuer", "id": "ISS-GL-0042"},
                                    {"class": "ifp:Instrument", "id": "INS-GL-0042"}]
    instance.registry.notice = True
    response = instance.ask("semantic_search", {"text": "Halcyon Robotics", "limit": 2})
    body = response.json()["body"]
    assert [f["values"]["chunk_id"] for f in body["facts"]] == ["instrument_profile:instrument/INS-GL-0007",
                                                                "portfolio_summary:portfolio/PRT-EU-M001"]
    assert "ISS-GL-0042" not in json.dumps(body) and "Halcyon" not in json.dumps(body)
    assert body["withheld"] == {"items_outside_view": 117, "standing_restriction_notice": True}
    assert instance.build_db.searches[0]["restricted"] == ["INS-GL-0042", "ISS-GL-0042"]


def test_case_19_a_stored_search_fact_with_a_restricted_ref_is_listed_by_restriction_check(instance):
    token, claims = instance.session()
    envelope = instance.ask("semantic_search", {"text": "Halcyon"}, token=token, claims=claims).json()
    instance.registry.restricted = [{"class": "ifp:Instrument", "id": "INS-GL-0042"}]
    instance.registry.last_change = "2026-12-22T09:00:00Z"
    check, check_claims = instance.session(holder="agent-risk-m001")
    response = instance("ask-service", "POST", "/v1/_platform/restriction_check", json={"envelopes": [envelope]},
                        bearer=check)
    assert response.status_code == 200, response.text
    ids = response.json()["restricted_fact_ids"]
    by_chunk = {f["values"]["chunk_id"]: f["fact_id"] for f in envelope["body"]["facts"]}
    assert ids == [by_chunk["instrument_profile:instrument/INS-GL-0042"],
                   by_chunk["holding_summary:holding/HLD-PRT-EU-M001-INS-GL-0042"]]


def test_qry_13_semantic_search_and_series_at_on_a_wrong_build_are_refused_with_the_alarm(instance, capsys):
    instance.registry.builds[("risk", "eu-m001", "latest")] = a_build(OTHER_BUILD_ID, scope="eu-m001")
    for operation, body in (("semantic_search", {"text": "Halcyon"}), ("series_at", {"series": "EOD-INS-GL-0001"})):
        response = instance.ask(operation, body)
        assert response.status_code == 409 and code_of(response) == "build_identity_mismatch"
    out = capsys.readouterr().out
    assert out.count('"build_identity_alarm"') == 2
    closed = instance.audit.of_type("query.closed")
    assert [e["outcome"] for e in closed] == ["error", "error"]
    assert all(e["reason_code"] == "build_identity_mismatch" for e in closed)
    assert instance.build_db.searches == [] and instance.build_db.series_reads == []


def test_semantic_search_on_a_registry_pointer_of_another_scope_is_refused_before_the_policy(instance):
    instance.registry.builds[("risk", "eu-m001", "latest")] = a_build(OTHER_BUILD_ID, scope="eu-m002")
    response = instance.ask("semantic_search", {"text": "Halcyon"})
    assert response.status_code == 409 and code_of(response) == "build_identity_mismatch"
    assert instance.embedding.calls == []


@pytest.mark.parametrize("answers,status,code", [
    ([429, 429], 200, None),                 # case 6 of api/embedding.md: busy twice, then the vector
    ([429, 429, 429, 429], 503, "embedding_unavailable"),
    ([400], 503, "embedding_unavailable"),   # case 4b: a caller error, never retried
    ([413], 503, "embedding_unavailable"),
    ([422], 503, "embedding_unavailable"),
    (["short"], 503, "embedding_unavailable"),  # case 5: 383 numbers
    ([500], 503, "embedding_unavailable"),
])
def test_embedding_answers_and_failures(instance, capsys, answers, status, code):
    instance.embedding.answers = list(answers)
    response = instance.ask("semantic_search", {"text": "Halcyon Robotics"})
    assert response.status_code == status, response.text
    if code:
        assert code_of(response) == code
        assert instance.audit.of_type("query.closed")[0]["outcome"] == "error"
    out = capsys.readouterr().out
    if answers[0] in (400, 413, 422):
        assert len(instance.embedding.calls) == 1 and '"embedding_caller_error"' in out
    assert "Halcyon" not in out


def test_case_7_embedding_stopped_is_503_never_an_empty_result(instance):
    instance.embedding.down = True
    response = instance.ask("semantic_search", {"text": "Halcyon"})
    assert response.status_code == 503 and code_of(response) == "embedding_unavailable"


@pytest.mark.parametrize("body", [{"text": ""}, {"text": "x" * 501}, {"text": "x", "limit": 21},
                                  {"text": "x", "limit": 0}, {"text": "x", "profile": "nope"},
                                  {"text": "x", "subject_class": "ifp:Client"}, {"text": "x", "wall_scope": "eu-m002"}])
def test_semantic_search_parameters_outside_their_limits_are_422(instance, body):
    response = instance.ask("semantic_search", body)
    assert response.status_code == 422 and code_of(response) == "validation_failed"
    assert instance.embedding.calls == []


# ------------------------------------------------------------------ series_at (6.2)


def test_case_21_series_at_the_newest_close(instance):
    token, claims = instance.session()
    response = instance.ask("series_at", {"series": "EOD-INS-GL-0001", "limit": 1}, token=token, claims=claims)
    assert response.status_code == 200, response.text
    body = verify_envelope(response.json(), instance.keys.keyset(), signer="query-api", session_id=claims["sid"])
    assert body["kind"] == "series" and body["truncated"] is True
    assert body["operation"]["template_version"] == "platform"
    [fact] = body["facts"]
    assert fact["values"] == {"series": "EOD-INS-GL-0001", "ts": "2026-12-18T17:30:00Z", "value": "48.20",
                              "unit": "EUR", "kind": "eod_close"}
    assert fact["statement"] == "EOD-INS-GL-0001 was 48.20 EUR at 2026-12-18T17:30:00Z."
    assert fact["subject"] == {"class": "ifp:Instrument", "id": "INS-GL-0001", "label": "EOD-INS-GL-0001"}
    assert fact["provenance"]["valid_from"] == "2026-12-18" and fact["provenance"]["data_product"] == "market.eod_prices"
    assert instance.build_db.series_reads[0]["limit"] == 2  # limit + 1, for `truncated`


def test_series_at_within_dates_newest_first(instance):
    response = instance.ask("series_at", {"series": "EOD-INS-GL-0001", "from": "2026-12-16", "to": "2026-12-17"})
    body = response.json()["body"]
    assert [f["values"]["value"] for f in body["facts"]] == ["48.10", "47.95"] and body["truncated"] is False


def test_series_at_an_unknown_series_gives_no_facts(instance):
    response = instance.ask("series_at", {"series": "EOD-INS-GL-9999"})
    assert response.status_code == 200 and response.json()["body"]["facts"] == []


def test_series_at_the_subject_of_a_restricted_series_counts(instance):
    instance.registry.restricted = [{"class": "ifp:Instrument", "id": "INS-GL-0001"}]
    response = instance.ask("series_at", {"series": "EOD-INS-GL-0001"})
    assert response.status_code == 200 and response.json()["body"]["facts"] == []


@pytest.mark.parametrize("body", [{"series": "EOD INS"}, {"series": "x" * 65}, {"series": "E", "from": "2026-12-18",
                                                                                "to": "2026-12-17"},
                                  {"series": "E", "from": "18.12.2026"}, {"series": "E", "limit": 501}])
def test_series_at_parameters_outside_their_limits_are_422(instance, body):
    response = instance.ask("series_at", body)
    assert response.status_code == 422 and code_of(response) == "validation_failed"


def test_written_form_of_series_values():
    from app.shaping import series_decimal

    assert [series_decimal(v) for v in ("48.20000000", "0.12500000", "100", "-0.00000000", "7.1", "1234.56789")] == [
        "48.20", "0.125", "100.00", "0.00", "7.10", "1234.56789"]


# ------------------------------------------------------------------ catalog_lookup (6.5; QRY-28, case 22)


def test_case_22_quality_below_target(instance):
    token, claims = instance.session()
    response = instance.ask("catalog_lookup", {"kind": "quality_below_target", "product": None, "term": None},
                            token=token, claims=claims)
    assert response.status_code == 200, response.text
    body = verify_envelope(response.json(), instance.keys.keyset(), signer="query-api", session_id=claims["sid"])
    assert body["kind"] == "catalog" and body["build"] is None
    assert body["withheld"] == {"items_outside_view": 0, "standing_restriction_notice": False}
    assert body["time_pair"]["mode"] == "latest" and body["time_pair"]["as_of"] == body["time_pair"]["known_at"][:10]
    [fact] = body["facts"]  # internal.holdings is below target too, but behind walls this scope lacks
    assert fact["values"] == {"product": "alternative.esg_scores", "score": "0.950", "target": "0.980",
                              "measured_at": "2026-12-22T08:13:02Z"}
    assert fact["subject"]["class"] == "ifp:DataProduct" and fact["subject"]["id"] == "alternative.esg_scores"
    assert fact["provenance"] == {"data_product": "alternative.esg_scores", "owner": None, "valid_from": None,
                                  "valid_to": None, "known_at": None, "quality_score": None, "freshness_ok": False,
                                  "synthetic": True}
    closed = instance.audit.of_type("query.closed")[0]
    assert closed["fields"]["kind"] == "catalog" and closed["ids"].get("build_id") is None
    assert instance.registry.calls[-1]["path"] == "/v1/restrictions"  # step 14 without a build
    assert instance.catalog.calls[0]["params"]["below_quality_target"] == "true"


def test_qry_28_case_22_a_walled_product_is_absent_in_another_scope(instance):
    """{M-EU-001} cannot see internal.holdings, whose rows sit behind M-EU-001 and M-EU-002."""
    response = instance.ask("catalog_lookup", {"kind": "data_product", "product": "internal.holdings", "term": None})
    assert response.status_code == 200 and response.json()["body"]["facts"] == []
    token, claims = instance.session(agent="ops", scope="eu-public", holder="agent-ops-public")
    for kind in ("data_product", "quality", "freshness"):
        response = instance.ask("catalog_lookup", {"kind": kind, "product": "internal.holdings", "term": None},
                                contract="ops", token=token, claims=claims)
        assert response.status_code == 200 and response.json()["body"]["facts"] == []
    lineage = instance.ask("catalog_lookup", {"kind": "lineage", "product": "derived.factor_exposures", "term": None},
                           contract="ops", token=token, claims=claims).json()["body"]["facts"]
    assert "internal.holdings" not in json.dumps(lineage)
    assert [f["values"]["input"] for f in lineage] == ["internal.mandates", "market.factor_returns",
                                                       "reference.security_master"]


def test_catalog_lookup_kinds(instance):
    token, claims = instance.session(agent="ops", scope="eu-public", holder="agent-ops-public")

    def ask(kind, product=None, term=None):
        response = instance.ask("catalog_lookup", {"kind": kind, "product": product, "term": term}, contract="ops",
                                token=token, claims=claims)
        assert response.status_code == 200, response.text
        return response.json()["body"]["facts"]

    [product] = ask("data_product", "alternative.esg_scores")
    assert product["values"] == {"product": "alternative.esg_scores", "family": "alternative",
                                 "owner": "alternative-data", "residency": "GLOBAL", "synthetic": True,
                                 "contract_version": "1.0.0"}
    [fresh] = ask("freshness", "alternative.esg_scores")
    assert fresh["values"] == {"product": "alternative.esg_scores", "target_seconds": 604800,
                               "last_loaded_at": "2026-12-22T08:13:02Z", "freshness_ok": True}
    stale = ask("stale")
    assert [(f["values"]["product"], f["values"]["target_seconds"], f["values"]["freshness_ok"]) for f in stale] == [
        ("market.eod_prices", 86400, False), ("market.factor_returns", None, False)]
    assert stale[1]["statement"] == "market.factor_returns has not been loaded yet, so it is not fresh."
    [term] = ask("glossary_term", term="ifp:Issuer")
    assert term["values"]["definition"] == "An organisation that issues securities."
    assert term["values"]["fibo_iri"].startswith("https://spec.edmcouncil.org/fibo/")
    assert term["subject"] == {"class": "class", "id": "ifp:Issuer", "label": "Issuer"}
    assert ask("glossary_term", term="ifp:Nothing") == []
    assert ask("data_product", "no.such_product") == []


@pytest.mark.parametrize("body", [
    {"kind": "data_product"}, {"kind": "data_product", "product": None}, {"kind": "glossary_term", "product": "x"},
    {"kind": "glossary_term", "term": "ifp:Issuer", "product": "x"}, {"kind": "stale", "product": "x"},
    {"kind": "quality_below_target", "term": "ifp:Issuer"}, {"kind": "nope"}, {"kind": "data_product", "product": "a b"},
])
def test_catalog_lookup_parameters_that_do_not_fit_the_kind_are_422(instance, body):
    response = instance.ask("catalog_lookup", body)
    assert response.status_code == 422 and code_of(response) == "validation_failed"
    assert instance.catalog.calls == []


def test_catalog_down_is_503(instance):
    instance.catalog.down = True
    response = instance.ask("catalog_lookup", {"kind": "quality_below_target"})
    assert response.status_code == 503 and code_of(response) == "catalog_api_unavailable"
    instance.catalog.down, instance.catalog.status = False, 500
    response = instance.ask("catalog_lookup", {"kind": "quality_below_target"})
    assert response.status_code == 503 and code_of(response) == "catalog_api_unavailable"


def test_a_catalog_envelope_is_never_listed_by_restriction_check(instance):
    token, claims = instance.session()
    envelope = instance.ask("catalog_lookup", {"kind": "quality_below_target"}, token=token, claims=claims).json()
    instance.registry.restricted = [{"class": "ifp:DataProduct", "id": "alternative.esg_scores"}]
    check, _ = instance.session(holder="agent-risk-m001")
    response = instance("ask-service", "POST", "/v1/_platform/restriction_check", json={"envelopes": [envelope]},
                        bearer=check)
    assert response.status_code == 200 and response.json()["restricted_fact_ids"] == []


def test_logs_and_audit_fields_hold_no_search_text_or_catalog_value(instance, capsys):
    instance.ask("semantic_search", {"text": "Halcyon Robotics suppliers"})
    instance.ask("catalog_lookup", {"kind": "quality_below_target"})
    instance.call_tool("series_at", {"series": "EOD-INS-GL-0001"})
    out = capsys.readouterr().out
    for secret in ("Halcyon", "suppliers", "esg_scores", "0.950", "48.20", "EOD-INS-GL-0001"):
        assert secret not in out
    fields = json.dumps([event["fields"] for event in instance.audit.events])
    for secret in ("Halcyon", "esg_scores", "48.20", "EOD-INS-GL-0001"):
        assert secret not in fields


# ------------------------------------------------------------------ the reserved fall-back (D14; QRY-29, case 34)


def test_qry_29_case_34_every_graph_template_carries_its_stored_sql():
    templates = {}
    for contract in os.listdir("/app/generated/templates"):
        if contract == "_platform":
            continue
        for name in os.listdir(f"/app/generated/templates/{contract}"):
            templates[f"{contract}/{name[:-5]}"] = json.load(open(f"/app/generated/templates/{contract}/{name}"))
    fund = templates["risk/fund_holding_weight"]["translated_sql"]
    assert set(fund) >= {"sql", "parameters", "columns", "ontop_version"} and fund["ontop_version"] == "5.5.0"
    assert fund["columns"][:6] == ["holding", "fund", "fund_name", "instrument", "instrument_name", "weight_pct"]
    assert "_build_id" in fund["parameters"] and "fund" in fund["parameters"]
    import re

    numbers = [int(n) for n in re.findall(r"\$([0-9]+)", fund["sql"])]
    assert numbers == list(range(1, len(fund["parameters"]) + 1))  # each $n once, in order
    assert [name for name, t in templates.items() if t.get("kind") == "graph" and "translated_sql" not in t] == []


def test_case_34_translated_sql_gives_the_same_facts_as_ontop(instance, monkeypatch):
    """The engine switch in small: the same template, once through the slot and once as its
    stored SQL (the stand-in answers the rows the SQL's columns give, entity addresses as text).
    The facts are the same; a wrong build id bound gives no row. In full with the real database:
    L2 (l2/tests/test_stack.py, case 34)."""
    token, claims = instance.session()
    by_slot = instance.ask(token=token, claims=claims).json()["body"]
    template = instance.rt.generated.templates[("risk", "factor_exposure_changes")]
    rows = []
    for binding in instance.slot.bindings:
        rows.append({column: binding[column] for column in template["translated_sql"]["columns"] if column in binding})
    instance.build_db.translated_rows = rows
    monkeypatch.setitem(instance.rt.settings.__dict__, "query_engine", "translated_sql")
    queries_before = len(instance.slot.queries)
    by_sql = instance.ask(token=token, claims=claims).json()["body"]
    assert len(instance.slot.queries) == queries_before  # the slot was not asked, not even the ASK
    assert comparable(by_sql) == comparable(by_slot)
    bound = instance.build_db.translated[0]
    assert bound["params"][template["translated_sql"]["parameters"].index("portfolio")] == "PRT-EU-M001"
    assert bound["params"][template["translated_sql"]["parameters"].index("_build_id")] == BUILD_ID


def test_run_translated_types_an_entity_address_as_uri():
    """The stored SQL returns an entity's address as text; typed uri, its fact is the fact Ontop
    gives (the subject's id, not the address)."""
    import asyncio

    from app import clients

    class Cursor:
        async def fetchall(self):
            return [("https://ifp.example/id/holding/HLD-1", "4.50000000", None)]

    class Connection:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def execute(self, sql, params):
            self.sql, self.params = sql, params
            return Cursor()

    db = clients.BuildDb()

    async def connect(creds):
        return Connection()

    db._connect = connect
    rows = asyncio.run(db.run_translated({"build_id": BUILD_ID}, {"sql": "SELECT $1", "parameters": ["_build_id"],
                                                                  "columns": ["holding", "weight_pct", "x"]},
                                         {"_build_id": BUILD_ID}))
    assert rows == [{"holding": {"type": "uri", "value": "https://ifp.example/id/holding/HLD-1"},
                     "weight_pct": literal("4.50000000")}]
