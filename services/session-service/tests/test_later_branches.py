"""Cases whose paths come with later branches. Each test is written as the contract wants it and
is marked "expected to fail until <branch>" (strict: when the path is built the mark must go).

    SES-10 to SES-13, contract cases 17 to 24: steward sessions (5.4) and approvals (5.10),
        branch 31 feat/steward-route-and-oversight
    SES-14, SES-15, contract cases 14 and 15: system sessions (5.5), branch 33 feat/systems-door

Until then each of these paths checks the caller's assertion against its allow-list and then
answers 501 not_implemented.
"""

from __future__ import annotations

import pytest

from conftest import SUBS, decode, error_code

UNTIL_31 = pytest.mark.xfail(strict=True, reason="expected to fail until 31 feat/steward-route-and-oversight")
UNTIL_33 = pytest.mark.xfail(strict=True, reason="expected to fail until 33 feat/systems-door")


def approvals(call, person, method="POST", path="/v1/approvals", json=None, **token):
    return call("oversight-service", method, path, json=json, bearer=call.parts.realm.token(person, **token))


def request_restriction(call, person="carl.compliance", **token):
    return approvals(call, person, json={"kind": "restriction_add", "reason_code": "inside_information",
                                         "target": {"entities": [{"class": "ifp:Issuer", "id": "ISS-GL-0042"}]}},
                     **token)


def test_the_paths_of_later_branches_check_the_caller_and_answer_501(call):
    token = call.parts.realm.token("carl.compliance")
    assert error_code(call("oversight-service", "POST", "/v1/steward-sessions", json={}, bearer=token)) \
        == "not_implemented"
    assert error_code(call("sys-sample-dashboard", "POST", "/v1/system-sessions", json={})) == "not_implemented"
    assert error_code(call("oversight-service", "GET", "/v1/approvals", bearer=token)) == "not_implemented"
    assert error_code(call("ask-service", "POST", "/v1/steward-sessions", json={}, bearer=token)) \
        == "caller_not_allowed"
    assert error_code(call("ask-service", "POST", "/v1/system-sessions", json={})) == "caller_not_allowed"
    assert error_code(call("ask-service", "POST", "/v1/approvals", json={})) == "caller_not_allowed"


@UNTIL_31
def test_ses10_approval_with_requester_equal_to_approver(call, parts):
    record = request_restriction(call).json()
    response = approvals(call, "carl.compliance", path=f"/v1/approvals/{record['approval_id']}/decision",
                         json={"decision": "approve"})
    assert (response.status_code, error_code(response)) == (403, "same_person")
    assert parts.audit.of_type("approval.refused")


@UNTIL_31
def test_ses11_the_approvers_sign_in_is_too_old(call, parts):
    from ifp_common import clock

    record = request_restriction(call).json()
    old = int(clock.now().timestamp()) - 16 * 60
    response = approvals(call, "cora.compliance", path=f"/v1/approvals/{record['approval_id']}/decision",
                         json={"decision": "approve"}, auth_time=old)
    assert (response.status_code, error_code(response)) == (403, "fresh_sign_in_required")


@UNTIL_31
def test_ses12_an_approved_all_walls_steward_session(call, parts):
    record = approvals(call, "stella.steward", json={"kind": "all_walls_session", "target": {},
                                                     "reason_code": "investigation"}).json()
    decided = approvals(call, "carl.compliance", path=f"/v1/approvals/{record['approval_id']}/decision",
                        json={"decision": "approve"})
    assert decided.json()["status"] == "approved"
    response = approvals(call, "stella.steward", path="/v1/steward-sessions",
                         json={"all_walls": True, "approval_id": record["approval_id"]})
    assert response.status_code == 201
    raw = decode(response.json()["session_token"])[1]
    assert raw["flags"]["approval_id"] == record["approval_id"] and raw["flags"]["all_walls_basis"] == "approval"
    assert raw["wall_scope"] == "eu-all" and raw["exp"] <= raw["flags"]["all_walls_exp"]


@UNTIL_31
def test_ses13_a_steward_without_approval(call, parts):
    response = approvals(call, "stella.steward", path="/v1/steward-sessions",
                         json={"all_walls": True, "approval_id": None})
    assert (response.status_code, error_code(response)) == (403, "all_walls_not_approved")


@UNTIL_33
def test_ses14_a_registered_system_gets_a_no_wall_token(call, parts):
    token = parts.realm.token("nina.none", azp="sys-sample-dashboard", ifp_groups=..., auth_time=...,
                              ifp_system="sample-dashboard", sub="svc-sample-dashboard")
    response = call("sys-sample-dashboard", "POST", "/v1/system-sessions", json={}, bearer=token)
    assert response.status_code == 201
    raw = decode(response.json()["session_token"])[1]
    assert (raw["wall_scope"], raw["walls"], raw["holder"]) == ("eu-public", [], "sys-sample-dashboard")


@UNTIL_33
def test_ses15_a_system_asking_for_a_walled_scope(call, parts):
    token = parts.realm.token("nina.none", azp="sys-sample-dashboard", ifp_groups=..., auth_time=...,
                              ifp_system="sample-dashboard", sub="svc-sample-dashboard")
    # The request cannot name a scope (body {}): any other field is refused.
    response = call("sys-sample-dashboard", "POST", "/v1/system-sessions", json={"wall_scope": "eu-m001"},
                    bearer=token)
    assert error_code(response) == "validation_failed"
    response = call("ask-service", "POST", "/v1/system-sessions", json={}, bearer=token)
    assert error_code(response) == "system_key_mismatch"


@UNTIL_33
def test_case15_a_persons_token_for_a_system_session(call, parts):
    response = call("sys-sample-dashboard", "POST", "/v1/system-sessions", json={},
                    bearer=parts.realm.token("rob.risk"))
    assert error_code(response) == "keycloak_client_not_allowed"


@UNTIL_31
def test_case17_steward_session_not_all_walls(call, parts):
    response = approvals(call, "stella.steward", path="/v1/steward-sessions", json={"all_walls": False,
                                                                                   "approval_id": None})
    assert response.status_code == 201 and response.json()["session"]["wall_scope"] == "eu-public"
    response = approvals(call, "rob.risk", path="/v1/steward-sessions", json={"all_walls": False,
                                                                             "approval_id": None})
    assert error_code(response) == "not_entitled"


@UNTIL_31
def test_case18_compliance_officer_alone(call, parts):
    from ifp_common import clock

    now = int(clock.now().timestamp())
    response = approvals(call, "carl.compliance", path="/v1/steward-sessions",
                         json={"all_walls": True, "approval_id": None}, auth_time=now - 60)
    assert response.status_code == 201
    raw = decode(response.json()["session_token"])[1]
    assert raw["flags"]["all_walls_basis"] == "compliance_role" and raw["exp"] <= now - 60 + 1800
    response = approvals(call, "carl.compliance", path="/v1/steward-sessions",
                         json={"all_walls": True, "approval_id": None}, auth_time=now - 31 * 60)
    assert error_code(response) == "fresh_sign_in_required"


@UNTIL_31
def test_case21_carl_requests_cora_approves(call, parts):
    record = request_restriction(call).json()
    response = approvals(call, "cora.compliance", path=f"/v1/approvals/{record['approval_id']}/decision",
                         json={"decision": "approve"})
    assert response.json()["status"] == "approved"
    assert response.json()["decided_by"] == SUBS["cora.compliance"]
    assert parts.audit.of_type("approval.requested") and parts.audit.of_type("approval.decided")


@UNTIL_31
def test_case24_the_approval_token_once(call, parts):
    record = request_restriction(call).json()
    approvals(call, "cora.compliance", path=f"/v1/approvals/{record['approval_id']}/decision",
              json={"decision": "approve"})
    response = approvals(call, "carl.compliance", path=f"/v1/approvals/{record['approval_id']}/token")
    assert response.status_code == 201
    again = approvals(call, "carl.compliance", path=f"/v1/approvals/{record['approval_id']}/token")
    assert error_code(again) == "approval_already_used"
