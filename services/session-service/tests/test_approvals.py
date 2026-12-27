"""Steward sessions (5.4) and two-person approvals (5.10): the contract's cases 17 to 24, SES-10 to
SES-13 (also in test_later_branches.py), and the rules of tokens.md, sections 3 and 5.

The demo users are those of demo-world.md, section 4: stella.steward (data-steward), carl.compliance
and cora.compliance (compliance-officer), rob.risk (risk-analyst). The policy engine is the real
one; the database and the audit service are the stand-ins of conftest.py.
"""

from __future__ import annotations

import datetime

import pytest

from conftest import SUBS, decode, error_code
from ifp_common import clock
from ifp_common.session import verify_approval_token, verify_session_token

ENTITIES = [{"class": "ifp:Issuer", "id": "ISS-GL-0042"}, {"class": "ifp:Instrument", "id": "INS-GL-0042"}]


def act(call, person, method="POST", path="/v1/approvals", json=None, **token):
    return call("oversight-service", method, path, json=json, bearer=call.parts.realm.token(person, **token))


def ask_for(call, kind="restriction_add", person="carl.compliance", target=None, reason="inside_information",
            **token):
    if target is None:
        target = {"restriction_add": {"entities": ENTITIES}, "restriction_remove": {"restriction_id": "rst_" + "3" * 32},
                  "erasure": {"subject_id": "person:" + SUBS["rob.risk"]}, "all_walls_session": {}}[kind]
    return act(call, person, json={"kind": kind, "target": target, "reason_code": reason}, **token)


def decide(call, approval_id, person="cora.compliance", decision="approve", **token):
    return act(call, person, path=f"/v1/approvals/{approval_id}/decision", json={"decision": decision}, **token)


def steward_session(call, person="stella.steward", all_walls=False, approval_id=None, **token):
    return act(call, person, path="/v1/steward-sessions", json={"all_walls": all_walls, "approval_id": approval_id},
               **token)


def later(seconds: int) -> None:
    clock.freeze(clock.now() + datetime.timedelta(seconds=seconds))


# ------------------------------------------------------------------ 5.4 steward sessions (cases 17 to 19)


def test_case17_a_steward_session_reads_the_public_scope_only(call, parts):
    response = steward_session(call)
    assert response.status_code == 201, response.text
    session = response.json()["session"]
    assert (session["kind"], session["wall_scope"], session["walls"], session["all_walls"]) == \
        ("steward", "eu-public", [], False)
    raw = decode(response.json()["session_token"])[1]
    assert raw["aud"] == ["steward-query", "neo4j-steward", "catalog-api", "audit-service"]  # case 30
    assert "neo4j-steward-allwalls" not in raw["aud"], "the all-walls audience only in an all-walls session"
    assert (raw["agent"], raw["projection"], raw["holder"], raw["contract"]) == (None, None, None, "steward")
    assert (raw["run"], raw["cnv"], raw["trn"], raw["qh"], raw["tp"]) == (None, None, None, None, {"mode": "latest"})
    assert raw["flags"] == {"steward": True, "oversight": False, "aggregate_only": False, "all_walls_basis": None,
                            "approval_id": None, "all_walls_exp": None}
    assert raw["purpose"] == "stewardship" and raw["exp"] - raw["iat"] == 600
    claims = verify_session_token(response.json()["session_token"], "steward-query", parts.keys.keyset(), None,
                                  cell="eu")
    assert claims.kind == "steward"
    (opened,) = parts.audit.of_type("session.opened")
    assert opened["fields"]["kind"] == "steward" and opened["fields"]["asked_by"] == "oversight-service"


def test_case17_the_oversight_flag_is_set_for_a_compliance_officer_only(call):
    raw = decode(steward_session(call, "carl.compliance").json()["session_token"])[1]
    assert raw["flags"]["oversight"] is True and raw["purpose"] == "compliance_oversight"
    raw = decode(steward_session(call, "stella.steward").json()["session_token"])[1]
    assert raw["flags"]["oversight"] is False


@pytest.mark.parametrize("person", ["rob.risk", "nina.none", "olga.ops"])
def test_case17_a_person_without_a_steward_role_is_refused(call, parts, person):
    response = steward_session(call, person)
    assert (response.status_code, error_code(response)) == (403, "not_entitled")
    assert parts.audit.of_type("session.refused")[-1]["reason_code"] == "not_entitled"


def test_a_steward_of_another_region_is_refused(call):
    response = steward_session(call, groups=["/roles/data-steward", "/regions/US"])
    assert (response.status_code, error_code(response)) == (403, "not_entitled")


def test_case18_a_compliance_officer_alone_within_the_window(call):
    now = int(clock.now().timestamp())
    response = steward_session(call, "carl.compliance", all_walls=True, auth_time=now - 60)
    assert response.status_code == 201, response.text
    raw = decode(response.json()["session_token"])[1]
    assert (raw["wall_scope"], raw["walls"], raw["all_walls"]) == ("eu-all", [], True)
    assert raw["flags"]["all_walls_basis"] == "compliance_role" and raw["flags"]["approval_id"] is None
    assert raw["flags"]["all_walls_exp"] == now - 60 + 1800 and raw["exp"] <= raw["flags"]["all_walls_exp"]
    assert raw["aud"] == ["steward-query", "neo4j-steward", "catalog-api", "audit-service", "neo4j-steward-allwalls"]


def test_case18_the_window_ends_1800_seconds_after_the_sign_in(call):
    now = int(clock.now().timestamp())
    near_end = decode(steward_session(call, "carl.compliance", all_walls=True,
                                      auth_time=now - 1500).json()["session_token"])[1]
    assert near_end["exp"] == now - 1500 + 1800  # shorter than 600 seconds: never past the window
    response = steward_session(call, "carl.compliance", all_walls=True, auth_time=now - 31 * 60)
    assert (response.status_code, error_code(response)) == (403, "fresh_sign_in_required")


def test_case19_a_data_steward_needs_an_approval_of_their_own(call, parts):
    assert error_code(steward_session(call, all_walls=True)) == "all_walls_not_approved"
    record = ask_for(call, "all_walls_session", "stella.steward", reason="investigation").json()
    assert error_code(steward_session(call, all_walls=True, approval_id=record["approval_id"])) \
        == "all_walls_not_approved"  # still pending
    assert decide(call, record["approval_id"], "carl.compliance").json()["status"] == "approved"
    response = steward_session(call, all_walls=True, approval_id=record["approval_id"])
    assert response.status_code == 201, response.text
    raw = decode(response.json()["session_token"])[1]
    assert raw["flags"]["approval_id"] == record["approval_id"] and raw["flags"]["all_walls_basis"] == "approval"
    assert raw["flags"]["oversight"] is False and raw["purpose"] == "stewardship"
    opened = parts.audit.of_type("session.opened")[-1]
    assert opened["fields"]["approval_id"] == record["approval_id"]
    assert opened["fields"]["all_walls_basis"] == "approval"
    assert parts.store.rows[raw["sid"]]["approval_id"] == record["approval_id"]


def test_case19_someone_elses_approval_is_refused(call):
    record = ask_for(call, "all_walls_session", "stella.steward", reason="investigation").json()
    decide(call, record["approval_id"], "carl.compliance")
    other = ["/roles/data-steward", "/regions/EU"]
    response = steward_session(call, all_walls=True, approval_id=record["approval_id"], sub=SUBS["ria.one"],
                               groups=other)
    assert (response.status_code, error_code(response)) == (403, "all_walls_not_approved")


def test_case19_after_valid_until_the_window_is_closed(call):
    record = ask_for(call, "all_walls_session", "stella.steward", reason="investigation").json()
    decided = decide(call, record["approval_id"], "carl.compliance").json()
    assert decided["valid_until"] is not None
    later(1801)
    response = steward_session(call, all_walls=True, approval_id=record["approval_id"])
    assert (response.status_code, error_code(response)) == (403, "all_walls_not_approved")


def test_case19_cancel_revokes_the_open_sessions_of_the_approval(call, parts):
    record = ask_for(call, "all_walls_session", "stella.steward", reason="investigation").json()
    decide(call, record["approval_id"], "carl.compliance")
    sid = steward_session(call, all_walls=True, approval_id=record["approval_id"]).json()["session"]["sid"]
    cancelled = act(call, "stella.steward", path=f"/v1/approvals/{record['approval_id']}/cancel")
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    assert parts.store.rows[sid]["close_reason"] == "revoked"
    closed = parts.audit.of_type("session.closed")[-1]
    assert closed["ids"]["session_id"] == sid and closed["reason_code"] == "revoked"
    assert closed["fields"]["closed_by"] == "session-service"
    step = parts.audit.of_type("approval.decided")[-1]["fields"]
    assert (step["step"], step["decision"]) == ("cancelled", "cancelled")
    assert error_code(steward_session(call, all_walls=True, approval_id=record["approval_id"])) \
        == "all_walls_not_approved"


def test_a_compliance_officer_naming_an_approval_is_refused(call):
    response = steward_session(call, "carl.compliance", all_walls=True, approval_id="apr_" + "7" * 32)
    assert (response.status_code, error_code(response)) == (403, "all_walls_not_approved")


@pytest.mark.parametrize("body", [{"all_walls": True}, {"all_walls": "yes", "approval_id": None},
                                  {"all_walls": False, "approval_id": None, "wall_scope": "eu-m001"},
                                  {"all_walls": True, "approval_id": "apr_x"}])
def test_a_steward_session_body_of_another_shape_is_refused(call, body):
    response = call("oversight-service", "POST", "/v1/steward-sessions", json=body,
                    bearer=call.parts.realm.token("stella.steward"))
    assert (response.status_code, error_code(response)) == (422, "validation_failed")


def test_only_oversight_service_opens_a_steward_session(call):
    token = call.parts.realm.token("stella.steward")
    for identity in ("ask-service", "steward-query", "wall-tests"):
        response = call(identity, "POST", "/v1/steward-sessions", json={"all_walls": False, "approval_id": None},
                        bearer=token)
        assert error_code(response) == "caller_not_allowed"


def test_a_steward_session_is_closed_by_oversight_service(call):
    sid = steward_session(call).json()["session"]["sid"]
    assert error_code(call("ask-service", "POST", f"/v1/sessions/{sid}/close", json={"reason": "work_done"})) \
        == "not_found"
    response = call("oversight-service", "POST", f"/v1/sessions/{sid}/close", json={"reason": "work_done"})
    assert response.status_code == 200 and response.json()["close_reason"] == "work_done"


# ------------------------------------------------------------------ 5.10 request, list, read


def test_case21_a_request_is_a_pending_record_and_an_event(call, parts):
    response = ask_for(call)
    assert response.status_code == 201, response.text
    record = response.json()
    assert record["status"] == "pending" and record["requested_by"] == SUBS["carl.compliance"]
    assert record["target"] == {"entities": ENTITIES} and record["reason_code"] == "inside_information"
    assert set(record) == {"approval_id", "kind", "cell", "status", "requested_by", "requested_at",
                           "request_auth_time", "target", "reason_code", "decided_by", "decided_at",
                           "decision_auth_time", "valid_until", "used_at"}
    (event,) = parts.audit.of_type("approval.requested")
    assert event["fields"] == {"approval_id": record["approval_id"], "kind": "restriction_add",
                               "reason_code": "inside_information", "target_count": 2}
    assert event["ids"]["actor"] == "person:" + SUBS["carl.compliance"]
    assert "ISS-GL-0042" not in str(event)  # the target stays in ses.approval


@pytest.mark.parametrize("kind,person", [("all_walls_session", "carl.compliance"),
                                         ("restriction_add", "stella.steward"), ("erasure", "stella.steward"),
                                         ("restriction_remove", "rob.risk")])
def test_who_may_request_which_kind(call, parts, kind, person):
    response = ask_for(call, kind, person)
    assert (response.status_code, error_code(response)) == (403, "not_entitled")
    refused = parts.audit.of_type("approval.refused")[-1]
    assert refused["reason_code"] == "not_entitled" and refused["fields"]["approval_id"] is None


def test_case22_a_requester_who_signed_in_16_minutes_ago(call):
    old = int(clock.now().timestamp()) - 16 * 60
    response = ask_for(call, auth_time=old)
    assert (response.status_code, error_code(response)) == (403, "fresh_sign_in_required")


@pytest.mark.parametrize("kind,target", [
    ("restriction_add", {}), ("restriction_add", {"entities": []}),
    ("restriction_add", {"entities": [{"class": "ifp:Issuer", "id": "ISS 1"}]}),
    ("restriction_add", {"entities": [{"class": "Issuer", "id": "ISS-1"}]}),
    ("restriction_add", {"entities": [{"class": "ifp:Issuer", "id": f"ISS-{n}"} for n in range(51)]}),
    ("restriction_remove", {"restriction_id": "rst_1"}), ("erasure", {"subject_id": "rob"}),
    ("all_walls_session", {"walls": ["M-EU-001"]}),
])
def test_a_target_of_another_shape_is_refused(call, kind, target):
    person = "stella.steward" if kind == "all_walls_session" else "carl.compliance"
    response = ask_for(call, kind, person, target=target)
    assert (response.status_code, error_code(response)) == (422, "validation_failed")


def test_an_unknown_kind_or_reason_is_refused(call):
    assert error_code(ask_for(call, reason="because")) == "validation_failed"
    response = act(call, "carl.compliance", json={"kind": "delete_everything", "target": {}, "reason_code": "correction"})
    assert error_code(response) == "validation_failed"


def test_an_erasure_of_a_data_subject_can_be_requested(call):
    response = ask_for(call, "erasure", target={"subject_id": "data_subject:ClientContact/CCT-EU-0001"},
                       reason="data_subject_request")
    assert response.status_code == 201 and response.json()["target"] == \
        {"subject_id": "data_subject:ClientContact/CCT-EU-0001"}


def test_an_officer_lists_every_record_and_a_steward_their_own(call):
    mine = ask_for(call, "all_walls_session", "stella.steward", reason="investigation").json()
    other = ask_for(call).json()
    officer = act(call, "cora.compliance", "GET", "/v1/approvals").json()
    assert [item["approval_id"] for item in officer["items"]] == [other["approval_id"], mine["approval_id"]]
    steward = act(call, "stella.steward", "GET", "/v1/approvals").json()
    assert [item["approval_id"] for item in steward["items"]] == [mine["approval_id"]]
    assert act(call, "stella.steward", "GET", f"/v1/approvals/{other['approval_id']}").status_code == 404
    assert act(call, "cora.compliance", "GET", f"/v1/approvals/{mine['approval_id']}").status_code == 200
    assert error_code(act(call, "rob.risk", "GET", "/v1/approvals")) == "not_entitled"


def test_the_list_filters_and_pages(call):
    for _ in range(3):
        ask_for(call)
    ask_for(call, "erasure")
    page = act(call, "cora.compliance", "GET", "/v1/approvals?kind=restriction_add&limit=2").json()
    assert len(page["items"]) == 2 and page["next_cursor"] == "2"
    rest = act(call, "cora.compliance", "GET", "/v1/approvals?kind=restriction_add&limit=2&cursor=2").json()
    assert len(rest["items"]) == 1 and rest["next_cursor"] is None
    assert act(call, "cora.compliance", "GET", "/v1/approvals?status=approved").json()["items"] == []
    for query in ("status=done", "kind=x", "limit=0", "limit=201", "cursor=-1", "other=1"):
        assert error_code(act(call, "cora.compliance", "GET", "/v1/approvals?" + query)) == "validation_failed"


# ------------------------------------------------------------------ 5.10 decision (cases 20 to 23)


def test_case20_carl_requests_and_approves_himself(call, parts):
    record = ask_for(call).json()
    response = decide(call, record["approval_id"], "carl.compliance")
    assert (response.status_code, error_code(response)) == (403, "same_person")
    refused = parts.audit.of_type("approval.refused")[-1]
    assert refused["fields"] == {"approval_id": record["approval_id"], "kind": "restriction_add"}
    assert parts.store.approval_rows[record["approval_id"]]["status"] == "pending"


def test_case21_cora_approves_carls_request(call, parts):
    record = ask_for(call).json()
    response = decide(call, record["approval_id"])
    assert response.status_code == 200, response.text
    decided = response.json()
    assert decided["status"] == "approved" and decided["decided_by"] == SUBS["cora.compliance"]
    start = datetime.datetime.fromisoformat(decided["decided_at"].replace("Z", "+00:00"))
    until = datetime.datetime.fromisoformat(decided["valid_until"].replace("Z", "+00:00"))
    assert until - start == datetime.timedelta(seconds=600)
    event = parts.audit.of_type("approval.decided")[-1]
    assert event["fields"] == {"approval_id": record["approval_id"], "kind": "restriction_add", "step": "decided",
                               "decision": "approved"}
    assert event["ids"]["actor"] == "person:" + SUBS["cora.compliance"]


def test_an_all_walls_window_lasts_1800_seconds(call):
    record = ask_for(call, "all_walls_session", "stella.steward", reason="investigation").json()
    decided = decide(call, record["approval_id"], "carl.compliance").json()
    start = datetime.datetime.fromisoformat(decided["decided_at"].replace("Z", "+00:00"))
    until = datetime.datetime.fromisoformat(decided["valid_until"].replace("Z", "+00:00"))
    assert until - start == datetime.timedelta(seconds=1800)


def test_a_rejection(call, parts):
    record = ask_for(call).json()
    decided = decide(call, record["approval_id"], decision="reject").json()
    assert decided["status"] == "rejected" and decided["valid_until"] is None
    assert parts.audit.of_type("approval.decided")[-1]["fields"]["decision"] == "rejected"
    assert error_code(act(call, "carl.compliance", path=f"/v1/approvals/{record['approval_id']}/token")) \
        == "approval_not_approved"


def test_case22_an_approver_who_signed_in_16_minutes_ago(call):
    record = ask_for(call).json()
    old = int(clock.now().timestamp()) - 16 * 60
    response = decide(call, record["approval_id"], auth_time=old)
    assert (response.status_code, error_code(response)) == (403, "fresh_sign_in_required")


def test_case23_a_risk_analyst_and_a_data_steward_cannot_decide(call):
    record = ask_for(call).json()
    assert error_code(decide(call, record["approval_id"], "rob.risk")) == "not_entitled"
    assert error_code(decide(call, record["approval_id"], "stella.steward")) == "not_entitled"


def test_case23_a_decided_record_is_not_decided_again(call):
    record = ask_for(call).json()
    decide(call, record["approval_id"])
    response = decide(call, record["approval_id"], decision="reject")
    assert (response.status_code, error_code(response)) == (409, "approval_not_pending")


def test_case23_a_request_older_than_1800_seconds_expires(call, parts):
    record = ask_for(call).json()
    later(1801)
    response = decide(call, record["approval_id"])
    assert (response.status_code, error_code(response)) == (410, "approval_expired")
    assert parts.store.approval_rows[record["approval_id"]]["status"] == "expired"
    expired = parts.audit.of_type("approval.decided")[-1]
    assert (expired["fields"]["step"], expired["fields"]["decision"]) == ("decided", "expired")
    assert expired["ids"]["actor"] == "person:" + SUBS["carl.compliance"]  # the requester for an expiry
    assert error_code(decide(call, record["approval_id"])) == "approval_not_pending"


def test_an_unknown_approval_is_not_found(call):
    assert error_code(decide(call, "apr_" + "9" * 32)) == "not_found"
    assert error_code(decide(call, "not-an-id")) == "not_found"
    assert error_code(act(call, "cora.compliance", "GET", "/v1/approvals/apr_" + "9" * 32)) == "not_found"


def test_a_decision_is_not_recorded_without_its_event(call, parts):
    record = ask_for(call).json()
    parts.audit.fail_types = {"approval.decided"}
    response = decide(call, record["approval_id"])
    assert (response.status_code, error_code(response)) == (503, "audit_unavailable")
    assert parts.store.approval_rows[record["approval_id"]]["status"] == "pending"


def test_a_request_is_not_kept_without_its_event(call, parts):
    parts.audit.fail_types = {"approval.requested"}
    response = ask_for(call)
    assert (response.status_code, error_code(response)) == (503, "audit_unavailable")
    assert parts.store.approval_rows == {}


# ------------------------------------------------------------------ 5.10 cancel


def test_only_the_requester_cancels_and_only_while_pending_or_approved(call):
    record = ask_for(call).json()
    assert error_code(act(call, "cora.compliance", path=f"/v1/approvals/{record['approval_id']}/cancel")) \
        == "not_found"
    assert act(call, "carl.compliance", path=f"/v1/approvals/{record['approval_id']}/cancel").json()["status"] \
        == "cancelled"
    assert error_code(act(call, "carl.compliance", path=f"/v1/approvals/{record['approval_id']}/cancel")) \
        == "approval_not_pending"
    assert error_code(decide(call, record["approval_id"])) == "approval_not_pending"


# ------------------------------------------------------------------ 5.10 approval token (case 24)


def test_case24_the_approval_token_once(call, parts):
    record = ask_for(call).json()
    decide(call, record["approval_id"])
    response = act(call, "carl.compliance", path=f"/v1/approvals/{record['approval_id']}/token")
    assert response.status_code == 201, response.text
    answer = response.json()
    assert answer["approval"]["status"] == "used" and answer["approval"]["used_at"] is not None
    claims = verify_approval_token(answer["approval_token"], "registry-api", parts.keys.keyset(), cell="eu")
    assert claims["apr"] == record["approval_id"] and claims["kind"] == "restriction_add"
    assert (claims["requested_by"], claims["approved_by"]) == (SUBS["carl.compliance"], SUBS["cora.compliance"])
    assert claims["target"] == {"entities": ENTITIES} and claims["reason_code"] == "inside_information"
    assert claims["exp"] - claims["iat"] == 120
    assert decode(answer["approval_token"])[0]["typ"] == "ifp-approval+jwt"
    issued = parts.audit.of_type("approval.decided")[-1]["fields"]
    assert (issued["step"], issued["decision"]) == ("token_issued", "approved")
    again = act(call, "cora.compliance", path=f"/v1/approvals/{record['approval_id']}/token")
    assert (again.status_code, error_code(again)) == (409, "approval_already_used")


def test_case24_an_erasure_token_is_for_audit_service(call, parts):
    record = ask_for(call, "erasure", reason="data_subject_request").json()
    decide(call, record["approval_id"])
    token = act(call, "cora.compliance", path=f"/v1/approvals/{record['approval_id']}/token").json()["approval_token"]
    claims = verify_approval_token(token, "audit-service", parts.keys.keyset(), cell="eu")
    assert claims["target"] == {"subject_id": "person:" + SUBS["rob.risk"]}


def test_case24_no_token_for_an_all_walls_window(call):
    record = ask_for(call, "all_walls_session", "stella.steward", reason="investigation").json()
    decide(call, record["approval_id"], "carl.compliance")
    response = act(call, "stella.steward", path=f"/v1/approvals/{record['approval_id']}/token")
    assert (response.status_code, error_code(response)) == (409, "approval_has_no_token")


def test_case24_after_valid_until(call, parts):
    record = ask_for(call).json()
    decide(call, record["approval_id"])
    later(601)
    response = act(call, "carl.compliance", path=f"/v1/approvals/{record['approval_id']}/token")
    assert (response.status_code, error_code(response)) == (410, "approval_expired")
    assert parts.store.approval_rows[record["approval_id"]]["status"] == "expired"


def test_case24_a_third_person_gets_no_token(call):
    record = ask_for(call).json()
    decide(call, record["approval_id"])
    third = ["/roles/compliance-officer", "/regions/EU"]
    response = act(call, "cora.compliance", path=f"/v1/approvals/{record['approval_id']}/token",
                   sub=SUBS["max.many"], groups=third)
    assert (response.status_code, error_code(response)) == (404, "not_found")


def test_only_oversight_service_reaches_the_approvals(call):
    token = call.parts.realm.token("carl.compliance")
    for identity in ("ask-service", "registry-api", "portal"):
        response = call(identity, "GET", "/v1/approvals", bearer=token)
        assert error_code(response) == "caller_not_allowed"


def test_an_approval_path_needs_the_persons_token(call):
    response = call("oversight-service", "GET", "/v1/approvals")
    assert (response.status_code, error_code(response)) == (401, "unauthenticated")


def test_no_event_holds_a_target_or_a_name(call, parts):
    record = ask_for(call, "erasure", reason="data_subject_request").json()
    decide(call, record["approval_id"])
    act(call, "carl.compliance", path=f"/v1/approvals/{record['approval_id']}/token")
    text = str(parts.audit.events)
    assert SUBS["rob.risk"] not in text  # the subject of the erasure stays in ses.approval
    assert "carl.compliance" not in text and "Carl" not in text and "eyJ" not in text
