"""oversight-service against stand-ins of every callee (level L1): the contract's cases
(api/oversight-service.md, section 10, "case n") and OVS-01 to OVS-16 as far as one service shows
them (docs/test-plans/oversight-service.md). The two-person cases run again on the stack with the
demo users (checks/stack_check.sh).
"""

from __future__ import annotations

import pytest

from conftest import error_code
from fakes import PUBLIC_EVENT, RESTRICTION_EVENT, SUBS, WALLED_EVENT, WALLED_PRODUCT

ENTITIES = [{"class": "ifp:Issuer", "id": "ISS-GL-0042"}, {"class": "ifp:Instrument", "id": "INS-GL-0042"}]
QUERY = "MATCH (f:Fund) RETURN f.id AS f, f.name AS n LIMIT 10"


def console(service, person="stella.steward", *, all_walls=False, approval_id=None, query=QUERY, **kw):
    return service.call("POST", "/v1/steward/console/queries", person, json={
        "operation": "cypher", "parameters": {"query": query, "limit": 200}, "all_walls": all_walls,
        "approval_id": approval_id}, **kw)


def ask_to_restrict(service, person="carl.compliance"):
    return service.call("POST", "/v1/oversight/restrictions", person,
                        json={"entities": ENTITIES, "reason_code": "inside_information"})


def decide(service, approval_id, person="cora.compliance", decision="approve"):
    return service.call("POST", f"/v1/oversight/approvals/{approval_id}/decision", person, json={"decision": decision})


def every_session_closed(service) -> bool:
    opened, closed = service.opened_and_closed()
    return opened == closed


# ------------------------------------------------------------------ case 1, OVS-06: a restriction with two people


def test_case1_ovs06_carl_asks_cora_approves_and_the_restriction_is_added(service):
    asked = ask_to_restrict(service)
    assert asked.status_code == 201, asked.text
    record = asked.json()
    assert record["status"] == "pending" and record["kind"] == "restriction_add"
    assert service.platform.approval_bodies[-1] == {"kind": "restriction_add", "target": {"entities": ENTITIES},
                                                    "reason_code": "inside_information"}
    assert service.platform.restrictions == {}  # asking changes nothing
    decided = decide(service, record["approval_id"])
    assert decided.status_code == 200, decided.text
    answer = decided.json()
    assert answer["execution"]["state"] == "done" and answer["execution"]["code"] is None
    assert answer["execution"]["restriction_id"] in service.platform.restrictions
    assert answer["execution"]["audit_ref"].startswith("evt_")
    assert answer["approval"]["status"] == "used"
    listed = service.call("GET", "/v1/oversight/restrictions", "carl.compliance").json()
    assert [item["restriction_id"] for item in listed["items"]] == [answer["execution"]["restriction_id"]]
    assert every_session_closed(service)


def test_case2_ovs07_carl_asks_and_approves_himself(service):
    record = ask_to_restrict(service).json()
    response = decide(service, record["approval_id"], "carl.compliance")
    assert (response.status_code, error_code(response)) == (403, "same_person")
    assert not any(host == "registry-api-eu" for host, _, _ in service.platform.calls)


def test_case3_a_rejection_changes_nothing(service):
    record = ask_to_restrict(service).json()
    answer = decide(service, record["approval_id"], decision="reject").json()
    assert answer["execution"] == {"state": "not_needed", "code": None, "restriction_id": None, "audit_ref": None}
    assert answer["approval"]["status"] == "rejected" and service.platform.restrictions == {}


def test_case4_ovs04_the_session_services_sign_in_refusal_is_passed_on(service):
    record = ask_to_restrict(service).json()
    service.platform._approval = lambda *a: __import__("fakes").error(403, "fresh_sign_in_required")
    response = decide(service, record["approval_id"])
    assert (response.status_code, error_code(response)) == (403, "fresh_sign_in_required")
    assert service.platform.restrictions == {}


@pytest.mark.parametrize("person,method,path,body", [
    ("stella.steward", "POST", "/v1/oversight/approvals/apr_" + "1" * 32 + "/decision", {"decision": "approve"}),
    ("stella.steward", "GET", "/v1/oversight/restrictions", None),
    ("stella.steward", "POST", "/v1/oversight/restrictions", {"entities": ENTITIES, "reason_code": "correction"}),
    ("stella.steward", "GET", f"/v1/oversight/audit/{PUBLIC_EVENT}", None),
    ("rob.risk", "GET", "/v1/steward/glossary", None),
    ("rob.risk", "GET", "/v1/steward/contracts", None),
    ("rob.risk", "GET", "/v1/oversight/approvals", None),
    ("rob.risk", "POST", "/v1/steward/console/queries", {}),
])
def test_case5_ovs03_roles_without_the_area_are_refused(service, person, method, path, body):
    response = service.call(method, path, person, json=body)
    assert (response.status_code, error_code(response)) == (403, "not_entitled")
    refused = [event for event in service.platform.events if event["event_type"] == "call.refused"]
    assert refused[-1]["reason_code"] == "not_entitled" and refused[-1]["fields"]["caller"] == "ask-service"
    assert service.platform.sessions == {}  # nothing was opened


def test_case6_ovs08_lifting_needs_two_people_as_well(service):
    added = decide(service, ask_to_restrict(service).json()["approval_id"]).json()
    restriction_id = added["execution"]["restriction_id"]
    asked = service.call("DELETE", f"/v1/oversight/restrictions/{restriction_id}?reason_code=correction",
                         "cora.compliance")
    assert asked.status_code == 201 and asked.json()["kind"] == "restriction_remove"
    assert asked.json()["target"] == {"restriction_id": restriction_id}
    assert service.platform.restrictions[restriction_id]["removed_at"] is None  # still in force
    same = decide(service, asked.json()["approval_id"], "cora.compliance")
    assert error_code(same) == "same_person"
    lifted = decide(service, asked.json()["approval_id"], "carl.compliance").json()
    assert lifted["execution"]["state"] == "done" and lifted["execution"]["restriction_id"] == restriction_id
    every = service.call("GET", "/v1/oversight/restrictions?state=all", "carl.compliance").json()
    assert every["items"][0]["removed_at"] is not None
    assert service.call("GET", "/v1/oversight/restrictions", "carl.compliance").json()["items"] == []


def test_lifting_needs_a_reason(service):
    response = service.call("DELETE", "/v1/oversight/restrictions/rst_" + "1" * 32, "cora.compliance")
    assert error_code(response) == "validation_failed"


def test_case7_execution_fails_when_the_registry_is_stopped(service):
    record = ask_to_restrict(service).json()
    service.platform.down.add("registry-api-eu")
    answer = decide(service, record["approval_id"]).json()
    assert answer["execution"]["state"] == "failed" and answer["execution"]["code"] == "registry_api_unavailable"
    assert answer["approval"]["status"] == "used" and service.platform.restrictions == {}
    tries = [call for call in service.platform.calls if call[0] == "registry-api-eu"]
    assert len(tries) == 3  # EXECUTE_ATTEMPTS
    service.platform.down.clear()
    again = decide(service, ask_to_restrict(service).json()["approval_id"]).json()
    assert again["execution"]["state"] == "done"  # a new request succeeds


def test_case7_a_refusal_of_the_registry_is_reported_with_its_code(service):
    record = ask_to_restrict(service).json()
    service.platform.registry_answer = (403, "approval_invalid")
    answer = decide(service, record["approval_id"]).json()
    assert answer["execution"] == {"state": "failed", "code": "approval_invalid", "restriction_id": None,
                                   "audit_ref": None}


def test_case8_the_registry_refuses_the_same_approval_token_twice(service):
    record = ask_to_restrict(service).json()
    decide(service, record["approval_id"])
    (apr,) = service.platform.used_approvals
    assert apr == record["approval_id"]
    # A second token for the same record is refused at session-service; a replayed token at the registry.
    again = service.call("POST", f"/v1/oversight/approvals/{record['approval_id']}/decision", "cora.compliance",
                         json={"decision": "approve"})
    assert error_code(again) == "approval_not_pending"


# ------------------------------------------------------------------ cases 10 to 13, OVS-01: all walls


def test_case10_ovs01_stella_asks_carl_approves_stella_reads_every_row(service):
    asked = service.call("POST", "/v1/oversight/approvals", "stella.steward",
                         json={"kind": "all_walls_session", "target": {}, "reason_code": "investigation"})
    assert asked.status_code == 201
    approval_id = asked.json()["approval_id"]
    decided = decide(service, approval_id, "carl.compliance").json()
    assert decided["execution"]["state"] == "not_needed" and decided["approval"]["status"] == "approved"
    response = console(service, all_walls=True, approval_id=approval_id)
    assert response.status_code == 200, response.text
    answer = response.json()
    assert answer["verified"] is True and answer["all_walls"] is True and answer["all_walls_basis"] == "approval"
    assert "WALLMARK-MEU002-portfolio" in str(answer["envelope"]["facts"])
    assert answer["session_id"] in service.platform.sessions and answer["audit_ref"] == answer["envelope"]["audit_ref"]
    assert every_session_closed(service)


def test_case11_all_walls_without_an_approval(service):
    response = console(service, all_walls=True)
    assert (response.status_code, error_code(response)) == (403, "all_walls_not_approved")
    assert service.platform.steward_bodies == []


def test_case12_a_compliance_officer_alone(service):
    answer = console(service, "carl.compliance", all_walls=True).json()
    assert answer["all_walls_basis"] == "compliance_role"


def test_case13_ovs13_a_console_query_behind_no_wall(service):
    answer = console(service).json()
    assert answer["all_walls"] is False and answer["all_walls_basis"] is None
    assert "WALLMARK" not in str(answer)
    assert service.platform.steward_bodies[-1] == {"query": QUERY, "all_walls": False, "limit": 200}


def test_case14_the_refusal_of_steward_query_is_passed_on_and_the_session_closed(service):
    service.platform.steward_refusal_code = (422, "query_not_allowed")
    response = console(service, query="CREATE (n:Fund {id: 'x'})")
    assert (response.status_code, error_code(response)) == (422, "query_not_allowed")
    assert every_session_closed(service)


@pytest.mark.parametrize("body", [
    {"operation": "update", "parameters": {"query": QUERY}, "all_walls": False, "approval_id": None},
    {"operation": "sparql", "parameters": {"query": QUERY}, "all_walls": False, "approval_id": None},
    {"operation": "cypher", "parameters": {"query": ""}, "all_walls": False, "approval_id": None},
    {"operation": "cypher", "parameters": {"query": QUERY, "limit": 0}, "all_walls": False, "approval_id": None},
    {"operation": "cypher", "parameters": {"query": QUERY}, "all_walls": False},
    {"operation": "cypher", "parameters": {"query": QUERY}, "all_walls": False, "approval_id": "x"},
])
def test_case14_a_console_body_of_another_shape(service, body):
    response = service.call("POST", "/v1/steward/console/queries", "stella.steward", json=body)
    assert (response.status_code, error_code(response)) == (422, "validation_failed")
    assert service.platform.sessions == {}


@pytest.mark.parametrize("mode", ["broken", "query-api"])
def test_case15_an_envelope_that_does_not_verify_is_not_returned(service, mode):
    service.platform.envelope_mode = mode
    response = console(service)
    assert (response.status_code, error_code(response)) == (422, "envelope_invalid")
    assert "Aurora" not in response.text and every_session_closed(service)


def test_case16_every_opened_session_is_closed_also_after_a_failure(service):
    console(service)
    service.platform.down.add("steward-query-eu")
    assert error_code(console(service)) == "steward_query_unavailable"
    service.call("GET", "/v1/steward/glossary")
    service.call("GET", f"/v1/oversight/audit/{PUBLIC_EVENT}", "carl.compliance")
    opened, closed = service.opened_and_closed()
    assert opened == closed == 4


def test_console_operations_are_a_fixed_list(service):
    answer = service.call("GET", "/v1/steward/console/operations").json()
    assert [item["operation"] for item in answer["items"]] == ["cypher"] and answer["next_cursor"] is None
    assert service.platform.calls == [call for call in service.platform.calls if call[2] == "/v1/keycloak/jwks"]


# ------------------------------------------------------------------ case 17, OVS-12: audit look-up


def test_case17_ovs12_audit_look_up(service):
    known = service.call("GET", f"/v1/oversight/audit/{PUBLIC_EVENT}", "carl.compliance")
    assert known.status_code == 200 and known.json()["event_id"] == PUBLIC_EVENT
    unknown = service.call("GET", "/v1/oversight/audit/evt_" + "9" * 32, "carl.compliance")
    assert (unknown.status_code, error_code(unknown)) == (404, "not_found")
    walled = service.call("GET", f"/v1/oversight/audit/{WALLED_EVENT}", "carl.compliance")
    assert error_code(walled) == "not_found"
    walled = service.call("GET", f"/v1/oversight/audit/{WALLED_EVENT}?all_walls=true", "carl.compliance")
    assert walled.status_code == 200 and walled.json()["wall_scope"] == "eu-m001"
    by_steward = service.call("GET", f"/v1/oversight/audit/{PUBLIC_EVENT}", "stella.steward")
    assert error_code(by_steward) == "not_entitled"
    assert error_code(service.call("GET", "/v1/oversight/audit/not-an-id", "carl.compliance")) == "validation_failed"
    restriction = service.call("GET", f"/v1/oversight/audit/{RESTRICTION_EVENT}", "carl.compliance").json()
    assert restriction["fields"] == {"entity_count": 2}


# ------------------------------------------------------------------ case 18, OVS-09: erasure


def test_case18_ovs09_an_erasure_with_two_people(service):
    subject = "person:" + SUBS["rob.risk"]
    asked = service.call("POST", "/v1/oversight/approvals", "carl.compliance",
                         json={"kind": "erasure", "target": {"subject_id": subject}, "reason_code": "data_subject_request"})
    answer = decide(service, asked.json()["approval_id"]).json()
    assert answer["execution"]["state"] == "done" and answer["execution"]["audit_ref"].startswith("evt_")
    assert service.platform.erased == [subject]
    erasure_session = [s for s in service.platform.sessions.values()]
    assert len(erasure_session) == 1 and erasure_session[0]["claims"]["all_walls"] is False
    assert erasure_session[0]["claims"]["sub"] == "person:" + SUBS["cora.compliance"]  # the approver's session
    assert every_session_closed(service)


def test_case18_an_erasure_fails_when_audit_service_is_stopped(service):
    asked = service.call("POST", "/v1/oversight/approvals", "carl.compliance",
                         json={"kind": "erasure", "target": {"subject_id": "person:x"}, "reason_code": "correction"})
    service.platform.unavailable.add("audit-service-eu")
    answer = decide(service, asked.json()["approval_id"]).json()
    assert answer["execution"] == {"state": "failed", "code": "audit_unavailable", "restriction_id": None,
                                   "audit_ref": None}


# ------------------------------------------------------------------ case 19, OVS-10, OVS-11: credentials


@pytest.mark.parametrize("caller", ["portal", "agent-risk-m001", "query-api", "steward-query", "wall-tests"])
def test_case19_ovs10_only_ask_service_may_call(service, caller):
    response = service.call("GET", "/v1/oversight/approvals", "carl.compliance", caller=caller)
    assert (response.status_code, error_code(response)) == (403, "caller_not_allowed")


def test_case19_no_keycloak_token(service):
    response = service.call("GET", "/v1/oversight/approvals", None)
    assert (response.status_code, error_code(response)) == (401, "unauthenticated")


def test_case19_a_token_of_the_other_cell(service):
    response = service.call("GET", "/v1/oversight/approvals", "carl.compliance", aud="ifp-platform-us",
                            azp="ifp-portal-us")
    assert (response.status_code, error_code(response)) == (401, "keycloak_wrong_audience")


def test_a_token_obtained_by_another_client(service):
    response = service.call("GET", "/v1/oversight/approvals", "carl.compliance", azp="ifp-portal-us")
    assert (response.status_code, error_code(response)) == (403, "keycloak_client_not_allowed")


def test_ovs11_the_acting_person_is_the_token_s_subject_never_a_body_field(service):
    # A body that names another person is passed to session-service as it is and refused there.
    response = service.call("POST", "/v1/oversight/approvals", "carl.compliance",
                            json={"kind": "erasure", "target": {"subject_id": "person:x"}, "reason_code": "correction",
                                  "requested_by": SUBS["cora.compliance"]})
    assert error_code(response) == "validation_failed"
    record = ask_to_restrict(service, "cora.compliance").json()
    # Carl cannot cancel Cora's request: the session service knows him by his own token.
    assert error_code(service.call("POST", f"/v1/oversight/approvals/{record['approval_id']}/cancel",
                                   "carl.compliance")) == "not_found"
    assert service.call("POST", f"/v1/oversight/approvals/{record['approval_id']}/cancel",
                        "cora.compliance").json()["status"] == "cancelled"


# ------------------------------------------------------------------ cases 20, 21: steward screens


def test_case20_glossary_is_the_catalogs_answer(service):
    answer = service.call("GET", "/v1/steward/glossary?q=issuer&limit=5").json()
    assert answer["items"][0]["term"] == "ifp:Issuer" and answer["query"] == {"q": "issuer", "limit": "5"}
    term = service.call("GET", "/v1/steward/glossary/ifp:Issuer")
    assert term.status_code == 200 and term.json()["term"] == "ifp:Issuer"
    assert error_code(service.call("GET", "/v1/steward/glossary?sql=1")) == "validation_failed"


def test_case20_a_walled_product_without_and_with_all_walls(service):
    assert error_code(service.call("GET", f"/v1/steward/data-products/{WALLED_PRODUCT}")) == "not_found"
    listed = service.call("GET", "/v1/steward/data-products").json()
    assert [item["product_id"] for item in listed["items"]] == ["reference.fund_holdings"]
    one = service.call("GET", f"/v1/steward/data-products/{WALLED_PRODUCT}?all_walls=true&depth=2",
                       "carl.compliance").json()
    assert one["product"]["product_id"] == WALLED_PRODUCT and one["lineage"]["depth"] == "2"


def test_case20_the_contracts_list_equals_the_images_files(service):
    import json
    import os

    answer = service.call("GET", "/v1/steward/contracts").json()
    names = sorted(name[:-5] for name in os.listdir("/app/generated/contracts"))
    assert [item["contract"] for item in answer["items"]] == names
    risk = next(item for item in answer["items"] if item["contract"] == "risk")
    document = json.load(open("/app/generated/contracts/risk.json"))
    assert risk["operations"] == [entry["name"] for entry in document["operations"]]
    assert risk["max_build_age_hours"] == document["guarantees"]["max_build_age_hours"]
    assert set(risk) == {"contract", "version", "caller", "agent", "display_name", "projection", "purpose",
                         "surface", "operations", "platform_operations", "max_build_age_hours"}
    assert service.call("GET", "/v1/steward/contracts/risk").json() == document
    assert error_code(service.call("GET", "/v1/steward/contracts/nothing")) == "not_found"
    assert service.platform.sessions == {}  # no call, no session


def test_case20_builds_without_all_walls_list_no_walled_build(service):
    answer = service.call("GET", "/v1/steward/builds").json()
    assert [item["wall_scope"] for item in answer["items"]] == ["eu-public"]
    assert service.platform.build_queries[-1] == {"status": ["live"], "wall_scope": ["eu-public"]}
    assert service.platform.sessions == {}
    every = service.call("GET", "/v1/steward/builds?all_walls=true&status=live&status=building",
                         "carl.compliance").json()
    assert len(every["items"]) == 2
    assert service.platform.build_queries[-1]["wall_scope"] == ["eu-all"]
    assert service.platform.build_queries[-1]["status"] == ["live", "building"]
    assert every_session_closed(service)


def test_case21_the_feedback_queue_has_no_text(service):
    answer = service.call("GET", "/v1/steward/feedback?from=2026-12-21T00:00:00Z").json()
    assert answer["items"] == [{"turn_id": "trn_" + "f" * 32, "rating": "down", "category": "stale", "incident": False,
                                "answer_ref": "evt_" + "5" * 32, "wall_scope": "eu-public",
                                "recorded_at": "2026-12-21T09:20:05Z", "audit_ref": PUBLIC_EVENT}]
    assert service.platform.audit_queries[-1] == {"from": "2026-12-21T00:00:00Z", "event_type": "feedback.recorded"}


# ------------------------------------------------------------------ case 22: session-service stopped


@pytest.mark.parametrize("method,path,person", [
    ("GET", "/v1/oversight/approvals", "carl.compliance"),
    ("GET", "/v1/steward/glossary", "stella.steward"),
])
def test_case22_session_service_stopped(service, method, path, person):
    service.call("GET", "/v1/steward/contracts")  # Keycloak's keys are fetched and kept
    service.platform.down.add("session-service-eu")
    response = service.call(method, path, person)
    assert (response.status_code, error_code(response)) == (503, "session_service_unavailable")
    assert service.call("GET", "/v1/steward/contracts").status_code == 200  # 5.3 needs no call


def test_case22_no_keys_cached_and_session_service_stopped(service):
    service.platform.down.add("session-service-eu")
    response = service.call("GET", "/v1/oversight/approvals", "carl.compliance")
    assert (response.status_code, error_code(response)) == (503, "identity_unavailable")


# ------------------------------------------------------------------ case 23: the barrier behind the gate


def test_case23_with_the_gate_off_the_callees_still_refuse_a_data_steward(gate_off_service):
    service = gate_off_service
    listed = service.call("GET", "/v1/oversight/restrictions", "stella.steward")
    assert (listed.status_code, error_code(listed)) == (403, "oversight_session_required")
    event = service.call("GET", f"/v1/oversight/audit/{RESTRICTION_EVENT}", "stella.steward")
    assert (event.status_code, error_code(event)) == (403, "oversight_session_required")
    assert "ISS-GL-0042" not in listed.text + event.text


# ------------------------------------------------------------------ approvals passed on, health, events


def test_approvals_are_passed_on_with_their_query(service):
    ask_to_restrict(service)
    listed = service.call("GET", "/v1/oversight/approvals?status=pending&limit=5", "cora.compliance")
    assert listed.status_code == 200 and len(listed.json()["items"]) == 1
    mine = service.call("GET", "/v1/oversight/approvals", "stella.steward").json()
    assert mine["items"] == []  # a steward sees their own requests only (session-service decides)
    approval_id = listed.json()["items"][0]["approval_id"]
    one = service.call("GET", f"/v1/oversight/approvals/{approval_id}", "carl.compliance")
    assert one.json()["approval_id"] == approval_id
    assert error_code(service.call("GET", "/v1/oversight/approvals?order=1", "carl.compliance")) == "validation_failed"


def test_the_health_paths(service):
    assert service.client.get("/healthz").json()["service"] == "oversight-service"
    ready = service.client.get("/readyz").json()
    assert set(ready["checks"]) == {"keys", "generated", "identity", "session_service", "registry", "audit"}


def test_release_loaded_is_written(service):
    import asyncio

    from app.api import record_release

    asyncio.run(record_release(service.rt))
    (event,) = [e for e in service.platform.events if e["event_type"] == "release.loaded"]
    assert set(event["fields"]) == {"release", "ontology_version", "compiler_version", "parts", "contract_versions"}


def test_it_writes_only_release_loaded_and_call_refused(service):
    decide(service, ask_to_restrict(service).json()["approval_id"])
    console(service)
    service.call("GET", "/v1/steward/glossary", "rob.risk")
    assert {event["event_type"] for event in service.platform.events} <= {"release.loaded", "call.refused"}


def test_no_log_line_holds_a_token_or_a_query(service, capsys):
    console(service)
    decide(service, ask_to_restrict(service).json()["approval_id"])
    text = capsys.readouterr()
    output = text.out + text.err
    assert "eyJ" not in output and "Aurora" not in output and "ISS-GL-0042" not in output
