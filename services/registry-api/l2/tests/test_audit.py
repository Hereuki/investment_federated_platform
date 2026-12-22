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
