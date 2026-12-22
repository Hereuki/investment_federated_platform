"""Erasure after a two-person approval (5.6) and the look-up of events by stewards (5.5).

Tests with the fixture `h` run in both forms. Each test uses persons of its own, so that an
erasure here never touches the answers of another test.
"""

import time

from support import BOB, CARL, STELLA, new_id


def steward(h, sub=STELLA, wall_scope="eu-m001", oversight=False):
    return h.creds.session(sub=sub, kind="steward", wall_scope=wall_scope, oversight=oversight, turn=False)[0]


# ------------------------------------------------------------------ erasure (case 25 to 28; AUD-10, AUD-11)


def test_case_25_26_aud_10_erasing_a_data_subject_makes_the_answer_unreadable_and_keeps_the_chain(h):
    person, contact = h.person(), h.data_subject()
    turn = h.turn(sub=person, subjects=(contact,))
    owner = h.creds.session(sub=person)[0]
    assert h.release(turn.answer_ref, owner).status_code == 200

    approval, claims = h.creds.approval(contact)
    response = h.erase(contact, approval=approval)
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"subject_id", "destroyed_at", "payloads_affected", "audit_ref"}
    assert body["subject_id"] == contact and body["payloads_affected"] == 2  # the envelope and the answer
    done = h.seen(body["audit_ref"])  # the erasure is itself an event
    assert (done["event_type"], done["service"], done["actor"]) == ("erasure.done", "audit-service", STELLA)
    assert done["fields"] == {"subject_id": contact, "approval_id": claims["apr"], "requested_by": STELLA,
                              "approved_by": CARL, "reason_code": "data_subject_request", "payloads_affected": 2}

    refused = h.release(turn.answer_ref, owner)
    assert h.code(refused) == (410, "payload_erased")  # the text is unreadable
    assert h.call("ask-service", "GET", f"/v1/receipts/{turn.answer_ref}", session=owner).status_code == 200
    readable = {one["kind"]: one["readable"] for ref in (turn.question_ref, turn.closed_ref, turn.answer_ref)
                for one in h.seen(ref)["payloads"]}
    assert readable == {"question": True, "envelope": False, "answer": False}
    code, findings, summary = h.verify("--deep")
    assert (code, findings, summary["result"]) == (0, [], "intact")  # the chain still verifies


def test_case_26_erasing_the_asker_makes_question_and_answer_unreadable(h):
    person = h.person()
    turn = h.turn(sub=person, subjects=())
    assert h.erase(person).status_code == 200
    assert h.code(h.release(turn.answer_ref, h.creds.session(sub=person)[0])) == (410, "payload_erased")
    assert all(not one["readable"] for ref in (turn.question_ref, turn.opened_ref, turn.closed_ref, turn.answer_ref)
               for one in h.seen(ref)["payloads"])


def test_case_27_aud_11_erasure_needs_a_valid_two_person_approval(h):
    person = h.person()
    turn = h.turn(sub=person, subjects=())
    now = int(time.time())
    refused = {
        "no approval": None,
        "not a token": "abc",
        "requester is the approver": h.creds.approval(person, approved_by=STELLA)[0],
        "kind restriction_add": h.creds.approval(person, kind="restriction_add")[0],
        "kind restriction_add for registry-api": h.creds.approval(person, kind="restriction_add", aud="registry-api")[0],
        "another subject": h.creds.approval(h.person())[0],
        "no subject in the target": h.creds.approval(person, target={})[0],
        "expired": h.creds.approval(person, iat=now - 300, exp=now - 200)[0],
        "the other cell": h.creds.approval(person, cell="us")[0],
        "a session token as approval": h.creds.session()[0],
    }
    for name, approval in refused.items():
        assert h.code(h.erase(person, approval=approval)) == (403, "approval_invalid"), name
    # Nothing was erased so far: the answer can still be read.
    assert h.release(turn.answer_ref, h.creds.session(sub=person)[0]).status_code == 200
    used, claims = h.creds.approval(person)
    assert h.erase(person, approval=used).status_code == 200
    assert h.code(h.erase(person, approval=used)) == (409, "approval_already_used")
    assert h.code(h.erase(person)) == (409, "already_erased")
    other = h.person()  # the same approval id, signed again for another subject
    assert h.code(h.erase(other, apr=claims["apr"])) == (409, "approval_already_used")
    assert h.erase(other).status_code == 200


def test_erasure_needs_a_steward_session_and_the_oversight_service(h):
    person = h.person()
    approval = h.creds.approval(person)[0]
    agent = h.creds.session()[0]
    assert h.code(h.erase(person, approval=approval, token=agent)) == (403, "steward_session_required")
    body = {"subject_id": person}
    assert h.code(h.call("oversight-service", "POST", "/v1/erasures", json=body, approval=approval)) \
        == (401, "session_missing")
    assert h.code(h.call("ask-service", "POST", "/v1/erasures", json=body, approval=approval, session=steward(h))) \
        == (403, "caller_not_allowed")
    for bad in ({}, {"subject_id": "somebody"}, {"subject_id": person, "also": 1}, {"subject_id": "service:ask-service"}):
        assert h.code(h.call("oversight-service", "POST", "/v1/erasures", json=bad, approval=approval,
                             session=steward(h))) == (422, "validation_failed")


def test_case_28_new_payload_about_an_erased_subject_is_stored_unreadable(h):
    contact = h.data_subject()
    erased = h.erase(contact)  # a subject never seen before
    assert erased.status_code == 200 and erased.json()["payloads_affected"] == 0
    person = h.person()
    turn = h.turn(sub=person, subjects=(contact,))  # every event is written as usual
    kinds = {one["kind"]: one["readable"] for ref in (turn.question_ref, turn.closed_ref, turn.answer_ref)
             for one in h.seen(ref)["payloads"]}
    assert kinds == {"question": True, "envelope": False, "answer": False}
    assert h.code(h.release(turn.answer_ref, h.creds.session(sub=person)[0])) == (410, "payload_erased")
    h.intact()


# ------------------------------------------------------------------ look-up (case 29, 29a)


def test_case_29_look_up_needs_a_steward_and_respects_the_wall_scope(h):
    turn = h.turn()
    public = h.stored("tick-ingest", "tick.window", fields={"window_id": "w-9"})
    agent = h.creds.session()[0]
    assert h.code(h.lookup(turn.opened_ref, agent)) == (403, "steward_session_required")
    assert h.code(h.search(agent)) == (403, "steward_session_required")
    elsewhere = steward(h, wall_scope="eu-m002")
    assert h.code(h.lookup(turn.opened_ref, elsewhere)) == (404, "not_found")
    assert h.code(h.lookup(new_id("evt"), elsewhere)) == (404, "not_found")
    assert h.code(h.lookup("no-id", elsewhere)) == (404, "not_found")
    assert h.search(elsewhere, turn_id=turn.claims["trn"]).json()["items"] == []
    seen = h.lookup(public["event_id"], elsewhere)  # an event with no wall scope
    assert seen.status_code == 200
    body = seen.json()
    assert body["related_events"] == [] and body["chain_verified"] is True and body["wall_scope"] is None
    inside = h.lookup(turn.opened_ref, steward(h, wall_scope="eu-m001"))
    assert inside.status_code == 200
    body = inside.json()
    assert list(body) == ["event_id", "seq", "event_time", "event_type", "service", "actor", "session_id", "run_id",
                          "turn_id", "conversation_id", "wall_scope", "build_id", "operation", "decision_id",
                          "outcome", "reason_code", "pair_of", "closed_by", "related_events", "fields", "payloads",
                          "hash", "anchored", "chain_verified"]
    assert body["closed_by"] == turn.closed_ref and body["chain_verified"] is True
    assert body["related_events"] == [turn.question_ref, turn.closed_ref, turn.answer_ref]
    assert body["payloads"] == [{"payload_id": body["payloads"][0]["payload_id"], "kind": "parameters",
                                 "byte_length": len(b'{"fund":"FND-GL-0001"}'), "readable": True}]
    assert "FND-GL-0001" not in inside.text  # never a payload
    scope_public = h.stored("registry-api", "build.switched", ids={"wall_scope": "eu-public"}, fields={"slot_no": 1})
    assert h.lookup(scope_public["event_id"], elsewhere).status_code == 200


def test_case_29_search_filters_pages_and_refuses_unknown_parameters(h):
    turn = h.turn()
    token = steward(h, wall_scope="eu-m001")
    whole = h.search(token, turn_id=turn.claims["trn"]).json()
    assert [item["event_id"] for item in whole["items"]] == [turn.question_ref, turn.opened_ref, turn.closed_ref,
                                                              turn.answer_ref]
    assert whole["next_cursor"] is None and all("related_events" not in item for item in whole["items"])
    first = h.search(token, turn_id=turn.claims["trn"], limit="3").json()
    assert len(first["items"]) == 3 and first["next_cursor"] == str(first["items"][-1]["seq"])
    rest = h.search(token, turn_id=turn.claims["trn"], limit="3", cursor=first["next_cursor"]).json()
    assert [item["event_id"] for item in rest["items"]] == [turn.answer_ref] and rest["next_cursor"] is None
    by_type = h.search(token, session_id=turn.claims["sid"], event_type="query.closed", service="query-api").json()
    assert [item["event_id"] for item in by_type["items"]] == [turn.closed_ref]
    stamp = whole["items"][0]["event_time"]
    assert h.search(token, turn_id=turn.claims["trn"], to="2001-01-01T00:00:00Z").json()["items"] == []
    assert len(h.search(token, turn_id=turn.claims["trn"], **{"from": stamp}).json()["items"]) == 4
    for params in ({"limit": "0"}, {"limit": "501"}, {"cursor": "x"}, {"colour": "red"}, {"from": "yesterday"},
                   {"session_id": "a b"}, {"to": "2026-13-45T00:00:00Z"}):
        assert h.code(h.search(token, **params)) == (422, "validation_failed"), params


def test_case_29a_barrier_restriction_and_approval_events_are_for_the_compliance_function(h):
    restriction = h.stored("registry-api", "restriction.added", ids={"actor": CARL},
                           fields={"restriction_id": "rst-1", "approval_id": new_id("apr"), "requested_by": STELLA,
                                   "approved_by": CARL, "reason_code": "inside_information", "entity_count": 2})
    decided = h.stored("session-service", "approval.decided", ids={"actor": CARL},
                       fields={"approval_id": new_id("apr"), "kind": "restriction_add", "step": 2, "decision": "approved"})
    sid = h.creds.session_claims(sub=BOB)["sid"]
    mixed = [h.stored("session-service", "approval.requested", ids={"actor": STELLA, "session_id": sid},
                      fields={"approval_id": new_id("apr"), "kind": "erasure"}),
             h.stored("registry-api", "restriction.removed", ids={"actor": CARL, "session_id": sid},
                      fields={"restriction_id": "rst-1"}),
             h.stored("ask-service", "feedback.recorded", ids={"actor": BOB, "session_id": sid}, fields={"rating": 1})]
    stella_all = steward(h, sub=STELLA, wall_scope="eu-all")  # every wall, but not the compliance function
    for token_of in (stella_all, steward(h, sub=STELLA, wall_scope="eu-m001")):
        assert h.code(h.lookup(restriction["event_id"], token_of)) == (403, "oversight_session_required")
        assert h.code(h.lookup(decided["event_id"], token_of)) == (403, "oversight_session_required")
        listed = h.search(token_of, session_id=sid).json()["items"]
        assert [item["event_type"] for item in listed] == ["feedback.recorded"]
        assert h.lookup(mixed[2]["event_id"], token_of).json()["related_events"] == []
        day = h.search(token_of, **{"from": h.seen(restriction["event_id"])["event_time"]}).json()["items"]
        assert day and not [item for item in day if item["event_type"].startswith(("restriction.", "approval."))]
    carl = steward(h, sub=CARL, wall_scope="eu-all", oversight=True)
    seen = h.lookup(restriction["event_id"], carl)
    assert seen.status_code == 200 and seen.json()["fields"]["entity_count"] == 2
    assert "entity_ids" not in seen.json()["fields"] and "entities" not in seen.json()["fields"]
    assert h.lookup(decided["event_id"], carl).status_code == 200
    assert [item["event_type"] for item in h.search(carl, session_id=sid).json()["items"]] \
        == ["approval.requested", "restriction.removed", "feedback.recorded"]
    assert sorted(h.lookup(mixed[2]["event_id"], carl).json()["related_events"]) \
        == sorted([mixed[0]["event_id"], mixed[1]["event_id"]])
