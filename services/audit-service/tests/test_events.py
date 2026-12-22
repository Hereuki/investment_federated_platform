"""POST /v1/events: the chain, the callers, the credentials, the pairs, fields and payloads.

Case numbers: docs/contracts/api/audit-service.md, section 10 ("case NN");
docs/test-plans/audit-service.md ("AUD-NN"). Tests with the fixture `h` run in both forms.
"""

import calendar
import secrets
import time

import pytest

import support
from support import ALICE, OUTSIDER, new_id

WINDOW = {"window_id": "w-1", "topic": "ticks.eu", "partition": 0, "first_offset": 1, "last_offset": 9,
          "ticks_read": 9, "ticks_stored": 9, "ticks_duplicate": 0, "ticks_rejected": 0}
RELEASE = {"release": "sha256:" + "ab" * 32, "ontology_version": "1.4.0", "compiler_version": "0.9.1",
           "parts": {"policy": "sha256:" + "cd" * 32}, "contract_versions": {"risk": "1.0.0"}}


def forged_assertion(h, identity, method="POST", path="/v1/events", key_of=None, kid=None, **changes):
    """An assertion built by hand, so that a single claim can be wrong."""
    from ifp_common import _jws
    from ifp_common.assertion import TYP

    now = int(time.time())
    claims = {"iss": identity, "aud": "audit-service", "cell": "eu", "iat": now, "exp": now + 60,
              "jti": secrets.token_hex(16), "mth": method, "pth": path}
    claims.update(changes)
    key = support.private_key(h.creds.root, key_of or identity, "assertion")
    return _jws.encode(TYP, kid or f"eu.{identity}.assertion", claims, key)


# ------------------------------------------------------------------ the chain


def test_case_01_three_events_seq_hash_and_zero_prev_hash(unit):
    from ifp_common import hashes

    from app import verify

    first = unit.rows()[0]  # the service's own release.loaded, written at start
    assert first["seq"] == 1 and bytes(first["prev_hash"]) == bytes(32)
    start = first["seq"]
    stored = [unit.stored("tick-ingest", "tick.window", fields=WINDOW) for _ in range(3)]
    assert [one["seq"] for one in stored] == [start + 1, start + 2, start + 3]
    rows = unit.rows()
    for before, row in zip(rows, rows[1:]):
        assert bytes(row["prev_hash"]) == bytes(before["hash"])
        expected = hashes.chain_hash(unit.keys.chain, bytes(before["hash"]), verify.chain_event(row))
        assert bytes(row["hash"]).hex() == expected
    assert set(verify.chain_event(rows[-1])) == set(hashes.CHAIN_EVENT_KEYS)


def test_aud_01_hundred_events_from_different_services_verify_reports_intact(h):
    writers = [("tick-ingest", "tick.window", WINDOW), ("catalog-api", "release.loaded", RELEASE),
               ("projection-builder", "build.started", {"request_id": "r-1", "projection": "risk"}),
               ("registry-api", "build.switched", {"projection": "risk", "slot_no": 3, "rollback": False}),
               ("session-service", "session.refused", {"kind": "agent", "policy_reasons": ["no_role"]})]
    seqs, hashes_seen = [], []
    for number in range(100):
        service, event_type, fields = writers[number % len(writers)]
        extra = {"outcome": "refused", "reason_code": "policy_refused"} if event_type == "session.refused" else {}
        seqs.append(h.stored(service, event_type, fields=fields, **extra)["seq"])
    assert seqs == sorted(set(seqs))
    if h.mode == "unit":
        rows = h.rows()
        assert [row["seq"] for row in rows] == list(range(1, len(rows) + 1))
        assert all(bytes(row["prev_hash"]) == bytes(before["hash"]) for before, row in zip(rows, rows[1:]))
        hashes_seen = [bytes(row["hash"]) for row in rows]
        assert len(set(hashes_seen)) == len(hashes_seen)
    h.intact()


def test_event_time_and_event_id_are_set_by_the_service_not_the_caller(h):
    for extra in ({"event_id": new_id("evt")}, {"event_time": "2001-01-01T00:00:00Z"}, {"seq": 1},
                  {"service": "ask-service"}):
        assert h.code(h.event("tick-ingest", "tick.window", fields=WINDOW, **extra)) == (422, "validation_failed")
    stored = h.stored("tick-ingest", "tick.window", fields=WINDOW)
    seen = h.seen(stored["event_id"])
    assert seen["service"] == "tick-ingest" and seen["actor"] == "service:tick-ingest"
    assert abs(time.time() - calendar.timegm(time.strptime(seen["event_time"], "%Y-%m-%dT%H:%M:%SZ"))) < 120


# ------------------------------------------------------------------ callers (case 6, 7; AUD-05)


def refused_event(h, response, status, code):
    """The refusal has the code, and its audit_ref is a call.refused event with that code."""
    assert h.code(response) == (status, code)
    ref = response.json()["error"]["audit_ref"]
    assert ref is not None
    seen = h.seen(ref)
    assert (seen["event_type"], seen["outcome"], seen["reason_code"]) == ("call.refused", "refused", code)
    assert seen["service"] == "audit-service" and seen["fields"]["path"] == "/v1/events"
    return seen


def test_case_06_aud_05_no_assertion_is_refused_and_audited(h):
    refused_event(h, h.event("tick-ingest", "tick.window", fields=WINDOW, assertion=None), 401, "assertion_missing")


def test_case_06_bad_assertion_is_refused_and_audited(h):
    refused_event(h, h.event("tick-ingest", "tick.window", fields=WINDOW, assertion="not-a-token"),
                  401, "assertion_invalid")


def test_case_06_assertion_of_the_other_cell_is_refused_and_audited(h):
    other_cell_claim = forged_assertion(h, "tick-ingest", cell="us")
    refused_event(h, h.event("tick-ingest", "tick.window", fields=WINDOW, assertion=other_cell_claim), 403, "wrong_cell")
    other_cell_key = forged_assertion(h, "tick-ingest", kid="us.tick-ingest.assertion")
    assert h.code(h.event("tick-ingest", "tick.window", fields=WINDOW, assertion=other_cell_key))[0] in (401, 403)


def test_forged_assertion_signed_with_another_service_key_is_refused(h):
    forged = forged_assertion(h, "session-service", key_of="tick-ingest")
    refused_event(h, h.event("session-service", "session.refused", outcome="refused", reason_code="x",
                             assertion=forged), 401, "assertion_invalid")


def test_replayed_assertion_is_refused_the_second_time(h):
    assertion = h.creds.assertion("tick-ingest", "POST", "/v1/events")
    assert h.event("tick-ingest", "tick.window", fields=WINDOW, assertion=assertion).status_code == 201
    refused_event(h, h.event("tick-ingest", "tick.window", fields=WINDOW, assertion=assertion), 401, "assertion_replayed")


def test_assertion_for_another_path_method_or_audience_is_refused(h):
    for assertion, code in (
            (h.creds.assertion("tick-ingest", "POST", "/v1/answers"), "assertion_invalid"),
            (h.creds.assertion("tick-ingest", "GET", "/v1/events"), "assertion_invalid"),
            (h.creds.assertion("tick-ingest", "POST", "/v1/events", audience="audit-anchor"), "assertion_wrong_audience"),
            (forged_assertion(h, "tick-ingest", iat=int(time.time()) - 600, exp=int(time.time()) - 540), "assertion_expired")):
        assert h.code(h.event("tick-ingest", "tick.window", fields=WINDOW, assertion=assertion)) == (401, code)


def test_aud_05_caller_not_on_the_list_is_refused_on_every_path(h):
    seen = refused_event(h, h.event(OUTSIDER, "tick.window", fields=WINDOW), 403, "caller_not_allowed")
    assert seen["fields"]["caller"] == OUTSIDER
    token = h.creds.session()[0]
    for method, path in (("POST", "/v1/answers"), ("GET", "/v1/receipts/" + new_id("evt")),
                         ("GET", "/v1/answers/" + new_id("evt")), ("GET", "/v1/events"),
                         ("GET", "/v1/events/" + new_id("evt")), ("POST", "/v1/erasures")):
        for caller in (OUTSIDER, "tick-ingest"):
            response = h.call(caller, method, path, session=token, json={} if method == "POST" else None)
            assert h.code(response) == (403, "caller_not_allowed"), (method, path, caller)


def test_aud_05_malformed_event_is_refused(h):
    bodies = [b"", b"{", b"[]", b'"text"', b'{"event_type": 7}', b'{"event_type": "Tick.Window"}', b"{}",
              b'{"event_type": "tick.window", "outcome": "fine"}',
              b'{"event_type": "tick.window", "outcome": "error"}',
              b'{"event_type": "tick.window", "reason_code": "Not A Code"}',
              b'{"event_type": "tick.window", "ids": {"colour": "red"}}',
              b'{"event_type": "tick.window", "ids": {"session_id": "ses_short"}}',
              b'{"event_type": "tick.window", "ids": {"actor": "somebody"}}',
              b'{"event_type": "tick.window", "fields": []}',
              b'{"event_type": "tick.window", "pair_of": "evt_' + b"0" * 32 + b'"}',
              b'{"event_type": "tick.window", "idempotency_key": "abc"}',
              b'{"event_type": "tick.window", "payloads": [{"kind": "novel", "text": "x"}]}',
              b'{"event_type": "tick.window", "payloads": [{"kind": "question", "text": "x", "json": 1}]}',
              b'{"event_type": "tick.window", "payloads": [{"kind": "question", "json": 1.5}]}',
              b'{"event_type": "tick.window", "payloads": [{"kind": "question", "text": "x", "subjects": ["Zed"]}]}',
              b'{"event_type": "tick.window", "unknown": 1}']
    for body in bodies:
        response = h.call("tick-ingest", "POST", "/v1/events", content=body,
                          headers={"Content-Type": "application/json"})
        assert h.code(response) == (422, "validation_failed"), body
        assert response.json()["error"]["audit_ref"] is None


def test_case_07_caller_may_not_write_this_event_type(h):
    response = h.event("projection-builder", "restriction.added", fields={"restriction_id": "r1", "entity_count": 2})
    assert h.code(response) == (403, "event_type_not_allowed")
    assert h.code(h.event("tick-ingest", "session.opened")) == (403, "event_type_not_allowed")
    assert h.code(h.event("query-api", "question.received")) == (403, "event_type_not_allowed")
    for own in ("answer.filed", "erasure.done", "anchor.written"):
        for caller in ("ask-service", "oversight-service", "session-service"):
            assert h.code(h.event(caller, own)) == (403, "event_type_not_allowed")
    assert h.code(h.event("tick-ingest", "model.opened")) == (422, "event_type_unknown")


def test_event_types_table_names_every_type_of_the_contract():
    from app import eventtypes

    data_model_list = """release.loaded call.refused question.received session.opened session.refused
        session.closed run.opened run.closed model.call.opened model.call.closed query.opened query.closed
        answer.filed answer.reopened feedback.recorded build.requested build.started build.published
        build.switched build.failed build.retired ingest.batch.opened ingest.batch.closed tick.window
        approval.requested approval.decided approval.refused restriction.added restriction.removed
        erasure.done anchor.written""".split()
    assert sorted(eventtypes.WRITERS) == sorted(data_model_list) and len(data_model_list) == 31
    assert len(eventtypes.CALLERS) == 13
    for closed, opened in eventtypes.OPENED_OF.items():
        assert set(eventtypes.WRITERS[closed].values()) == {eventtypes.A}
        assert set(eventtypes.WRITERS[closed]) == set(eventtypes.WRITERS[opened])
    for caller in eventtypes.CALLERS:
        assert eventtypes.credential("release.loaded", caller) == eventtypes.A
        assert eventtypes.credential("call.refused", caller) == eventtypes.A


# ------------------------------------------------------------------ session tokens (case 8, 9)


def opened_body():
    return {"ids": {"operation": "risk/fund_holding_weight"}, "fields": {"surface": "rest"}}


def test_case_08_query_opened_needs_a_valid_session_token(h):
    assert h.code(h.event("query-api", "query.opened", **opened_body())) == (401, "session_missing")
    expired = h.creds.session(age=400, lifetime=300)[0]
    assert h.code(h.event("query-api", "query.opened", session=expired, **opened_body())) == (401, "session_expired")
    elsewhere = h.creds.session(audience=("query-api",))[0]
    assert h.code(h.event("query-api", "query.opened", session=elsewhere, **opened_body())) \
        == (403, "session_wrong_audience")


def test_forged_or_foreign_session_token_is_refused(h):
    claims = h.creds.session_claims()
    cases = {
        "signed with another key": h.creds.sign_session(claims, signer="query-api"),
        "an assertion as a session": h.creds.assertion("session-service", "POST", "/v1/events"),
        "wall scope that is not registered": h.creds.sign_session(h.creds.session_claims(wall_scope="eu-m999")),
        "walls of another scope": h.creds.sign_session(h.creds.session_claims(walls=["m002"])),
        "two wall scopes": h.creds.sign_session(h.creds.session_claims(wall_scope="eu-m001,eu-m002")),
        "wall scope of the other cell": h.creds.sign_session(h.creds.session_claims(wall_scope="us-m001")),
        "garbage": "a.b.c",
    }
    for name, token in cases.items():
        assert h.code(h.event("query-api", "query.opened", session=token, **opened_body())) \
            == (401, "session_invalid"), name
    other_cell = h.creds.sign_session(h.creds.session_claims(cell="us", region="US", wall_scope="us-m001"))
    assert h.code(h.event("query-api", "query.opened", session=other_cell, **opened_body())) == (403, "wrong_cell")
    assert h.code(h.call("query-api", "POST", "/v1/events", json={"event_type": "query.opened"},
                         headers={"Authorization": "Basic abc"})) == (401, "session_invalid")


def test_case_09_ids_that_differ_from_the_token_are_refused(h):
    token, claims = h.creds.session()
    for ids in ({"wall_scope": "eu-m002"}, {"actor": support.BOB}, {"session_id": new_id("ses")},
                {"turn_id": new_id("trn")}, {"run_id": new_id("run")}, {"conversation_id": new_id("cnv")}):
        assert h.code(h.event("query-api", "query.opened", session=token, ids=ids)) == (422, "ids_conflict"), ids
    same = h.stored("query-api", "query.opened", session=token,
                    ids={"wall_scope": "eu-m001", "session_id": claims["sid"], "operation": "risk/x"})
    seen = h.seen(same["event_id"])
    assert (seen["actor"], seen["session_id"], seen["run_id"], seen["turn_id"], seen["conversation_id"],
            seen["wall_scope"], seen["operation"]) == (ALICE, claims["sid"], claims["run"], claims["trn"],
                                                       claims["cnv"], "eu-m001", "risk/x")


# ------------------------------------------------------------------ pairs (case 10, 11)


def test_case_10_closed_events(h):
    token, claims = h.creds.session()
    opened = h.stored("query-api", "query.opened", session=token, **opened_body())["event_id"]
    assert h.code(h.event("query-api", "query.closed", pair_of=new_id("evt"))) == (422, "pair_not_found")
    assert h.code(h.event("steward-query", "query.closed", pair_of=opened)) == (422, "pair_not_found")
    run = h.stored("llm-gateway", "run.opened", session=token)["event_id"]
    assert h.code(h.event("query-api", "query.closed", pair_of=run)) == (422, "pair_not_found")
    assert h.code(h.event("llm-gateway", "model.call.closed", pair_of=run)) == (422, "pair_not_found")
    assert h.code(h.event("query-api", "query.closed", pair_of=opened, ids={"operation": "risk/other"})) \
        == (422, "ids_conflict")
    assert h.code(h.event("query-api", "query.closed", pair_of=opened, ids={"turn_id": new_id("trn")})) \
        == (422, "ids_conflict")
    build = "b_" + secrets.token_hex(16)
    closed = h.stored("query-api", "query.closed", pair_of=opened, ids={"build_id": build}, outcome="error",
                      reason_code="slot_unavailable")
    assert h.code(h.event("query-api", "query.closed", pair_of=opened)) == (409, "pair_already_closed")
    seen = h.seen(closed["event_id"])
    assert (seen["pair_of"], seen["build_id"], seen["operation"], seen["actor"], seen["wall_scope"],
            seen["session_id"], seen["outcome"]) == (opened, build, "risk/fund_holding_weight", ALICE, "eu-m001",
                                                     claims["sid"], "error")
    assert h.seen(opened)["closed_by"] == closed["event_id"]

    sid = new_id("ses")
    session_opened = h.stored("session-service", "session.opened",
                              ids={"session_id": sid, "actor": ALICE, "wall_scope": "eu-m001"}, fields={"kind": "agent"})
    assert h.code(h.event("session-service", "session.closed", ids={"session_id": new_id("ses")},
                          reason_code="expired")) == (422, "pair_not_found")
    by_session = h.stored("session-service", "session.closed", ids={"session_id": sid}, reason_code="expired")
    assert h.seen(by_session["event_id"])["pair_of"] == session_opened["event_id"]
    assert h.code(h.event("session-service", "session.closed", ids={"session_id": sid}, reason_code="expired")) \
        == (409, "pair_already_closed")


def test_case_11_closed_event_needs_no_session_and_copies_the_ids(h):
    token, claims = h.creds.session(lifetime=2)
    opened = h.stored("llm-gateway", "model.call.opened", session=token, ids={"decision_id": "d-1"},
                      fields={"step_no": 1}, payloads=[{"kind": "prompt", "json": {"messages": ["a prompt"]}}])
    time.sleep(8)  # the token has expired (5 seconds of leeway)
    assert h.code(h.event("llm-gateway", "model.call.opened", session=token)) == (401, "session_expired")
    closed = h.stored("llm-gateway", "model.call.closed", pair_of=opened["event_id"], session=token,
                      fields={"step_no": 1, "output_tokens": 12},
                      payloads=[{"kind": "response", "json": {"text": "a response"}}])
    seen = h.seen(closed["event_id"])
    assert (seen["actor"], seen["session_id"], seen["run_id"], seen["turn_id"], seen["wall_scope"],
            seen["decision_id"]) == (ALICE, claims["sid"], claims["run"], claims["trn"], "eu-m001", "d-1")
    assert seen["payloads"][0]["kind"] == "response" and seen["payloads"][0]["readable"] is True


# ------------------------------------------------------------------ fields and payloads (case 12 to 15)


@pytest.mark.parametrize("fields", [
    {"note": "this is a sentence a person typed"}, {"ratio": 0.5}, {"text": "x" * 300},
    {"a": {"b": {"c": {"d": {"e": 1}}}}}, {"a key with spaces": 1}, {"list": ["fine", "not fine at all"]},
    {"big": ["x" * 200] * 50}, {"tab": "a\tb"}, {"newline": "a\nb"},
])
def test_case_12_fields_must_be_content_free(h, fields):
    assert h.code(h.event("tick-ingest", "tick.window", fields=fields)) == (422, "fields_not_content_free")


def test_case_12_fields_may_hold_counts_codes_and_identifiers(h):
    fields = {"count": 3, "flag": True, "none": None, "code": "a_b", "id": "evt_1/x@y+z=1,2#3:4.5-6",
              "list": [1, "two", None], "nested": {"deep": {"deeper": [1]}}, "decimal": "0.045"}
    stored = h.stored("tick-ingest", "tick.window", fields=fields)
    assert h.seen(stored["event_id"])["fields"] == fields


def test_case_13_payload_needs_a_person_or_system_as_actor(h):
    payloads = [{"kind": "parameters", "json": {"a": 1}}]
    assert h.code(h.event("tick-ingest", "tick.window", payloads=payloads)) == (422, "payload_needs_subject")
    assert h.code(h.event("ingest-batch", "ingest.batch.opened", ids={"actor": "service:ingest-batch"},
                          payloads=payloads)) == (422, "payload_needs_subject")
    system = h.stored("registry-api", "build.requested", ids={"actor": "system:sys-ledger"}, payloads=payloads)
    assert h.seen(system["event_id"])["payloads"][0]["readable"] is True


def test_case_14_payload_over_the_limit_and_too_many_payloads(h):
    token = h.creds.session()[0]
    big = [{"kind": "question", "text": "x" * (1048576 + 1)}]
    assert h.code(h.event("ask-service", "question.received", session=token, payloads=big)) == (413, "payload_too_large")
    many = [{"kind": "question", "text": "x"}] * 17
    assert h.code(h.event("ask-service", "question.received", session=token, payloads=many)) == (413, "payload_too_large")
    edge = h.stored("ask-service", "question.received", session=token,
                    payloads=[{"kind": "question", "text": "x" * 1048576}])
    assert h.seen(edge["event_id"])["payloads"][0]["byte_length"] == 1048576


def test_case_15_same_idempotency_key_twice_is_one_event(h):
    key = secrets.token_hex(16)
    token, claims = h.creds.session()
    first = h.event("ask-service", "question.received", session=token, idempotency_key=key,
                    payloads=[{"kind": "question", "text": support.QUESTION}])
    again = h.event("ask-service", "question.received", session=token, idempotency_key=key,
                    payloads=[{"kind": "question", "text": support.QUESTION}])
    assert first.status_code == again.status_code == 201 and first.json() == again.json()
    assert len(h.found(session_id=claims["sid"], event_type="question.received")) == 1
    other_caller = h.stored("tick-ingest", "tick.window", fields=WINDOW, idempotency_key=key)
    assert other_caller["event_id"] != first.json()["event_id"]
    refused = h.event("tick-ingest", "tick.window", fields={"a": 0.5}, idempotency_key=secrets.token_hex(16))
    assert refused.status_code == 422


def test_aud_13_release_loaded_from_three_services_keeps_each_fingerprint(h):
    refs = {}
    for service in ("catalog-api", "llm-gateway", "query-api"):
        fields = dict(RELEASE, release="sha256:" + secrets.token_hex(32))
        refs[service] = (h.stored(service, "release.loaded", fields=fields)["event_id"], fields)
    for service, (event_id, fields) in refs.items():
        seen = h.seen(event_id)
        assert (seen["service"], seen["event_type"], seen["fields"]) == (service, "release.loaded", fields)
    # A later decision event can refer to it: an event id is an identifier, so it may go into fields.
    later = h.stored("registry-api", "build.switched", fields={"release_event": refs["catalog-api"][0]})
    assert h.seen(later["event_id"])["fields"]["release_event"] == refs["catalog-api"][0]


def test_case_35_own_release_loaded_exists_after_the_start(h):
    own = h.found(service="audit-service", event_type="release.loaded")
    assert own and own[-1]["actor"] == "service:audit-service"
    assert set(own[-1]["fields"]) == {"release", "ontology_version", "compiler_version", "parts", "contract_versions"}


# ------------------------------------------------------------------ ids without a session token (review m4, m5)


def test_m4_a_service_cannot_name_another_service_as_the_actor(h):
    refused = h.event("tick-ingest", "tick.window", fields=WINDOW, ids={"actor": "service:registry-api"})
    assert h.code(refused) == (422, "ids_conflict")
    own = h.stored("tick-ingest", "tick.window", fields=WINDOW, ids={"actor": "service:tick-ingest"})
    assert h.seen(own["event_id"])["actor"] == "service:tick-ingest"
    # A person or a system as the actor is what several event types need (session.opened, feedback.recorded).
    person = h.stored("ask-service", "feedback.recorded", ids={"actor": support.BOB}, fields={"rating": 1})
    assert h.seen(person["event_id"])["actor"] == support.BOB
    # A closed event takes its actor from the opened event: naming another one is refused as before.
    opened = h.stored("ingest-batch", "ingest.batch.opened", fields={"batch_id": "b-1"})
    assert h.code(h.event("ingest-batch", "ingest.batch.closed", pair_of=opened["event_id"],
                          ids={"actor": "service:registry-api"})) == (422, "ids_conflict")
    assert h.event("ingest-batch", "ingest.batch.closed", pair_of=opened["event_id"]).status_code == 201


def test_the_contracts_name_the_requesting_service_as_actor_in_three_cases(h):
    """registry-api writes build.requested for first-builds and projection-builder; session-service
    writes the session events of a build-test session with actor service:projection-builder
    (api/registry-api.md 5.6; api/session-service.md 7). Nothing else widens."""
    fields = {"request_id": "req_" + "1" * 32, "projection": "risk", "time_mode": "latest"}
    for actor in ("service:first-builds", "service:projection-builder"):
        stored = h.stored("registry-api", "build.requested", fields=fields, ids={"actor": actor})
        assert h.seen(stored["event_id"])["actor"] == actor
    assert h.code(h.event("registry-api", "build.requested", fields=fields,
                          ids={"actor": "service:query-api"})) == (422, "ids_conflict")
    assert h.code(h.event("registry-api", "build.switched", fields={"build_id": "x"},
                          ids={"actor": "service:projection-builder"})) == (422, "ids_conflict")
    opened = h.event("session-service", "session.opened", fields={"kind": "build_test"},
                     ids={"actor": "service:projection-builder", "session_id": "ses_" + "2" * 32})
    assert opened.status_code == 201, opened.text
    assert h.code(h.event("session-service", "session.opened", fields={"kind": "build_test"},
                          ids={"actor": "service:ask-service", "session_id": "ses_" + "3" * 32})) == \
        (422, "ids_conflict")


def test_m5_a_wall_scope_without_a_session_token_must_be_registered_for_this_cell(h):
    fields = {"request_id": "r-1", "projection": "risk"}
    for scope in ("us-m001", "eu-nowhere", "eu", "m001"):
        refused = h.event("projection-builder", "build.started", fields=fields, ids={"wall_scope": scope})
        assert h.code(refused) == (422, "validation_failed"), scope
    for scope in ("eu-m001", "eu-public", "eu-all"):
        stored = h.stored("projection-builder", "build.started", fields=fields, ids={"wall_scope": scope})
        assert h.seen(stored["event_id"])["wall_scope"] == scope
    assert h.seen(h.stored("projection-builder", "build.started", fields=fields)["event_id"])["wall_scope"] is None


def test_m5_a_registered_wall_scope_of_the_other_cell_is_refused_and_missing_policy_data_refuses(unit):
    from ifp_common.walls import WallScopes

    data = {"ifp": {"walls": {"m001": {"cell": "eu"}, "u001": {"cell": "us"}}, "wall_scopes": {
        "eu-m001": {"cell": "eu", "slug": "m001", "region": "EU", "walls": ["m001"]},
        "us-u001": {"cell": "us", "slug": "u001", "region": "US", "walls": ["u001"]}}}}
    unit.trail._wall_scopes = WallScopes.from_policy_data(data)
    fields = {"request_id": "r-1", "projection": "risk"}
    assert unit.code(unit.event("projection-builder", "build.started", fields=fields, ids={"wall_scope": "us-u001"})) \
        == (422, "validation_failed")
    assert unit.event("projection-builder", "build.started", fields=fields, ids={"wall_scope": "eu-m001"}).status_code == 201
    # No scopes given: the policy data of the image (generated/policy/data.json, real since
    # branch 07): a scope of this cell is registered, one of the other cell or none is refused.
    unit.trail._wall_scopes = None
    assert unit.event("projection-builder", "build.started", fields=fields, ids={"wall_scope": "eu-m001"}).status_code \
        == 201
    for scope in ("us-m001", "eu-nowhere"):
        assert unit.code(unit.event("projection-builder", "build.started", fields=fields, ids={"wall_scope": scope})) \
            == (422, "validation_failed")
    assert unit.event("projection-builder", "build.started", fields=fields).status_code == 201
