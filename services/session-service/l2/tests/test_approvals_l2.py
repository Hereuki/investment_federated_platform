"""Steward sessions and two-person approvals on the real database (level L2; branch 31).

    SES-10 to SES-13 once more through the server, with ses.approval and ses.session read back:
    a restriction requested on one instance and decided on the other (one database), the token
    once, an all-walls window opened and revoked by a cancel, and the table's own check that an
    approval needs two different people.

The test persons are the demo roles of demo-world.md, section 4, minted by the stand-in realm.
"""

from __future__ import annotations

import base64
import json
import uuid

import psycopg
import pytest

import ses

GROUPS = {
    "carl.compliance": ["/roles/compliance-officer", "/regions/EU", "/regions/US"],
    "cora.compliance": ["/roles/compliance-officer", "/regions/EU", "/regions/US"],
    "stella.steward": ["/roles/data-steward", "/regions/EU", "/regions/US"],
}
ENTITIES = [{"class": "ifp:Issuer", "id": "ISS-GL-0042"}, {"class": "ifp:Instrument", "id": "INS-GL-0042"}]


def claims_of(token: str) -> dict:
    part = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


def act(person: str, method: str, path: str, json=None, *, base: str = ses.SESSION):
    return ses.call("oversight-service", method, path, base=base, json=json,
                    bearer=ses.token(person, groups=GROUPS[person]))


def code(response) -> str | None:
    return response.json()["error"]["code"] if response.status_code >= 400 else None


def approval_row(approval_id: str) -> dict:
    return ses.sql("SELECT * FROM ses.approval WHERE approval_id = %s", (approval_id,))[0]


def test_ses10_to_ses13_a_restriction_on_two_instances_of_one_database(serving):
    requested = act("carl.compliance", "POST", "/v1/approvals",
                    {"kind": "restriction_add", "target": {"entities": ENTITIES}, "reason_code": "inside_information"})
    assert requested.status_code == 201, requested.text
    approval_id = requested.json()["approval_id"]
    assert approval_row(approval_id)["status"] == "pending"
    same = act("carl.compliance", "POST", f"/v1/approvals/{approval_id}/decision", {"decision": "approve"},
               base=ses.TWIN)
    assert code(same) == "same_person"
    decided = act("cora.compliance", "POST", f"/v1/approvals/{approval_id}/decision", {"decision": "approve"},
                  base=ses.TWIN)
    assert decided.status_code == 200 and decided.json()["status"] == "approved"
    row = approval_row(approval_id)
    assert row["decided_by"] == ses.sub_of("cora.compliance") and row["target"] == {"entities": ENTITIES}
    token = act("carl.compliance", "POST", f"/v1/approvals/{approval_id}/token")
    assert token.status_code == 201 and claims_of(token.json()["approval_token"])["aud"] == "registry-api"
    assert approval_row(approval_id)["status"] == "used"
    again = act("cora.compliance", "POST", f"/v1/approvals/{approval_id}/token", base=ses.TWIN)
    assert code(again) == "approval_already_used"
    types = [event["event_type"] for event in ses.audit_events() if event["event_type"].startswith("approval.")]
    # same_person and approval_already_used are each a refused rule (5.10: every refusal is audited)
    assert types == ["approval.requested", "approval.refused", "approval.decided", "approval.decided",
                     "approval.refused"]


def test_ses12_an_all_walls_window_and_its_cancel(serving):
    requested = act("stella.steward", "POST", "/v1/approvals",
                    {"kind": "all_walls_session", "target": {}, "reason_code": "investigation"})
    approval_id = requested.json()["approval_id"]
    act("carl.compliance", "POST", f"/v1/approvals/{approval_id}/decision", {"decision": "approve"})
    opened = act("stella.steward", "POST", "/v1/steward-sessions", {"all_walls": True, "approval_id": approval_id})
    assert opened.status_code == 201, opened.text
    sid = opened.json()["session"]["sid"]
    row = ses.row(sid)
    assert (row["kind"], row["wall_scope"], row["all_walls"], row["approval_id"]) == \
        ("steward", "eu-all", True, approval_id)
    cancelled = act("stella.steward", "POST", f"/v1/approvals/{approval_id}/cancel")
    assert cancelled.json()["status"] == "cancelled"
    assert ses.row(sid)["close_reason"] == "revoked"
    state = ses.call("steward-query", "GET", f"/v1/sessions/{sid}/state")
    assert state.status_code == 200 and state.json()["open"] is False
    again = act("stella.steward", "POST", "/v1/steward-sessions", {"all_walls": True, "approval_id": approval_id})
    assert code(again) == "all_walls_not_approved"


def test_ses13_a_steward_without_approval(serving):
    response = act("stella.steward", "POST", "/v1/steward-sessions", {"all_walls": True, "approval_id": None})
    assert code(response) == "all_walls_not_approved"


def test_the_table_refuses_one_person_as_both(serving):
    person = str(uuid.uuid4())
    with pytest.raises(psycopg.errors.CheckViolation):
        ses.sql("INSERT INTO ses.approval (approval_id, kind, cell, status, requested_by, requested_at,"
                " request_auth_time, target, reason_code, decided_by) VALUES (%s, 'erasure', 'eu', 'approved', %s,"
                " now(), now(), '{}'::jsonb, 'correction', %s)", ("apr_" + uuid.uuid4().hex, person, person),
                user="session_app")


def test_the_app_role_cannot_delete_or_rewrite_an_approval(serving):
    requested = act("carl.compliance", "POST", "/v1/approvals",
                    {"kind": "erasure", "target": {"subject_id": "person:someone"}, "reason_code": "correction"})
    approval_id = requested.json()["approval_id"]
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        ses.sql("DELETE FROM ses.approval WHERE approval_id = %s", (approval_id,), user="session_app")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        ses.sql("UPDATE ses.approval SET target = '{}'::jsonb WHERE approval_id = %s", (approval_id,),
                user="session_app")
