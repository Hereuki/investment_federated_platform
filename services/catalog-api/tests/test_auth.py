"""Who may call what (api/catalog-api.md, sections 2 and 4): CAT-11, CAT-12 and contract tests 15
to 18. A refusal carries the error body and nothing else; nothing is written."""

from __future__ import annotations

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import demo
from conftest import error_code

WRITES = [
    ("PUT", "/v1/owners", {"owners": []}),
    ("PUT", "/v1/glossary", {"terms": []}),
    ("PUT", "/v1/products/reference.issuers", {}),
    ("POST", "/v1/lineage", {}),
    ("POST", "/v1/products/reference.issuers/quality", {}),
    ("PUT", "/v1/products/reference.issuers/freshness", {}),
]
READS = ["/v1/products", "/v1/products/reference.issuers", "/v1/products/reference.issuers/lineage",
         "/v1/lineage/events", "/v1/glossary", "/v1/glossary/ifp:Issuer", "/v1/owners"]


def refused(answer, status: int, code: str) -> None:
    assert (answer.status_code, error_code(answer)) == (status, code), answer.text


@pytest.mark.parametrize("identity", ["agent-risk-m001", "agent-research-public", "portal", None])
def test_cat_11_contract_16_an_agent_the_portal_or_no_assertion_is_refused(loaded, parts, identity):
    _, _, store, _ = parts
    before = len(store.calls)
    for path in READS:
        answer = loaded.request(identity, "GET", path, session=loaded.token("eu-m001"))
        if identity is None:
            refused(answer, 401, "assertion_missing")
        else:
            refused(answer, 403, "caller_not_allowed")
    for method, path, body in WRITES:
        answer = loaded.request(identity, method, path, json=body)
        assert answer.status_code in (401, 403) and error_code(answer) in ("assertion_missing", "caller_not_allowed")
    stamps = loaded.request(identity, "GET", "/v1/source-stamps", params={"products": "reference.issuers"})
    assert stamps.status_code in (401, 403)
    assert len(store.calls) == before  # no route reached the store


def test_a_refused_assertion_is_audited_as_call_refused(loaded, parts):
    _, audit, _, _ = parts
    answer = loaded.request("agent-risk-m001", "GET", "/v1/products", session=loaded.token("eu-m001"))
    refused(answer, 403, "caller_not_allowed")
    (event,) = audit.of_type("call.refused")
    assert event["reason_code"] == "caller_not_allowed" and event["fields"]["caller"] == "agent-risk-m001"
    assert answer.json()["error"]["audit_ref"] == event["event_id"]


@pytest.mark.parametrize("identity", ["query-api", "ask-service", "systems-query", "oversight-service",
                                      "steward-query", "projection-builder", "tick-ingest"])
def test_cat_12_contract_18_a_write_from_a_service_that_may_not_write_is_refused(loaded, parts, identity):
    _, _, store, _ = parts
    before = len(store.calls)
    allowed = {"projection-builder": {"/v1/lineage"}, "tick-ingest": {"/v1/products/reference.issuers/freshness"}}
    for method, path, body in WRITES:
        if path in allowed.get(identity, ()):
            continue
        refused(loaded.request(identity, method, path, json=body), 403, "caller_not_allowed")
    assert len(store.calls) == before


@pytest.mark.parametrize("identity", ["ingest-batch", "projection-builder", "tick-ingest", "ask-service"])
def test_contract_18_a_read_route_by_a_writer_is_refused(loaded, identity):
    for path in READS:
        refused(loaded.request(identity, "GET", path, session=loaded.token("eu-public")), 403, "caller_not_allowed")


def test_the_source_stamps_are_for_the_builder_only(loaded):
    for identity in ("query-api", "ingest-batch", "oversight-service"):
        answer = loaded.request(identity, "GET", "/v1/source-stamps", params={"products": "reference.issuers"},
                                session=loaded.token("eu-public"))
        refused(answer, 403, "caller_not_allowed")


def test_contract_15_session_token_missing_expired_wrong_audience_other_cell(loaded, keys):
    refused(loaded.request("query-api", "GET", "/v1/products"), 401, "session_missing")
    expired = loaded.token("eu-m001", age=700)
    refused(loaded.request("query-api", "GET", "/v1/products", session=expired), 401, "session_expired")
    elsewhere = loaded.token("eu-m001", aud=["query-api", "llm-gateway", "ontop-slot", "audit-service"])
    refused(loaded.request("query-api", "GET", "/v1/products", session=elsewhere), 403, "session_wrong_audience")
    other_cell = loaded.token("us-m001", cell="us", key=Ed25519PrivateKey.generate(), holder="agent-risk-m001")
    refused(loaded.request("query-api", "GET", "/v1/products", session=other_cell), 403, "wrong_cell")


def test_a_session_token_signed_with_another_key_is_invalid(loaded):
    forged = loaded.token("eu-all", kind="steward", key=Ed25519PrivateKey.generate())
    refused(loaded.request("oversight-service", "GET", "/v1/products", session=forged), 401, "session_invalid")


def test_contract_17_oversight_service_with_an_agent_session(loaded):
    agent = loaded.token("eu-public", kind="agent", holder="agent-ops-public")
    refused(loaded.request("oversight-service", "GET", "/v1/products", session=agent), 403, "steward_session_required")
    refused(loaded.request("oversight-service", "GET", "/v1/glossary", session=agent), 403, "steward_session_required")
    steward = loaded.token("eu-public", kind="steward")
    assert loaded.request("oversight-service", "GET", "/v1/products", session=steward).status_code == 200


def test_systems_query_reads_with_a_system_session(loaded):
    system = loaded.token("eu-public", kind="system")
    answer = loaded.request("systems-query", "GET", "/v1/products", params={"limit": "200"}, session=system)
    assert answer.status_code == 200
    assert all(not item["walls"] for item in answer.json()["items"])


def test_writes_need_no_session(call):
    assert call.ingest("PUT", "/v1/owners", demo.owners_body()).status_code == 200


def test_an_assertion_for_another_path_is_refused(loaded, keys):
    token = keys.assertion("query-api", "GET", "/v1/owners")
    answer = loaded.client.get("/v1/products", headers={"X-IFP-Assertion": token,
                                                         "Authorization": "Bearer " + loaded.token("eu-public")})
    assert answer.status_code == 401 and error_code(answer) == "assertion_invalid"
