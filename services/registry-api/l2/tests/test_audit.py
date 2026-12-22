"""Write or refuse (api/registry-api.md, section 6; contract test 17), against a stand-in for
audit-service that follows api/audit-service.md, 5.1, and can be told to fail.

The audited changes are: a restriction added or removed, a standing build requested, a
switch. For each: if the event cannot be written, the answer is 503 audit_unavailable and
not one row of the registry differs from before.
"""

import threading
import time

import httpx
import pytest

import reg
from test_restrictions import ISSUER, add, remove

IN_TRANSACTION = ("SELECT count(*) AS n FROM pg_stat_activity WHERE usename = 'registry_app' "
                  "AND application_name = 'registry-api' AND state = 'idle in transaction'")


def open_transactions() -> int:
    """Connections of the service that are inside a transaction and wait. Asked as
    registry_app: a role sees the state of its own sessions only."""
    return reg.sql(IN_TRANSACTION, user="registry_app")[0]["n"]


def _switch_ready():
    """An old build live and a new one tested: (old build id, new claim answer)."""
    old = reg.make_live("risk", "eu-m001")["build"]["build_id"]
    testing = reg.to_testing("risk", "eu-m001", reason="age")
    return old, testing


def _restriction():
    made = add(ISSUER)
    assert made.status_code == 201
    return made.json()["restriction_id"]


# name -> (prepare() -> context, change(context) -> response, the event type)
CHANGES = {
    "add a restriction": (lambda: None, lambda _: add([{"class": "ifp:Issuer", "id": "ISS-GL-0099"}]),
                          "restriction.added"),
    "remove a restriction": (_restriction, remove, "restriction.removed"),
    "queue a standing build": (lambda: None, lambda _: reg.queue_standing("client", "eu-m002"), "build.requested"),
    "switch": (_switch_ready, lambda ready: reg.publish(ready[1]["build_id"], reg.manifest_of(ready[1])),
               "build.switched"),
}


@pytest.mark.parametrize("mode", ["unavailable", "refuse"])
@pytest.mark.parametrize("name", sorted(CHANGES))
def test_contract_17_no_state_change_without_its_audit_event(name, mode):
    prepare, change, event_type = CHANGES[name]
    context = prepare()
    before, events = reg.dump(), reg.audit_events()
    reg.audit_mode(mode)
    answer = change(context)
    assert (answer.status_code, reg.code(answer)) == (503, "audit_unavailable"), answer.text
    assert reg.dump() == before
    assert reg.audit_events() == events
    assert open_transactions() == 0
    if name == "switch":
        assert reg.resolve("risk", "eu-m001").json()["build"]["build_id"] == context[0]  # the old build still answers
    # the audit service is back: the same change is made, with exactly one event
    reg.audit_mode("ok")
    answer = change(context)
    assert answer.status_code in (200, 201), answer.text
    assert reg.dump() != before
    new = reg.audit_events()[len(events):]
    assert [event["event_type"] for event in new] == [event_type]
    assert new[0]["event_id"] == answer.json()["audit_ref"]


@pytest.mark.slow
def test_an_audit_service_that_does_not_answer_refuses_the_switch_and_frees_the_database():
    """The event is awaited for two tries of 5 seconds. Then the transaction is rolled back,
    its locks are gone, and the other instance can still work on the same build."""
    old, testing = _switch_ready()
    before = reg.dump()
    reg.audit_mode("hang", ["build.switched"])
    started = time.monotonic()
    answer = reg.publish(testing["build_id"], reg.manifest_of(testing))
    waited = time.monotonic() - started
    assert (answer.status_code, reg.code(answer)) == (503, "audit_unavailable")
    assert 9 < waited < 25
    assert reg.dump() == before
    assert open_transactions() == 0
    assert reg.resolve("risk", "eu-m001").json()["build"]["build_id"] == old
    reg.audit_mode("ok")
    assert reg.publish(testing["build_id"], reg.manifest_of(testing), base=reg.TWIN).status_code == 200


def test_reads_go_on_while_a_switch_waits_for_its_audit_event():
    """While the switch is not committed (the event is not written yet), every reader gets the
    old build - from both instances. After it, the new one."""
    old, testing = _switch_ready()
    reg.audit_mode("hold", ["build.switched"])
    result = {}

    def switch():
        with httpx.Client(base_url=reg.TWIN, timeout=60) as client:
            manifest = reg.manifest_of(testing)
            path = f"/v1/builds/{testing['build_id']}/publish"
            result["answer"] = client.post(
                path, json={"manifest": manifest, "manifest_sha256": reg.sha256_of(manifest)},
                headers={"X-IFP-Assertion": reg.assertion("projection-builder", "POST", path)})

    thread = threading.Thread(target=switch)
    thread.start()
    try:
        deadline = time.monotonic() + 15
        while reg.audit_state()["held"] != 1:
            assert time.monotonic() < deadline, "the switch never asked for its audit event"
            time.sleep(0.05)
        # the switch has made its changes inside its transaction and waits for the event
        assert open_transactions() == 1
        for _ in range(50):
            for base in (reg.REGISTRY, reg.TWIN):
                assert reg.resolve("risk", "eu-m001", base=base).json()["build"]["build_id"] == old
                shown = reg.call("ask-service", "GET", "/v1/live-builds", params={"wall_scope": "eu-m001"}, base=base)
                assert [item["build_id"] for item in shown.json()["items"]] == [old]
        assert reg.sql("SELECT status FROM reg.build WHERE build_id = %s",
                       (testing["build_id"],))[0]["status"] == "testing"
    finally:
        reg.audit_release()
        thread.join(timeout=30)
    assert result["answer"].status_code == 200, result["answer"].text
    for base in (reg.REGISTRY, reg.TWIN):
        assert reg.resolve("risk", "eu-m001", base=base).json()["build"]["build_id"] == testing["build_id"]
    assert len(reg.audit_events("build.switched")) == 2


def test_an_event_whose_answer_was_lost_is_not_written_twice_and_the_change_is_made_once():
    """The stand-in stores the event and answers 503. The client repeats with the same
    idempotency key and is given the first answer: one event, one change."""
    old, testing = _switch_ready()
    reg.audit_mode("store_then_503", ["build.switched"], 1)
    answer = reg.publish(testing["build_id"], reg.manifest_of(testing))
    assert answer.status_code == 200, answer.text
    switched = [event for event in reg.audit_events("build.switched")
                if event["ids"]["build_id"] == testing["build_id"]]
    assert len(switched) == 1 and switched[0]["event_id"] == answer.json()["audit_ref"]
    assert reg.sql("SELECT count(*) AS n FROM reg.build WHERE status = 'live'")[0]["n"] == 1


def test_every_event_the_registry_writes_is_accepted_by_the_checks_of_the_audit_contract():
    """The stand-in refuses a body that is not the one of api/audit-service.md, 5.1 (unknown
    key, a field that is not content-free, an event type registry-api may not write). One of
    each event type is written here; each was stored."""
    reg.make_live("risk", "eu-m001")
    made = add(ISSUER).json()
    assert remove(made["restriction_id"]).status_code == 200
    assert reg.call("ask-service", "GET", "/v1/restrictions").status_code == 403
    assert reg.call("query-api", "POST", "/v1/build-requests",
                    json=reg.standing_body("risk", "eu-m001", by="query-api")).status_code == 403
    events = reg.audit_events()
    assert [event["event_type"] for event in events] == [
        "build.requested", "build.switched", "restriction.added", "restriction.removed", "call.refused",
        "call.refused"]
    assert all(event["service"] == "registry-api" for event in events)
    refused = events[-2:]
    assert [(event["fields"]["caller"], event["fields"]["path"], event["fields"]["method"]) for event in refused] == \
        [("ask-service", "/v1/restrictions", "GET"), ("query-api", "/v1/build-requests", "POST")]
    for event in events:
        assert "ISS-GL-0042" not in repr(event)


def test_the_stand_in_refuses_what_the_audit_contract_refuses():
    """So that the test above means something."""
    def post(body, identity="registry-api"):
        headers = {"X-IFP-Assertion": reg.assertion(identity, "POST", "/v1/events", audience="audit-service")}
        return httpx.post(reg.AUDIT + "/v1/events", json=body, headers=headers, timeout=10)

    good = {"event_type": "build.switched", "outcome": "ok", "reason_code": None, "pair_of": None,
            "ids": {"build_id": "b_" + "1" * 32}, "fields": {"slot_no": 1}, "payloads": [],
            "idempotency_key": "0" * 32}
    first = post(good)
    assert first.status_code == 201 and set(first.json()) == {"event_id", "seq", "event_time", "payload_refs"}
    assert post(good).json() == first.json() and len(reg.audit_events()) == 1  # a repeat appends nothing
    for body in (
        {**good, "idempotency_key": "1" * 32, "extra": 1},
        {**good, "idempotency_key": "2" * 32, "fields": {"note": "a sentence with spaces"}},
        {**good, "idempotency_key": "3" * 32, "ids": {"entity": "ISS-GL-0042"}},
        {**good, "idempotency_key": "4" * 32, "event_type": "query.opened"},
        {**good, "idempotency_key": "5" * 32, "outcome": "refused"},
    ):
        assert post(body).status_code == 422, body
    assert post({**good, "idempotency_key": "6" * 32}, identity="ask-service").status_code == 403
    no_assertion = httpx.post(reg.AUDIT + "/v1/events", json=good, timeout=10)
    assert no_assertion.status_code == 401
    for_registry = {"X-IFP-Assertion": reg.assertion("registry-api", "POST", "/v1/events")}  # wrong audience
    assert httpx.post(reg.AUDIT + "/v1/events", json=good, headers=for_registry, timeout=10).status_code == 401
    assert len(reg.audit_events()) == 1


def test_a_refused_caller_is_refused_also_when_the_refusal_cannot_be_audited():
    reg.audit_mode("unavailable")
    answer = reg.call("ask-service", "GET", "/v1/restrictions")
    assert (answer.status_code, reg.code(answer)) == (403, "caller_not_allowed")
    assert answer.json()["error"]["audit_ref"] is None
    # reads need no audit event
    assert reg.call("query-api", "GET", "/v1/restrictions").status_code == 200
    assert reg.call("ask-service", "GET", "/v1/live-builds", params={"wall_scope": "eu-m001"}).status_code == 200


def test_steps_that_are_not_audited_here_work_without_the_audit_service():
    """Claim, reserve, fail, release, retire and a person's request are audited by the builder
    and by query-api (api/audit-service.md, section 6), not by the registry."""
    reg.queue_standing("risk", "eu-m001")
    reg.audit_mode("unavailable")
    claimed = reg.claim()
    assert claimed.status_code == 200
    build_id = claimed.json()["build_id"]
    assert reg.reserve(build_id).status_code == 200
    assert reg.builder("POST", f"/v1/builds/{build_id}/fail",
                       json={"failure_code": "tests_failed", "step": "test"}).status_code == 200
    assert reg.builder("POST", "/v1/slots/1/release", json={}).status_code == 200
    assert reg.builder("POST", f"/v1/builds/{build_id}/retire", json={}).status_code == 200
    assert reg.queue_requested("risk", "eu-m001").status_code == 201


# ------------------------------------------------------------------ the same change, the same event


def _repeat_add():
    entities = [{"class": "ifp:Issuer", "id": "ISS-GL-0099"}]
    token = reg.approval("restriction_add", {"entities": entities})  # the caller holds one approval
    return lambda: add(entities, token=token)


def _repeat_remove():
    restriction_id = _restriction()
    token = reg.approval("restriction_remove", {"restriction_id": restriction_id})
    return lambda: remove(restriction_id, token=token)


def _repeat_switch():
    _, testing = _switch_ready()
    manifest = reg.manifest_of(testing)  # the builder repeats its publish with the manifest it has
    return lambda: reg.publish(testing["build_id"], manifest)


# name -> (prepare() -> the call to make, and to repeat exactly; the event type)
REPEATS = {
    "add a restriction": (_repeat_add, "restriction.added"),
    "remove a restriction": (_repeat_remove, "restriction.removed"),
    "queue a standing build": (lambda: (lambda: reg.queue_standing("client", "eu-m002")), "build.requested"),
    "switch": (_repeat_switch, "build.switched"),
}


@pytest.mark.parametrize("name", sorted(REPEATS))
def test_a_change_repeated_after_its_event_was_stored_and_the_answer_lost_has_one_event(name):
    """audit-service stores the event, and its answers do not arrive (or arrive too late): the
    change is rolled back and the caller gets 503. The trail now holds an event for a change
    that was not made. The caller repeats the call: the registry sends the same idempotency
    key, audit-service answers with the event it has, and the change is made. One change, one
    event, and the event names the row that exists."""
    prepare, event_type = REPEATS[name]
    change = prepare()
    before, events = reg.dump(), reg.audit_events()
    reg.audit_mode("answers_lost", [event_type])
    lost = change()
    assert (lost.status_code, reg.code(lost)) == (503, "audit_unavailable"), lost.text
    assert reg.dump() == before and open_transactions() == 0
    stored = reg.audit_events()[len(events):]
    assert [event["event_type"] for event in stored] == [event_type]  # stored once, by the two tries of the client
    again_lost = change()
    assert (again_lost.status_code, reg.code(again_lost)) == (503, "audit_unavailable")
    assert reg.audit_events()[len(events):] == stored and reg.dump() == before

    reg.audit_mode("ok")
    made = change()
    assert made.status_code in (200, 201), made.text
    assert reg.audit_events()[len(events):] == stored  # no second event
    answer = made.json()
    assert answer["audit_ref"] == stored[0]["event_id"]
    fields, ids = stored[0]["fields"], stored[0]["ids"]
    if name == "add a restriction":
        assert reg.sql("SELECT restriction_id, add_approval_id FROM reg.restriction WHERE reason_code IS NOT NULL "
                       "ORDER BY added_at DESC LIMIT 1") == [
            {"restriction_id": fields["restriction_id"], "add_approval_id": fields["approval_id"]}]
        assert answer["restriction_id"] == fields["restriction_id"]
    elif name == "remove a restriction":
        assert reg.sql("SELECT restriction_id FROM reg.restriction WHERE remove_approval_id = %s",
                       (fields["approval_id"],)) == [{"restriction_id": fields["restriction_id"]}]
    elif name == "queue a standing build":
        assert reg.sql("SELECT request_id FROM reg.build_request WHERE projection = 'client' "
                       "AND wall_scope = 'eu-m002'") == [{"request_id": fields["request_id"]}]
        assert answer["request_id"] == fields["request_id"] and answer["existing"] is False
    else:
        assert reg.sql("SELECT build_id FROM reg.build WHERE status = 'live'") == [{"build_id": ids["build_id"]}]
        assert answer["replaced"]["build_id"] == fields["previous_build_id"]


def test_the_next_request_for_the_same_standing_build_is_another_request_with_another_event():
    """The id of a standing request is derived from what is asked and from how many requests
    for the same build came before: equal for a repeat of a call that was rolled back, new
    for every request that follows one that was made."""
    seen = []
    for _ in range(3):
        queued = reg.queue_standing("risk", "eu-m001", reason="age", by="projection-builder")
        assert queued.status_code == 201, queued.text
        seen.append(queued.json())
        claimed = reg.claim().json()
        assert reg.builder("POST", f"/v1/builds/{claimed['build_id']}/fail",
                           json={"failure_code": "source_unavailable", "step": "select"}).status_code == 200
    other = reg.queue_standing("risk", "eu-m002").json()
    ids = [request["request_id"] for request in seen] + [other["request_id"]]
    assert len(set(ids)) == 4 and all(request_id.startswith("req_") and len(request_id) == 36 for request_id in ids)
    events = reg.audit_events("build.requested")
    assert [event["fields"]["request_id"] for event in events] == ids
    assert len({event["idempotency_key"] for event in events}) == 4


def test_two_rollbacks_of_the_same_build_are_two_switches_with_two_events():
    """The key of a switch event holds the generation of the slot the build was given: the
    same build made live again later, with the same manifest, is another switch."""
    first = reg.make_live("risk", "eu-m001")
    second = reg.make_live("risk", "eu-m001", reason="age")
    old, new = first["build"]["build_id"], second["build"]["build_id"]
    for build_id, manifest, slot_no in ((old, first["manifest"], 1), (new, second["manifest"], 2),
                                        (old, first["manifest"], 1)):
        assert reg.builder("POST", f"/v1/slots/{slot_no}/release", json={}).status_code == 200
        assert reg.reserve(build_id).status_code == 200
        back = reg.publish(build_id, manifest, rollback=True)
        assert back.status_code == 200, back.text
    switched = reg.audit_events("build.switched")
    assert [event["ids"]["build_id"] for event in switched] == [old, new, old, new, old]
    assert [event["fields"]["rollback"] for event in switched] == [False, False, True, True, True]
    assert len({event["idempotency_key"] for event in switched}) == 5
    assert len({event["event_id"] for event in switched}) == 5


# ------------------------------------------------------------------ changes that wait, and everybody else


def _service_connections() -> set:
    """The database sessions of the registry instances (a role sees its own sessions)."""
    rows = reg.sql("SELECT pid FROM pg_stat_activity WHERE usename = 'registry_app' "
                   "AND application_name = 'registry-api'", user="registry_app")
    return {row["pid"] for row in rows}


def test_reads_and_the_ready_check_go_on_while_eight_changes_wait_for_the_audit_service():
    """Eight audited changes are sent to one instance while audit-service does not answer.
    Each would keep a database connection while it waits; the instance has eight. Only five
    changes are let in at a time, so resolve, the listings and /readyz are served at once."""
    live = reg.make_live("risk", "eu-m001")["build"]["build_id"]
    reg.audit_mode("hold", ["build.requested"])
    answers = []

    def queue(projection, scope):
        with httpx.Client(base_url=reg.REGISTRY, timeout=60) as client:
            answers.append(client.post(
                "/v1/build-requests", json=reg.standing_body(projection, scope, reason="age"),
                headers={"X-IFP-Assertion": reg.assertion("first-builds", "POST", "/v1/build-requests")}))

    threads = [threading.Thread(target=queue, args=pair) for pair in reg.STANDING_PAIRS]
    for thread in threads:
        thread.start()
    try:
        deadline = time.monotonic() + 15
        while reg.audit_state()["held"] < 5:
            assert time.monotonic() < deadline, "the changes never asked for their audit events"
            time.sleep(0.05)
        time.sleep(0.5)
        assert reg.audit_state()["held"] == 5 and open_transactions() == 5  # three wait outside the database
        slowest = 0.0
        for _ in range(10):
            for call in (lambda: reg.resolve("risk", "eu-m001"),
                         lambda: reg.builder("GET", "/v1/slots"),
                         lambda: reg.call("query-api", "GET", "/v1/restrictions"),
                         lambda: httpx.get(reg.REGISTRY + "/readyz", timeout=10)):
                started = time.monotonic()
                answer = call()
                slowest = max(slowest, time.monotonic() - started)
                assert answer.status_code == 200, answer.text
        assert slowest < 2.0, f"a read took {slowest:.1f} seconds while changes waited"
        assert reg.resolve("risk", "eu-m001").json()["build"]["build_id"] == live
    finally:
        reg.audit_release()
        for thread in threads:
            thread.join(timeout=40)
    assert sorted(answer.status_code for answer in answers) == [201] * 8, [answer.text for answer in answers]
    assert len(reg.audit_events("build.requested")) == 9 and open_transactions() == 0


@pytest.mark.slow
def test_a_change_that_waits_too_long_for_a_lock_is_told_to_try_again_and_no_connection_is_dropped():
    """Another transaction holds the lock of the restriction list for longer than the lock
    time limit of the service (10 seconds). The change is answered 503 (try again), nothing
    is changed, no event is written - and the service keeps its database connections: a lock
    wait says nothing about the database being away."""
    reg.make_live("risk", "eu-m001")
    for base in (reg.REGISTRY, reg.TWIN):
        assert reg.resolve("risk", "eu-m001", base=base).status_code == 200
    before, events, connections = reg.dump(), reg.audit_events(), _service_connections()
    assert connections
    with reg.connect() as owner, owner.transaction():
        owner.execute("SELECT one_row FROM reg.cell_state FOR UPDATE")
        started = time.monotonic()
        answer = add(ISSUER)
        waited = time.monotonic() - started
    assert (answer.status_code, reg.code(answer)) == (503, "registry_api_unavailable"), answer.text
    assert 9 < waited < 15
    assert reg.dump() == before and reg.audit_events() == events and open_transactions() == 0
    assert connections <= _service_connections()  # every session that was there is still there
    assert add(ISSUER).status_code == 201  # tried again, it is made
