"""Filing an answer, receipts, and the release of a stored answer (sections 5.2 to 5.4).

The release is a barrier: audit-service itself checks the owner and the wall scope, whatever
the calling service says. Tests with the fixture `h` run in both forms.
"""

import copy

import pytest

import support
from support import ALICE, ANSWER, BOB, CONTACT, QUESTION, new_id


def reopened_for(h, answer_ref):
    return [item for item in h.found(event_type="answer.reopened") if item["fields"].get("answer_ref") == answer_ref]


# ------------------------------------------------------------------ filing (case 17 to 21; AUD-14)


def test_case_17_aud_14_filing_gives_a_receipt_with_the_place_in_the_chain(h):
    turn = h.turn()
    receipt = turn.receipt
    assert set(receipt) == {"answer_ref", "question_ref", "seq", "event_time", "chain_hash", "answer_hmac",
                            "envelope_ids", "anchored", "anchor_seq", "queries"}
    assert receipt["question_ref"] == turn.question_ref
    assert receipt["envelope_ids"] == [turn.envelope["body"]["envelope_id"]]
    filed = h.seen(receipt["answer_ref"])
    assert (filed["event_type"], filed["service"], filed["seq"]) == ("answer.filed", "audit-service", receipt["seq"])
    assert filed["hash"] == receipt["chain_hash"] and len(receipt["chain_hash"]) == 64
    assert (filed["actor"], filed["turn_id"], filed["wall_scope"]) == (ALICE, turn.claims["trn"], "eu-m001")
    # AUD-14: what the answer rests on is in the event: the queries run (the envelopes and through them
    # the query events), the route, the model, the calls of the gateway.
    assert filed["fields"]["envelope_ids"] == receipt["envelope_ids"]
    assert filed["fields"]["question_ref"] == turn.question_ref
    assert filed["fields"]["model_route"] == "local" and filed["fields"]["operations"] == ["risk/fund_holding_weight"]
    assert [one["kind"] for one in filed["payloads"]] == ["answer"]
    related = filed["related_events"]
    assert {turn.question_ref, turn.opened_ref, turn.closed_ref} <= set(related)
    closed = h.seen(turn.closed_ref)
    assert closed["build_id"].startswith("b_") and closed["fields"]["envelope_id"] == receipt["envelope_ids"][0]

    again = h.call("ask-service", "GET", f"/v1/receipts/{turn.answer_ref}", session=turn.token)
    assert again.status_code == 200 and again.json()["chain_hash"] == receipt["chain_hash"]
    h.anchor()
    anchored = h.call("ask-service", "GET", f"/v1/receipts/{turn.answer_ref}", session=turn.token).json()
    assert anchored["anchored"] is True and anchored["anchor_seq"] >= receipt["seq"]


def test_a_refusal_of_the_model_is_filed_like_an_answer(h):
    token, _ = h.creds.session()
    asked = h.question(token)
    body = h.answer_body(asked["event_id"], [], text="", outcome="refused", reason_code="model_refused")
    filed = h.file(token, body)
    assert filed.status_code == 201
    assert h.seen(filed.json()["answer_ref"])["outcome"] == "refused"
    released = h.release(filed.json()["answer_ref"], token)
    assert released.status_code == 200 and released.json()["outcome"] == "refused" and released.json()["envelopes"] == []


def test_case_18_envelope_that_does_not_verify_is_refused_and_nothing_is_filed(h):
    token, claims = h.creds.session()
    asked = h.question(token)
    _, _, envelope = h.query(token, claims)

    changed = copy.deepcopy(envelope)
    changed["body"]["facts"][0]["values"]["weight"] = "0.9"
    unknown_key = h.creds.envelope(claims, envelope["body"]["audit_ref"], signer="query-api", key_of="steward-query")
    other_token, other_claims = h.creds.session()
    _, _, foreign = h.query(other_token, other_claims)
    other_run = h.creds.envelope(dict(claims, run=new_id("run")), envelope["body"]["audit_ref"])
    other_cell = h.creds.envelope(claims, envelope["body"]["audit_ref"], cell="us", region="US")
    for name, bad in (("changed fact", changed), ("unknown key", unknown_key), ("another session", foreign),
                      ("another run", other_run), ("another cell", other_cell), ("no signature", {"body": envelope["body"]}),
                      ("twice", None)):
        envelopes = [envelope, envelope] if bad is None else [bad]
        response = h.file(token, h.answer_body(asked["event_id"], envelopes))
        assert h.code(response) == (422, "envelope_invalid"), name
    assert h.found(turn_id=claims["trn"], event_type="answer.filed") == []
    assert h.file(token, h.answer_body(asked["event_id"], [envelope])).status_code == 201


def test_case_19_valid_envelope_that_no_query_closed_recorded(h):
    token, claims = h.creds.session()
    asked = h.question(token)
    opened, _, recorded = h.query(token, claims)
    never_recorded = h.creds.envelope(claims, opened)
    assert h.code(h.file(token, h.answer_body(asked["event_id"], [never_recorded]))) == (422, "envelope_unknown")
    # The same envelope id as a recorded one, with other content and a valid signature.
    same_id = h.creds.envelope(claims, opened, statements=("Another statement.",))
    same_id["body"]["envelope_id"] = recorded["body"]["envelope_id"]
    same_id["body"]["facts"][0]["fact_id"] = recorded["body"]["envelope_id"] + ":1"
    resigned = h.creds.envelope(claims, opened, **{key: value for key, value in same_id["body"].items()
                                                   if key in ("envelope_id", "facts")})
    assert h.code(h.file(token, h.answer_body(asked["event_id"], [resigned]))) == (422, "envelope_unknown")


def test_case_20_citation_to_a_fact_that_is_in_no_envelope(h):
    token, claims = h.creds.session()
    asked = h.question(token)
    _, _, envelope = h.query(token, claims)
    body = h.answer_body(asked["event_id"], [envelope])
    body["answer"]["citations"] = [{"marker": 1, "fact_id": envelope["body"]["envelope_id"] + ":2"}]
    assert h.code(h.file(token, body)) == (422, "citation_unknown")
    body["answer"]["citations"] = [{"marker": 1, "fact_id": new_id("env") + ":1"}]
    assert h.code(h.file(token, body)) == (422, "citation_unknown")


def test_case_21_second_answer_for_the_same_turn(h):
    turn = h.turn()
    again = h.file(turn.token, h.answer_body(turn.question_ref, [turn.envelope]))
    assert h.code(again) == (409, "answer_already_filed")


def test_question_ref_must_be_the_question_of_this_turn(h):
    turn = h.turn()
    token, claims = h.creds.session()
    asked = h.question(token)
    _, _, envelope = h.query(token, claims)
    for ref in (turn.question_ref, turn.opened_ref, new_id("evt")):
        assert h.code(h.file(token, h.answer_body(ref, [envelope]))) == (422, "question_ref_invalid")
    no_turn = h.creds.session(turn=False)[0]
    assert h.code(h.file(no_turn, h.answer_body(asked["event_id"], []))) == (422, "question_ref_invalid")


def test_answer_needs_assertion_session_and_shape(h):
    token, _ = h.creds.session()
    asked = h.question(token)
    body = h.answer_body(asked["event_id"], [])
    assert h.code(h.call("ask-service", "POST", "/v1/answers", json=body)) == (401, "session_missing")
    assert h.code(h.call("ask-service", "POST", "/v1/answers", json=body, session=token, assertion=None)) \
        == (401, "assertion_missing")
    for change in ({"answer": {"text": "x"}}, {"answer": "text"}, {"envelopes": None}, {"outcome": "error"},
                   {"fields": {"envelope_ids": []}}, {"extra": 1}, {"question_ref": "x"},
                   {"answer": {"text": "x", "citations": [{"marker": "1", "fact_id": "x"}]}}):
        assert h.code(h.file(token, {**body, **change})) == (422, "validation_failed"), change
    assert h.code(h.file(token, {**body, "fields": {"note": "free text here"}})) == (422, "fields_not_content_free")


# ------------------------------------------------------------------ release (case 22 to 24; AUD-08, AUD-09)


def test_case_22_aud_08_owner_reopens_the_answer_in_the_same_wall_scope(h):
    turn = h.turn()
    later_token, later = h.creds.session(sub=ALICE, wall_scope="eu-m001")  # the person who is asking now
    response = h.release(turn.answer_ref, later_token)
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"receipt", "turn_id", "conversation_id", "wall_scope", "filed_at", "question", "answer",
                         "envelopes", "outcome", "fields", "audit_ref"}
    assert body["question"] == {"text": QUESTION}
    assert body["answer"] == {"text": ANSWER, "citations": [
        {"marker": 1, "fact_id": turn.envelope["body"]["envelope_id"] + ":1"}]}
    assert body["envelopes"] == [turn.envelope]
    assert body["receipt"]["chain_hash"] == turn.receipt["chain_hash"]
    assert (body["turn_id"], body["conversation_id"], body["wall_scope"], body["outcome"]) \
        == (turn.claims["trn"], turn.claims["cnv"], "eu-m001", "ok")
    assert body["fields"]["model_route"] == "local" and "envelope_ids" not in body["fields"]
    released = h.seen(body["audit_ref"])
    assert (released["event_type"], released["service"], released["actor"], released["session_id"]) \
        == ("answer.reopened", "audit-service", ALICE, later["sid"])
    assert released["fields"] == {"answer_ref": turn.answer_ref, "purpose": "reopen", "stage": "released"}
    # ask-service then records what the person was shown.
    shown = h.stored("ask-service", "answer.reopened", session=later_token,
                     fields={"answer_ref": turn.answer_ref, "state": "shown"})
    assert [item["event_id"] for item in reopened_for(h, turn.answer_ref)] == [body["audit_ref"], shown["event_id"]]
    history = h.release(turn.answer_ref, later_token, params={"purpose": "history"})
    assert h.seen(history.json()["audit_ref"])["fields"]["purpose"] == "history"
    assert h.code(h.release(turn.answer_ref, later_token, params={"purpose": "export"})) == (422, "validation_failed")


def test_case_23_aud_09_barrier_another_person_or_another_wall_scope_gets_not_found(h):
    turn = h.turn()
    bob = h.creds.session(sub=BOB, wall_scope="eu-m001")[0]
    other_scope = h.creds.session(sub=ALICE, wall_scope="eu-m002")[0]
    public_scope = h.creds.session(sub=ALICE, wall_scope="eu-public", walls=[])[0]
    steward_all = h.creds.session(sub=ALICE, kind="steward", wall_scope="eu-all", oversight=True, turn=False)[0]
    for name, token in (("another person", bob), ("another wall scope", other_scope), ("no-wall scope", public_scope),
                        ("the owner with all walls", steward_all)):
        for path in (f"/v1/answers/{turn.answer_ref}", f"/v1/receipts/{turn.answer_ref}"):
            response = h.call("ask-service", "GET", path, session=token)
            assert h.code(response) == (404, "not_found"), (name, path)
            assert response.json()["error"]["audit_ref"] is None
    # The same answer as "no such answer": an event that is not an answer, an unknown id, no id at all.
    owner = h.creds.session(sub=ALICE, wall_scope="eu-m001")[0]
    for ref in (turn.question_ref, turn.closed_ref, new_id("evt"), "x", "evt_%27%20OR%201=1"):
        assert h.code(h.release(ref, owner)) == (404, "not_found"), ref
    assert reopened_for(h, turn.answer_ref) == []


def test_case_23_barrier_nothing_is_decrypted_for_a_refused_release(unit, monkeypatch):
    from app import crypto

    turn = unit.turn()
    writes = unit.store.writes

    def never(*args, **kw):
        raise AssertionError("a payload was decrypted")

    monkeypatch.setattr(crypto, "open_payload", never)
    monkeypatch.setattr(crypto, "open_subject_key", never)
    for token in (unit.creds.session(sub=BOB)[0], unit.creds.session(wall_scope="eu-m002")[0]):
        assert unit.code(unit.release(turn.answer_ref, token)) == (404, "not_found")
    assert unit.store.writes == writes and unit.rows("answer.reopened") == []


def test_case_24_aud_09_barrier_assertion_alone_releases_nothing(h):
    turn = h.turn()
    for path in (f"/v1/answers/{turn.answer_ref}", f"/v1/receipts/{turn.answer_ref}"):
        assert h.code(h.call("ask-service", "GET", path)) == (401, "session_missing")
        assert h.code(h.call("ask-service", "GET", path, session=turn.token, assertion=None)) == (401, "assertion_missing")
    assert reopened_for(h, turn.answer_ref) == []


def test_release_with_a_token_that_is_not_for_this_service_or_this_cell(h):
    turn = h.turn()
    cases = {
        "audience without audit-service": (h.creds.session(audience=("query-api",))[0], (403, "session_wrong_audience")),
        "expired": (h.creds.session(age=400)[0], (401, "session_expired")),
        "token of the other cell": (h.creds.sign_session(h.creds.session_claims(
            cell="us", region="US", wall_scope="us-m001")), (403, "wrong_cell")),
        "this cell's key, a scope of the other cell": (h.creds.sign_session(h.creds.session_claims(
            wall_scope="us-m001")), (401, "session_invalid")),
        "signed by ask-service itself": (h.creds.sign_session(h.creds.session_claims(), signer="ask-service"),
                                         (401, "session_invalid")),
    }
    for name, (token, expected) in cases.items():
        assert h.code(h.release(turn.answer_ref, token)) == expected, name
    assert reopened_for(h, turn.answer_ref) == []


def test_two_wall_scopes_of_one_person_keep_their_answers_apart(h):
    person = h.person()
    in_m001 = h.turn(sub=person, wall_scope="eu-m001")
    in_m002 = h.turn(sub=person, wall_scope="eu-m002")
    token_m001 = h.creds.session(sub=person, wall_scope="eu-m001")[0]
    token_m002 = h.creds.session(sub=person, wall_scope="eu-m002")[0]
    assert h.release(in_m001.answer_ref, token_m001).status_code == 200
    assert h.release(in_m002.answer_ref, token_m002).status_code == 200
    assert h.code(h.release(in_m001.answer_ref, token_m002)) == (404, "not_found")
    assert h.code(h.release(in_m002.answer_ref, token_m001)) == (404, "not_found")


# ------------------------------------------------------------------ what is stored (AUD-06, AUD-07, case 16)


def test_aud_06_aud_07_stored_rows_hold_no_text_and_no_plain_hash(unit):
    import hashlib

    turn = unit.turn(subjects=(CONTACT,))
    stored = repr((unit.store.events, unit.store.payload_rows, unit.store.share_rows, unit.store.key_rows)).encode()
    stored += b"".join(bytes(row["ciphertext"]) for row in unit.store.payload_rows.values())
    for secret in (QUESTION, ANSWER, support.MARKER, "Cobalt", "0.045"):
        assert secret.encode() not in stored, secret
    for text in (QUESTION, ANSWER):
        digest = hashlib.sha256(text.encode()).digest()
        for form in (digest, digest.hex().encode(), support.base64.urlsafe_b64encode(digest).rstrip(b"=")):
            assert form not in stored
    answer = next(row for row in unit.store.payload_rows.values() if row["kind"] == "answer")
    shares = {row["subject_id"] for row in unit.store.share_rows if row["payload_id"] == answer["payload_id"]}
    assert shares == {ALICE, CONTACT}  # the asker, and the person the envelope names
    assert turn.receipt["answer_hmac"] == answer["content_hmac"]


def test_case_16_payload_with_two_subjects_needs_both_shares():
    import os

    from app import crypto

    master = os.urandom(32)
    alice, alice_wrapped = crypto.new_subject_key(master, ALICE)
    contact, _ = crypto.new_subject_key(master, CONTACT)
    assert crypto.open_subject_key(master, ALICE, alice_wrapped) == alice
    with pytest.raises(crypto.Unreadable):
        crypto.open_subject_key(master, BOB, alice_wrapped)  # bound to its subject
    sealed = crypto.seal_payload("pay_1", QUESTION.encode(), {ALICE: alice, CONTACT: contact})
    assert set(sealed.shares) == {ALICE, CONTACT} and QUESTION.encode() not in sealed.ciphertext
    keys = {ALICE: alice, CONTACT: contact}
    assert crypto.open_payload("pay_1", sealed.ciphertext, sealed.nonce, sealed.shares, keys) == QUESTION.encode()
    for alone in (ALICE, CONTACT):
        with pytest.raises(crypto.Unreadable):  # either share alone does not decrypt
            crypto.open_payload("pay_1", sealed.ciphertext, sealed.nonce, {alone: sealed.shares[alone]}, keys)
    with pytest.raises(crypto.Unreadable) as erased:
        crypto.open_payload("pay_1", sealed.ciphertext, sealed.nonce, sealed.shares, {ALICE: alice, CONTACT: None})
    assert erased.value.reason == "erased"
    with pytest.raises(crypto.Unreadable):  # bound to its payload id
        crypto.open_payload("pay_2", sealed.ciphertext, sealed.nonce, sealed.shares, keys)
    never_readable = crypto.seal_payload("pay_3", b"text", {ALICE: alice, CONTACT: None})
    assert never_readable.shares[CONTACT].data == b""
    with pytest.raises(crypto.Unreadable):
        crypto.open_payload("pay_3", never_readable.ciphertext, never_readable.nonce, never_readable.shares, keys)


# ------------------------------------------------------------------ the receipt's queries (cases 36, 37; branch 45)

RECEIPT = {"engine": "neo4j", "engine_version": "5.26.35", "gds_version": "2.13.16", "slot_identity": "neo4j-slot-03",
           "seed": 42, "completion_state": "stopped", "steps_reached": 3,
           "caps": {"budget_seconds": 20, "node_cap": 5000, "size_rule": {"max_nodes": 17728, "max_relationships": 62520}}}


def test_case_36_the_receipt_says_how_each_query_was_computed(h):
    token, claims = h.creds.session(sub=ALICE, wall_scope="eu-m001")
    asked = h.question(token)
    opened, closed, envelope = h.query(token, claims, receipt=RECEIPT)
    filed = h.file(token, h.answer_body(asked["event_id"], [envelope]))
    assert filed.status_code == 201, filed.text
    [entry] = filed.json()["queries"]
    assert entry == {"envelope_id": envelope["body"]["envelope_id"], "operation": "risk/fund_holding_weight",
                     "kind": "graph", **RECEIPT}
    again = h.call("ask-service", "GET", f"/v1/receipts/{filed.json()['answer_ref']}", session=token).json()
    assert again["queries"] == filed.json()["queries"]


def test_case_36_a_caps_object_four_levels_deep_is_refused(h):
    token, claims = h.creds.session(sub=ALICE, wall_scope="eu-m001")
    deep = dict(RECEIPT, caps={"size_rule": {"max": {"nodes": {"n": 1}}}})
    with pytest.raises(AssertionError) as refused:
        h.query(token, claims, receipt=deep)  # the harness asserts 201; audit-service answers 422
    assert "fields_not_content_free" in str(refused.value)


def test_case_37_a_query_recorded_before_branch_45_gives_null_members(h):
    turn = h.turn()
    [entry] = turn.receipt["queries"]
    assert entry["envelope_id"] == turn.envelope["body"]["envelope_id"] and entry["kind"] == "graph"
    assert entry["operation"] == "risk/fund_holding_weight"
    assert all(entry[name] is None for name in ("engine", "engine_version", "gds_version", "slot_identity", "seed",
                                                "caps", "steps_reached", "completion_state"))
