"""Builds, slots and the queue against a real PostgreSQL (REG-01, REG-03 to REG-05, REG-07,
REG-08; contract tests 2 to 10 and 20 to 22 of api/registry-api.md, section 9)."""

import datetime

import pytest

import reg


def request_of(request_id: str) -> dict:
    answer = reg.builder("GET", f"/v1/build-requests/{request_id}")
    assert answer.status_code == 200, answer.text
    return answer.json()


def build_of(build_id: str) -> dict:
    answer = reg.builder("GET", f"/v1/builds/{build_id}")
    assert answer.status_code == 200, answer.text
    return answer.json()


def slots() -> dict:
    answer = reg.builder("GET", "/v1/slots", params={"pool": "ontop"})  # the Ontop pool (until branch 54)
    assert answer.status_code == 200
    return {slot["slot_no"]: slot for slot in answer.json()["items"]}


def due() -> list[str]:
    answer = reg.builder("GET", "/v1/builds/due-for-retire")
    assert answer.status_code == 200, answer.text
    return [item["build_id"] for item in answer.json()["items"]]


def fill_slots(count: int) -> list[dict]:
    """Take `count` Ontop slots (7 to reg.SLOTS) the way the platform does: the eight standing builds
    (in the fixture's state Trading's takes a Neo4j slot, the seven others an Ontop slot), then
    rebuilds whose replaced builds still hold their draining slots."""
    live = [reg.make_live(projection, scope) for projection, scope in reg.STANDING_PAIRS]
    on_ontop = len(reg.ONTOP_STANDING_PAIRS)
    for projection, scope in reg.ONTOP_STANDING_PAIRS[:count - on_ontop]:
        live.append(reg.make_live(projection, scope, reason="age"))
    assert sum(1 for slot in slots().values() if slot["state"] != "idle") == count
    return live


# ------------------------------------------------------------------ the life of a standing build


def test_contract_02_queue_claim_reserve_publish_a_standing_build():
    queued = reg.queue_standing("risk", "eu-m001")
    assert queued.status_code == 201
    request = queued.json()
    assert (request["status"], request["existing"], request["build_id"]) == ("queued", False, None)
    asked = reg.audit_events("build.requested")
    assert len(asked) == 1 and asked[0]["event_id"] == request["audit_ref"]
    assert asked[0]["ids"] == {"actor": "service:first-builds", "wall_scope": "eu-m001"}
    assert asked[0]["fields"] == {"request_id": request["request_id"], "projection": "risk", "time_mode": "latest",
                                  "reason": "first_start", "kind": "standing"}

    claimed = reg.claim().json()
    assert claimed["request"]["request_id"] == request["request_id"] and claimed["resumed"] is False
    assert (claimed["walls"], claimed["region"]) == (["M-EU-001"], "EU")
    assert claimed["state"] == {"free_slots": reg.SLOTS, "requested_today": 0, "engine": "ontop"}  # engine: branch 44
    build_id = claimed["build_id"]
    assert (request_of(request["request_id"])["status"], request_of(request["request_id"])["build_status"]) == \
        ("claimed", "building")
    assert build_of(build_id)["status"] == "building" and build_of(build_id)["slot_no"] is None

    slot = reg.reserve(build_id).json()
    assert slot == {"pool": "ontop", "slot_no": 1, "slot_identity": "ontop-slot-01", "generation": 1}
    assert (build_of(build_id)["status"], build_of(build_id)["slot_no"]) == ("testing", 1)
    assert (slots()[1]["state"], slots()[1]["build_id"]) == ("assigned", build_id)
    assert reg.resolve("risk", "eu-m001").status_code == 404  # a build under test is not live

    manifest = reg.manifest_of(claimed)
    published = reg.publish(build_id, manifest)
    assert published.status_code == 200, published.text
    answer = published.json()
    assert answer["replaced"] is None
    live = answer["build"]
    assert (live["status"], live["slot_no"], live["slot_identity"]) == ("live", 1, "ontop-slot-01")
    assert live["manifest_sha256"] == reg.sha256_of(manifest)
    assert (live["as_of"], live["known_at"], live["cutoff"]) == (
        manifest["time_pair"]["as_of"], manifest["time_pair"]["known_at"], manifest["data_cutoff"])
    assert (live["synthetic"], live["resident"], live["items_outside_view"], live["sources_left_out"]) == \
        (True, True, 117, [])
    assert live["published_at"] == manifest["built_at"] and live["expires_at"] is None
    assert build_of(build_id)["manifest"] == manifest
    done = request_of(request["request_id"])
    assert (done["status"], done["build_status"], done["build_id"]) == ("done", "live", build_id)

    switched = reg.audit_events("build.switched")
    assert len(switched) == 1 and switched[0]["event_id"] == answer["audit_ref"]
    assert switched[0]["ids"] == {"actor": "service:registry-api", "build_id": build_id, "wall_scope": "eu-m001"}
    assert switched[0]["fields"] == {"projection": "risk", "kind": "standing", "time_mode": "latest", "slot_no": 1,
                                     "membership_count": None, "previous_build_id": None, "rollback": False}
    assert [event["event_type"] for event in reg.audit_events()] == ["build.requested", "build.switched"]
    assert reg.resolve("risk", "eu-m001").json()["build"]["build_id"] == build_id


def test_reg_01_a_new_build_becomes_live_the_old_one_is_kept_as_previous_and_one_switch_is_audited():
    """REG-01 and contract test 3."""
    first = reg.make_live("risk", "eu-m001")
    old = first["build"]["build_id"]
    testing = reg.to_testing("risk", "eu-m001", reason="age")
    new = testing["build_id"]
    # registered and tested, not yet switched: the old build is still the live one
    assert reg.resolve("risk", "eu-m001").json()["build"]["build_id"] == old
    events_before = len(reg.audit_events("build.switched"))

    published = reg.publish(new, reg.manifest_of(testing))
    assert published.status_code == 200, published.text
    answer = published.json()
    assert answer["build"]["status"] == "live" and answer["build"]["slot_no"] == 2
    assert answer["replaced"] == {"build_id": old, "slot_no": 1, "graph_slot_no": None}
    assert (build_of(old)["status"], build_of(old)["slot_no"]) == ("previous", 1)
    assert slots()[1]["state"] == "draining" and slots()[2]["state"] == "assigned"
    assert reg.resolve("risk", "eu-m001").json()["build"]["build_id"] == new
    live = reg.sql("SELECT build_id FROM reg.build WHERE status = 'live'")
    assert live == [{"build_id": new}]
    switched = reg.audit_events("build.switched")
    assert len(switched) == events_before + 1 and switched[-1]["event_id"] == answer["audit_ref"]
    assert switched[-1]["fields"]["previous_build_id"] == old and switched[-1]["ids"]["build_id"] == new
    shown = reg.call("ask-service", "GET", "/v1/live-builds", params={"wall_scope": "eu-m001"}).json()["items"]
    assert [(item["projection"], item["build_id"]) for item in shown] == [("risk", new)]


def test_contract_04_after_a_third_publish_the_oldest_previous_build_is_due_for_retire():
    first = reg.make_live("risk", "eu-m001")
    second = reg.make_live("risk", "eu-m001", reason="age")
    assert due() == []  # one previous build is kept for a rollback
    third = reg.make_live("risk", "eu-m001", reason="age")
    assert due() == [first["build"]["build_id"]]
    assert build_of(second["build"]["build_id"])["status"] == "previous"
    assert build_of(third["build"]["build_id"])["status"] == "live"


def test_reg_05_contract_06_retire_frees_the_slot_and_marks_the_build_retired():
    first = reg.make_live("risk", "eu-m001")
    old = first["build"]["build_id"]
    reg.make_live("risk", "eu-m001", reason="age")
    generation = slots()[1]["generation"]
    assert slots()[1]["state"] == "draining"
    # a build that still holds a slot is not retired
    refused = reg.builder("POST", f"/v1/builds/{old}/retire", json={})
    assert (refused.status_code, reg.code(refused)) == (409, "slot_state_conflict")
    released = reg.builder("POST", "/v1/slots/1/release", json={})
    assert released.status_code == 200 and released.json() == {"pool": "ontop", "slot_no": 1, "generation": generation + 1}
    slot = slots()[1]
    assert (slot["state"], slot["build_id"], slot["generation"]) == ("idle", None, generation + 1)
    assert build_of(old)["slot_no"] is None
    again = reg.builder("POST", "/v1/slots/1/release", json={})
    assert (again.status_code, reg.code(again)) == (409, "slot_state_conflict")  # only a draining slot is released
    retired = reg.builder("POST", f"/v1/builds/{old}/retire", json={})
    assert retired.status_code == 200
    assert (retired.json()["status"], retired.json()["slot_no"]) == ("retired", None)
    assert retired.json()["retired_at"] is not None
    assert reg.builder("POST", f"/v1/builds/{old}/retire", json={}).json()["retired_at"] == retired.json()["retired_at"]
    listed = reg.builder("GET", "/v1/builds", params={"status": "retired"}).json()["items"]
    assert [item["build_id"] for item in listed] == [old]
    # the freed slot is the next one handed out
    assert reg.to_testing("research", "eu-public")["slot"]["slot_no"] == 1


def test_reg_04_contract_05_the_eleventh_slot_request_gets_no_free_slot():
    """REG-04: every slot of the Ontop pool (reg.SLOTS, 9 in the fixture's state; 10 before a
    switch) is held; the next request is told to try later, and nothing is changed by the
    refused attempt."""
    fill_slots(reg.SLOTS)
    assert all(slot["state"] != "idle" for slot in slots().values())
    queued = reg.queue_standing("risk", "eu-m001", reason="repair")
    assert queued.status_code == 201  # a standing request is queued whatever the slots are
    claimed = reg.claim().json()
    assert claimed["state"]["free_slots"] == 0
    before = reg.dump()
    refused = reg.reserve(claimed["build_id"])
    assert (refused.status_code, reg.code(refused)) == (409, "no_free_slot")
    assert reg.dump() == before
    assert reg.sql("SELECT count(*) AS n FROM reg.slot WHERE pool = 'ontop'")[0]["n"] == reg.SLOTS
    # "try later": once the builder has drained a replaced build's slot, the same request gets it
    draining = [number for number, slot in slots().items() if slot["state"] == "draining"]
    assert len(draining) == 2
    assert reg.builder("POST", f"/v1/slots/{draining[0]}/release", json={}).status_code == 200
    taken = reg.reserve(claimed["build_id"])
    assert taken.status_code == 200 and taken.json()["slot_no"] == draining[0]


def test_slots_are_handed_out_lowest_number_first_and_the_generation_counts_every_change():
    first = reg.to_testing("research", "eu-public")
    assert first["slot"] == {"pool": "ontop", "slot_no": 1, "slot_identity": "ontop-slot-01", "generation": 1}
    failed = reg.builder("POST", f"/v1/builds/{first['build_id']}/fail",
                         json={"failure_code": "tests_failed", "step": "test"})
    assert failed.status_code == 200 and failed.json()["slot_no"] == 1
    assert slots()[1]["state"] == "draining" and slots()[1]["generation"] == 1
    second = reg.to_testing("research", "eu-public", reason="repair")
    assert second["slot"]["slot_no"] == 2  # slot 1 is not idle until the builder released it
    assert reg.builder("POST", "/v1/slots/1/release", json={}).json() == {"pool": "ontop", "slot_no": 1, "generation": 2}
    assert reg.publish(second["build_id"], reg.manifest_of(second)).status_code == 200
    third = reg.to_testing("risk", "eu-m001")
    assert third["slot"] == {"pool": "ontop", "slot_no": 1, "slot_identity": "ontop-slot-01", "generation": 3}
    for path in ("/v1/slots/11/release", "/v1/slots/99/release"):
        answer = reg.builder("POST", path, json={})
        assert (answer.status_code, reg.code(answer)) == (404, "not_found")


# ------------------------------------------------------------------ the queue


def test_contract_07_the_same_request_twice_is_one_request_and_one_event():
    first = reg.queue_standing("risk", "eu-m001")
    second = reg.queue_standing("risk", "eu-m001")
    by_builder = reg.queue_standing("risk", "eu-m001", by="projection-builder", reason="age")
    assert (first.status_code, second.status_code, by_builder.status_code) == (201, 200, 200)
    for again in (second, by_builder):
        assert again.json()["existing"] is True and again.json()["request_id"] == first.json()["request_id"]
        assert again.json()["audit_ref"] is None
    assert reg.sql("SELECT count(*) AS n FROM reg.build_request")[0]["n"] == 1
    assert len(reg.audit_events("build.requested")) == 1
    # another scope, another projection: other requests
    assert reg.queue_standing("risk", "eu-m002").status_code == 201
    assert reg.queue_standing("client", "eu-m001").status_code == 201
    # while it is claimed it is still the open request for that pair
    reg.claim()
    claimed_again = reg.queue_standing("risk", "eu-m001")
    assert claimed_again.status_code == 200 and claimed_again.json()["status"] == "claimed"


def test_contract_07_only_if_no_live_build_with_a_live_build_queues_nothing():
    live = reg.make_live("risk", "eu-m001")
    events = len(reg.audit_events())
    answer = reg.queue_standing("risk", "eu-m001", only_if_no_live_build=True)
    assert answer.status_code == 200 and answer.json()["existing"] is True
    assert answer.json()["request_id"] == live["build"]["request_id"] and answer.json()["status"] == "done"
    assert reg.sql("SELECT count(*) AS n FROM reg.build_request")[0]["n"] == 1
    assert len(reg.audit_events()) == events
    # without a live build for the pair the same call queues one
    other = reg.queue_standing("risk", "eu-m002", only_if_no_live_build=True)
    assert other.status_code == 201 and other.json()["existing"] is False


def test_contract_07c_rebuild_if_older_than_decides_inside_the_registry():
    live = reg.make_live("risk", "eu-m001")
    build_id = live["build"]["build_id"]
    body = {"only_if_no_live_build": True, "rebuild_if_older_than_seconds": 302400, "reason": "age",
            "by": "projection-builder"}
    reg.backdate_published_at(build_id, "1 hour")
    young = reg.queue_standing("risk", "eu-m001", **body)
    assert young.status_code == 200 and young.json()["existing"] is True
    assert reg.sql("SELECT count(*) AS n FROM reg.build_request WHERE status = 'queued'")[0]["n"] == 0
    reg.backdate_published_at(build_id, "85 hours")
    old = reg.queue_standing("risk", "eu-m001", **body)
    assert old.status_code == 201 and old.json()["existing"] is False
    assert (old.json()["reason"], old.json()["requested_by"]) == ("age", "service:projection-builder")
    assert old.json()["request_id"] != live["build"]["request_id"]


def test_reg_07_contract_07a_the_fourth_requested_build_of_one_person_in_a_day_is_refused_with_the_cap_named():
    """REG-07, first half: the per-person cap (3 per 24 hours)."""
    pairs = [("2026-06-30", "2026-07-15T23:59:59Z"), ("2026-05-31", "2026-06-15T23:59:59Z"),
             ("2026-04-30", "2026-05-15T23:59:59Z"), ("2026-03-31", "2026-04-15T23:59:59Z")]
    for as_of, known_at in pairs[:3]:
        assert reg.queue_requested("risk", "eu-m001", as_of=as_of, known_at=known_at).status_code == 201
    before = reg.dump()
    fourth = reg.queue_requested("risk", "eu-m001", as_of=pairs[3][0], known_at=pairs[3][1])
    assert (fourth.status_code, reg.code(fourth)) == (429, "queue_cap_reached")
    assert reg.dump() == before  # no row is made
    # the same pair again is not a new request, so it is answered, not counted
    same = reg.queue_requested("risk", "eu-m001", as_of=pairs[0][0], known_at=pairs[0][1])
    assert same.status_code == 200 and same.json()["existing"] is True
    # the cap is per person
    other = reg.queue_requested("risk", "eu-m001", as_of=pairs[3][0], known_at=pairs[3][1], person=reg.PERSON_B)
    assert other.status_code == 201
    # ... and per 24 hours: with the three requests a day old, the person may ask again
    reg.sql("UPDATE reg.build_request SET requested_at = requested_at - interval '24 hours 1 minute' "
            "WHERE requested_by = %s", ("person:" + reg.PERSON_A,))
    later = reg.queue_requested("client", "eu-m001", as_of=pairs[3][0], known_at=pairs[3][1])
    assert later.status_code == 201
    assert reg.audit_events("build.requested") == []  # a person's request is audited by query-api


def test_reg_07_a_build_above_the_row_cap_is_not_switched_and_the_cap_is_named():
    """REG-07, second half: the row cap (caps.build_row_cap of the policy data, 50000 rows over
    the n_, e_, d_, reach_, chunk and tick_slice tables). The builder with the policy engine
    decides it first; the registry is the last check: a build whose manifest counts more rows
    than the cap is not made live. Refused with the cap named; nothing changed."""
    old = reg.make_live("risk", "eu-m001")["build"]["build_id"]
    testing = reg.to_testing("risk", "eu-m001", reason="age")
    before, events = reg.dump(), reg.audit_events()
    for row_counts in ({"n_holding": 20000, "e_holds_instrument": 20000, "chunk": 10001},
                       {"n_holding": 9_000_000, "e_holds_instrument": 100_000},
                       {"tick_slice": 50001}, {"d_similar_issuer": 25000, "reach_ownership": 25001}):
        refused = reg.publish(testing["build_id"], reg.manifest_of(testing, row_counts=row_counts))
        assert (refused.status_code, reg.code(refused)) == (422, "row_cap_exceeded"), row_counts
        assert "caps.build_row_cap" in refused.json()["error"]["message"]
    not_counted = reg.publish(testing["build_id"], reg.manifest_of(testing, row_counts="372"))
    assert (not_counted.status_code, reg.code(not_counted)) == (422, "validation_failed")
    assert reg.dump() == before and reg.audit_events() == events
    assert reg.resolve("risk", "eu-m001").json()["build"]["build_id"] == old
    # exactly at the cap the build goes live; tables outside the cap are not counted
    at_the_cap = reg.manifest_of(testing, row_counts={"n_holding": 20000, "e_holds_instrument": 20000,
                                                      "chunk": 10000, "score": 70000, "source_stamp": 9})
    published = reg.publish(testing["build_id"], at_the_cap)
    assert published.status_code == 200, published.text
    assert reg.resolve("risk", "eu-m001").json()["build"]["build_id"] == testing["build_id"]


def test_reg_07_a_refused_request_records_the_code_of_the_cap():
    """REG-07, what the builder reports. Whether a build may be made is decided by the builder
    with the policy engine (section "Choices made here" of the contract); the registry records
    the refusal with its code. A build the builder stops at the row cap fails with
    failure_code row_cap_exceeded."""
    queued = reg.queue_requested("risk", "eu-m001").json()
    claimed = reg.claim().json()
    assert claimed["state"]["requested_today"] == 0
    refused = reg.builder("POST", f"/v1/build-requests/{queued['request_id']}/refuse",
                          json={"refusal_code": "queue_cap_reached", "decision_id": None})
    assert refused.status_code == 200
    assert (refused.json()["status"], refused.json()["refusal_code"]) == ("refused", "queue_cap_reached")
    build = build_of(claimed["build_id"])
    assert (build["status"], build["failure_code"]) == ("failed", "queue_cap_reached")
    assert build["retired_at"] is not None and due() == []  # nothing was built, nothing to remove
    again = reg.builder("POST", f"/v1/build-requests/{queued['request_id']}/refuse",
                        json={"refusal_code": "queue_cap_reached"})
    assert (again.status_code, reg.code(again)) == (409, "request_not_claimed")

    queued = reg.queue_standing("risk", "eu-m001").json()
    claimed = reg.claim().json()
    failed = reg.builder("POST", f"/v1/builds/{claimed['build_id']}/fail",
                         json={"failure_code": "row_cap_exceeded", "step": "select"})
    assert failed.status_code == 200 and failed.json()["slot_no"] is None
    seen = request_of(queued["request_id"])
    assert (seen["status"], seen["build_status"], seen["failure_code"]) == ("failed", "failed", "row_cap_exceeded")
    assert due() == [claimed["build_id"]]
    retired = reg.builder("POST", f"/v1/builds/{claimed['build_id']}/retire", json={})
    assert retired.status_code == 200
    assert (retired.json()["status"], retired.json()["retired_at"] is not None) == ("failed", True)
    assert due() == []


def test_contract_07a_one_idle_slot_is_kept_for_standing_builds():
    fill_slots(reg.SLOTS - 1)  # one idle Ontop slot left
    before = reg.dump()
    refused = reg.queue_requested("risk", "eu-m001")
    assert (refused.status_code, reg.code(refused)) == (503, "no_free_slot")
    assert reg.dump() == before  # no row
    standing = reg.queue_standing("risk", "eu-m001", reason="repair")
    assert standing.status_code == 201


def test_contract_08_a_claim_with_an_unfinished_claimed_request_gives_the_same_request_again():
    first_request = reg.queue_standing("risk", "eu-m001").json()
    reg.queue_standing("risk", "eu-m002")
    first = reg.claim().json()
    again = reg.claim().json()
    twin = reg.claim(reg.TWIN).json()
    assert first["resumed"] is False and again["resumed"] is True and twin["resumed"] is True
    for answer in (again, twin):
        assert answer["request"] == first["request"] and answer["build_id"] == first["build_id"]
    assert first["request"]["request_id"] == first_request["request_id"]
    assert reg.sql("SELECT count(*) AS n FROM reg.build")[0]["n"] == 1
    # after a reserve the resumed claim still names the same build
    reg.reserve(first["build_id"])
    assert reg.claim().json()["build_id"] == first["build_id"]
    # only when it is finished is the next request handed out
    assert reg.publish(first["build_id"], reg.manifest_of(first)).status_code == 200
    following = reg.claim().json()
    assert following["resumed"] is False and following["request"]["wall_scope"] == "eu-m002"


def test_the_queue_hands_out_standing_requests_first_then_the_oldest():
    requested = reg.queue_requested("risk", "eu-m001").json()
    older = reg.queue_standing("risk", "eu-m001").json()
    newer = reg.queue_standing("client", "eu-m002").json()
    order = []
    for _ in range(3):
        claimed = reg.claim().json()
        order.append(claimed["request"]["request_id"])
        failed = reg.builder("POST", f"/v1/builds/{claimed['build_id']}/fail",
                             json={"failure_code": "source_unavailable", "step": "select"})
        assert failed.status_code == 200
    assert order == [older["request_id"], newer["request_id"], requested["request_id"]]
    assert reg.claim().status_code == 204


# ------------------------------------------------------------------ resolve and requested builds


def test_contract_09_resolve_gives_the_right_build_for_latest_and_for_a_fixed_time_pair():
    standing = reg.make_live("risk", "eu-m001")
    pair = {"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"}
    requested = reg.make_live("risk", "eu-m001", kind="requested")
    assert requested["build"]["kind"] == "requested" and requested["build"]["sources_left_out"] == [
        "internal.engagements"]
    expires = datetime.datetime.strptime(requested["build"]["expires_at"], "%Y-%m-%dT%H:%M:%SZ")
    live_at = datetime.datetime.strptime(requested["build"]["live_at"], "%Y-%m-%dT%H:%M:%SZ")
    assert expires - live_at == datetime.timedelta(hours=24)  # caps.requested_build_ttl_hours

    latest = reg.resolve("risk", "eu-m001")
    assert latest.status_code == 200 and latest.json()["build"]["build_id"] == standing["build"]["build_id"]
    assert latest.json()["standing_restriction_notice"] is False
    assert latest.json()["last_restriction_change_at"] is None and latest.json()["restricted_entities"] == []
    fixed = reg.resolve("risk", "eu-m001", pair)
    assert fixed.status_code == 200 and fixed.json()["build"]["build_id"] == requested["build"]["build_id"]
    assert (fixed.json()["build"]["as_of"], fixed.json()["build"]["known_at"]) == (pair["as_of"], pair["known_at"])
    for other in ({"mode": "fixed", "as_of": "2026-06-29", "known_at": "2026-07-15T23:59:59Z"},
                  {"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:58Z"}):
        answer = reg.resolve("risk", "eu-m001", other)
        assert (answer.status_code, reg.code(answer)) == (404, "no_live_build")
    for projection, scope in (("risk", "eu-m002"), ("client", "eu-m001"), ("risk", "eu-public"), ("risk", "eu-all")):
        for time_pair in ({"mode": "latest"}, pair):
            answer = reg.resolve(projection, scope, time_pair)
            assert (answer.status_code, reg.code(answer)) == (404, "no_live_build"), (projection, scope)
    # the requested build does not take the place of the standing one
    assert reg.sql("SELECT count(*) AS n FROM reg.build WHERE status = 'live'")[0]["n"] == 2
    # a live requested build answers a second request for the same pair
    same = reg.queue_requested("risk", "eu-m001", person=reg.PERSON_B)
    assert same.status_code == 200 and same.json()["existing"] is True
    assert same.json()["build_id"] == requested["build"]["build_id"]


def test_reg_08_contract_20_a_requested_build_past_its_lifetime_is_expired_and_its_slot_is_freed():
    """REG-08: the lifetime of a temporary build is 24 hours. The clock of the test is the
    database's: the build's expiry is moved into the past."""
    pair = {"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"}
    requested = reg.make_live("risk", "eu-m001", kind="requested")
    build_id, slot_no = requested["build"]["build_id"], requested["build"]["slot_no"]
    assert due() == [] and reg.resolve("risk", "eu-m001", pair).status_code == 200
    reg.sql("UPDATE reg.build SET expires_at = now() - interval '1 second' WHERE build_id = %s", (build_id,))
    not_resolved = reg.resolve("risk", "eu-m001", pair)
    assert (not_resolved.status_code, reg.code(not_resolved)) == (404, "no_live_build")
    assert slots()[slot_no]["state"] == "assigned"
    assert due() == [build_id]
    assert slots()[slot_no]["state"] == "draining"  # set by the due-for-retire call
    generation = slots()[slot_no]["generation"]
    assert reg.builder("POST", f"/v1/slots/{slot_no}/release", json={}).status_code == 200
    retired = reg.builder("POST", f"/v1/builds/{build_id}/retire", json={})
    assert retired.status_code == 200 and retired.json()["status"] == "retired"
    assert (slots()[slot_no]["state"], slots()[slot_no]["build_id"], slots()[slot_no]["generation"]) == \
        ("idle", None, generation + 1)
    assert due() == []
    # the pair can be asked for again
    again = reg.queue_requested("risk", "eu-m001", person=reg.PERSON_B)
    assert again.status_code == 201


def test_contract_07d_expire_ends_a_requested_build_now_and_refuses_a_standing_one():
    pair = {"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"}
    standing = reg.make_live("risk", "eu-m001")
    requested = reg.make_live("risk", "eu-m001", kind="requested")
    build_id = requested["build"]["build_id"]
    live_requested = reg.builder("POST", f"/v1/builds/{build_id}/retire", json={})
    assert (live_requested.status_code, reg.code(live_requested)) == (409, "build_is_live")
    expired = reg.builder("POST", f"/v1/builds/{build_id}/expire", json={})
    assert expired.status_code == 200
    expires_at = datetime.datetime.strptime(expired.json()["expires_at"], "%Y-%m-%dT%H:%M:%SZ").replace(
        tzinfo=reg.UTC)
    assert abs((reg.now() - expires_at).total_seconds()) < 5
    assert due() == [build_id]
    answer = reg.resolve("risk", "eu-m001", pair)
    assert (answer.status_code, reg.code(answer)) == (404, "no_live_build")
    refused = reg.builder("POST", f"/v1/builds/{standing['build']['build_id']}/expire", json={})
    assert (refused.status_code, reg.code(refused)) == (409, "build_state_conflict")
    assert reg.resolve("risk", "eu-m001").status_code == 200


def test_contract_21_a_live_standing_build_is_not_retired():
    live = reg.make_live("risk", "eu-m001")
    before = reg.dump()
    refused = reg.builder("POST", f"/v1/builds/{live['build']['build_id']}/retire", json={})
    assert (refused.status_code, reg.code(refused)) == (409, "build_is_live")
    assert reg.dump() == before
    testing = reg.to_testing("risk", "eu-m002")
    refused = reg.builder("POST", f"/v1/builds/{testing['build_id']}/retire", json={})
    assert (refused.status_code, reg.code(refused)) == (409, "build_state_conflict")


# ------------------------------------------------------------------ the switch needs "tests passed"


def test_reg_03_a_build_without_a_tests_passed_report_is_not_switched():
    """REG-03. The report is the manifest of a build that reached `testing`. Each of these
    attempts is refused, the old build stays live, and no switch is audited."""
    old = reg.make_live("risk", "eu-m001")["build"]["build_id"]
    events = len(reg.audit_events())
    queued = reg.queue_standing("risk", "eu-m001", reason="age")
    assert queued.status_code == 201
    claimed = reg.claim().json()
    new = claimed["build_id"]

    # 1. never tested: the build has no slot, so no test can have run against it
    before = reg.dump()
    untested = reg.publish(new, reg.manifest_of(claimed))
    assert (untested.status_code, reg.code(untested)) == (409, "build_state_conflict")
    assert reg.dump() == before

    assert reg.reserve(new).status_code == 200
    before = reg.dump()
    refusals = {
        "tests failed": reg.manifest_of(claimed, publish_tests={"mode": "full", "passed": 13, "failed": 1}),
        "no test ran": reg.manifest_of(claimed, publish_tests={"mode": "full", "passed": 0, "failed": 0}),
        "the structural tests only": reg.manifest_of(claimed, publish_tests={"mode": "structural", "passed": 5,
                                                                              "failed": 0}),
        "tests of yesterday": reg.manifest_of(claimed, built_at=reg.ts(reg.now() - datetime.timedelta(days=1))),
        "tests of tomorrow": reg.manifest_of(claimed, built_at=reg.ts(reg.now() + datetime.timedelta(days=1))),
        "another build": reg.manifest_of(claimed, build_id=old),
        "another wall scope": reg.manifest_of(claimed, wall_scope="eu-m002"),
        "a wider wall set": reg.manifest_of(claimed, walls=["M-EU-001", "M-EU-002"]),
        "no wall": reg.manifest_of(claimed, walls=[]),
        "another projection": reg.manifest_of(claimed, projection="client"),
        "another region": reg.manifest_of(claimed, region="US"),
    }
    for why, manifest in refusals.items():
        answer = reg.publish(new, manifest)
        assert (answer.status_code, reg.code(answer)) == (422, "manifest_mismatch"), why
    wrong_hash = reg.publish(new, reg.manifest_of(claimed), sha="0" * 64)
    assert (wrong_hash.status_code, reg.code(wrong_hash)) == (422, "manifest_mismatch")
    no_report = reg.builder("POST", f"/v1/builds/{new}/publish", json={})
    assert (no_report.status_code, reg.code(no_report)) == (422, "validation_failed")
    empty = reg.publish(new, {})
    assert (empty.status_code, reg.code(empty)) == (422, "validation_failed")

    assert reg.dump() == before
    assert reg.resolve("risk", "eu-m001").json()["build"]["build_id"] == old
    assert len(reg.audit_events()) == events + 1  # the build.requested of the second request, no switch
    assert build_of(new)["status"] == "testing"
    # a failed build is never switched either
    assert reg.builder("POST", f"/v1/builds/{new}/fail",
                       json={"failure_code": "tests_failed", "step": "test"}).status_code == 200
    failed = reg.publish(new, reg.manifest_of(claimed))
    assert (failed.status_code, reg.code(failed)) == (409, "build_state_conflict")
    assert reg.resolve("risk", "eu-m001").json()["build"]["build_id"] == old
    # ... and with the report, a build is switched
    testing = reg.to_testing("risk", "eu-m001", reason="repair")
    assert reg.publish(testing["build_id"], reg.manifest_of(testing)).status_code == 200


def test_contract_10_a_manifest_with_another_wall_scope_or_a_wrong_hash_is_a_mismatch():
    testing = reg.to_testing("risk", "eu-m001")
    for manifest, sha in ((reg.manifest_of(testing, wall_scope="eu-public"), None),
                          (reg.manifest_of(testing), "f" * 64)):
        answer = reg.publish(testing["build_id"], manifest, sha=sha)
        assert (answer.status_code, reg.code(answer)) == (422, "manifest_mismatch")
    assert build_of(testing["build_id"])["status"] == "testing" and reg.audit_events("build.switched") == []


def test_a_requested_build_is_published_for_the_time_pair_that_was_asked_for():
    testing = reg.to_testing("risk", "eu-m001", kind="requested")
    wrong = reg.manifest_of(testing)
    wrong["time_pair"] = {"mode": "fixed", "as_of": "2026-06-29", "known_at": "2026-07-15T23:59:59Z"}
    answer = reg.publish(testing["build_id"], wrong)
    assert (answer.status_code, reg.code(answer)) == (422, "manifest_mismatch")
    full_tests = reg.manifest_of(testing, publish_tests={"mode": "full", "passed": 14, "failed": 0})
    answer = reg.publish(testing["build_id"], full_tests)
    assert (answer.status_code, reg.code(answer)) == (422, "manifest_mismatch")
    assert reg.publish(testing["build_id"], reg.manifest_of(testing)).status_code == 200
    assert reg.audit_events("build.switched")[0]["fields"] == {
        "projection": "risk", "kind": "requested", "time_mode": "fixed", "slot_no": 1, "membership_count": None,
        "previous_build_id": None, "rollback": False}


# ------------------------------------------------------------------ rollback


def test_contract_22_rollback_makes_the_previous_build_live_again():
    first = reg.make_live("risk", "eu-m001")
    second = reg.make_live("risk", "eu-m001", reason="age")
    old, new = first["build"]["build_id"], second["build"]["build_id"]
    assert reg.builder("POST", "/v1/slots/1/release", json={}).status_code == 200  # a previous build keeps no slot
    assert (build_of(old)["status"], build_of(old)["slot_no"]) == ("previous", None)

    # without a slot the previous build cannot go live
    no_slot = reg.publish(old, first["manifest"], rollback=True)
    assert (no_slot.status_code, reg.code(no_slot)) == (409, "build_state_conflict")
    slot = reg.reserve(old)
    assert slot.status_code == 200 and slot.json()["slot_no"] == 1
    assert build_of(old)["status"] == "previous"  # reserved, not live: the new build still answers
    assert reg.resolve("risk", "eu-m001").json()["build"]["build_id"] == new

    # a rollback is the old build with the manifest it had
    other = reg.manifest_of({**build_of(old), "as_of": None, "known_at": None}, items_outside_view=1)
    other_manifest = reg.publish(old, other, rollback=True)
    assert (other_manifest.status_code, reg.code(other_manifest)) == (422, "manifest_mismatch")
    not_said = reg.publish(old, first["manifest"])
    assert (not_said.status_code, reg.code(not_said)) == (409, "build_state_conflict")

    events = len(reg.audit_events("build.switched"))
    back = reg.publish(old, first["manifest"], rollback=True)
    assert back.status_code == 200, back.text
    assert back.json()["build"]["status"] == "live" and back.json()["replaced"] == {"build_id": new, "slot_no": 2, "graph_slot_no": None}
    assert (build_of(new)["status"], slots()[2]["state"]) == ("previous", "draining")
    assert reg.resolve("risk", "eu-m001").json()["build"]["build_id"] == old
    switched = reg.audit_events("build.switched")
    assert len(switched) == events + 1
    assert switched[-1]["fields"]["rollback"] is True and switched[-1]["fields"]["previous_build_id"] == new
    assert reg.sql("SELECT count(*) AS n FROM reg.build WHERE status = 'live'")[0]["n"] == 1


def test_a_rollback_while_the_old_slot_still_drains_is_refused_and_nothing_changes():
    """Right after a switch the previous build still names its old slot, which drains. That is
    not "a reserved slot" (5.11): a rollback onto it would make the build live on a slot the
    builder is about to release. The publish is refused, nothing is changed, and the release
    that follows leaves the live build on its own slot."""
    first = reg.make_live("risk", "eu-m001")
    second = reg.make_live("risk", "eu-m001", reason="age")
    old, new = first["build"]["build_id"], second["build"]["build_id"]
    assert (build_of(old)["status"], build_of(old)["slot_no"], slots()[1]["state"]) == ("previous", 1, "draining")
    before, events = reg.dump(), reg.audit_events()
    taken = reg.reserve(old)
    assert (taken.status_code, reg.code(taken)) == (409, "build_state_conflict")  # it has a slot still
    for base in (reg.REGISTRY, reg.TWIN):
        back = reg.publish(old, first["manifest"], rollback=True, base=base)
        assert (back.status_code, reg.code(back)) == (409, "build_state_conflict")
    assert reg.dump() == before and reg.audit_events() == events
    assert reg.builder("POST", "/v1/slots/1/release", json={}).status_code == 200
    resolved = reg.resolve("risk", "eu-m001").json()["build"]
    assert (resolved["build_id"], resolved["status"], resolved["slot_no"], resolved["slot_identity"]) == \
        (new, "live", 2, "ontop-slot-02")
    assert reg.problems() == []
    # the way a rollback goes: the old slot is released first, then a slot is reserved anew
    assert reg.reserve(old).status_code == 200
    back = reg.publish(old, first["manifest"], rollback=True)
    assert back.status_code == 200, back.text
    live = reg.resolve("risk", "eu-m001").json()["build"]
    assert (live["build_id"], live["slot_no"]) == (old, 1) and slots()[1]["state"] == "assigned"


def test_the_slot_of_a_build_that_answers_questions_is_never_released():
    """5.13 releases a draining slot. Whatever state a slot is in, it is not released while
    its build is the live one. The draining state is written here as the owner role: no route
    leaves a live standing build on a draining slot."""
    standing = reg.make_live("risk", "eu-m001")["build"]
    requested = reg.make_live("risk", "eu-m001", kind="requested")["build"]
    pair = {"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"}
    for build in (standing, requested):
        assigned = reg.builder("POST", f"/v1/slots/{build['slot_no']}/release", json={})
        assert (assigned.status_code, reg.code(assigned)) == (409, "slot_state_conflict")
    reg.sql("UPDATE reg.slot SET state = 'draining' WHERE pool = 'ontop' AND slot_no = ANY(%s)",
            ([standing["slot_no"], requested["slot_no"]],))
    before = reg.dump()
    for build in (standing, requested):
        for base in (reg.REGISTRY, reg.TWIN):
            refused = reg.builder("POST", f"/v1/slots/{build['slot_no']}/release", json={}, base=base)
            assert (refused.status_code, reg.code(refused)) == (409, "slot_state_conflict"), build["kind"]
    assert reg.dump() == before
    assert reg.resolve("risk", "eu-m001").json()["build"]["slot_no"] == standing["slot_no"]
    assert reg.resolve("risk", "eu-m001", pair).json()["build"]["slot_no"] == requested["slot_no"]
    # a requested build that has expired answers no question any more: its slot is released
    assert reg.builder("POST", f"/v1/builds/{requested['build_id']}/expire", json={}).status_code == 200
    assert reg.builder("POST", f"/v1/slots/{requested['slot_no']}/release", json={}).status_code == 200
    assert build_of(requested["build_id"])["slot_no"] is None
    assert reg.builder("POST", f"/v1/builds/{requested['build_id']}/retire", json={}).status_code == 200
    # the tables hold the rule too: a live standing build without a slot cannot be written
    with pytest.raises(Exception) as refused_by:
        reg.sql("UPDATE reg.build SET slot_no = NULL WHERE build_id = %s", (standing["build_id"],))
    assert getattr(refused_by.value, "sqlstate", None) == "23514"
    assert reg.sql("SELECT slot_no FROM reg.build WHERE build_id = %s",
                   (standing["build_id"],))[0]["slot_no"] == standing["slot_no"]
    # put the slot of the standing build back as the routes leave it (the end-of-test check)
    reg.sql("ALTER TABLE reg.slot DISABLE TRIGGER slot_guard")
    reg.sql("UPDATE reg.slot SET state = 'assigned' WHERE pool = 'ontop' AND slot_no = %s", (standing["slot_no"],))
    reg.sql("ALTER TABLE reg.slot ENABLE TRIGGER slot_guard")


def test_a_slot_reserved_for_a_rollback_that_is_given_up_is_released_again():
    """The builder reserved a slot for a rollback and does not carry it out. 5.12 allows `fail`
    for a build that is being built or tested only, so the way back is the release of the
    slot: an assigned slot whose build is `previous` becomes idle, its generation grows by
    one, and the build holds no slot. Nothing else is touched."""
    first = reg.make_live("risk", "eu-m001")
    second = reg.make_live("risk", "eu-m001", reason="age")
    old, new = first["build"]["build_id"], second["build"]["build_id"]
    assert reg.builder("POST", "/v1/slots/1/release", json={}).status_code == 200
    reserved = reg.reserve(old)
    assert reserved.status_code == 200 and reserved.json()["slot_no"] == 1
    generation = reserved.json()["generation"]
    given_up = reg.builder("POST", f"/v1/builds/{old}/fail", json={"failure_code": "rollback_given_up",
                                                                     "step": "publish"})
    assert (given_up.status_code, reg.code(given_up)) == (409, "build_state_conflict")
    assert slots()[1]["state"] == "assigned" and slots()[1]["build_id"] == old
    events = reg.audit_events()

    released = reg.builder("POST", "/v1/slots/1/release", json={})
    assert released.status_code == 200 and released.json() == {"pool": "ontop", "slot_no": 1, "generation": generation + 1}
    assert (slots()[1]["state"], slots()[1]["build_id"], slots()[1]["generation"]) == ("idle", None, generation + 1)
    assert (build_of(old)["status"], build_of(old)["slot_no"]) == ("previous", None)
    assert reg.resolve("risk", "eu-m001").json()["build"]["build_id"] == new and reg.audit_events() == events
    again = reg.builder("POST", "/v1/slots/1/release", json={})
    assert (again.status_code, reg.code(again)) == (409, "slot_state_conflict")
    # the previous build can still be rolled back to later
    assert reg.reserve(old).status_code == 200
    assert reg.publish(old, first["manifest"], rollback=True).status_code == 200


def test_a_build_with_a_rollback_slot_that_became_due_for_retire_is_released_and_retired():
    """A slot is reserved for a rollback; then, instead, a third build goes live. The build
    with the reserved slot is now the older `previous` one: due for retire, and holding a
    slot. The builder releases the slot and retires the build; no slot is lost."""
    first = reg.make_live("risk", "eu-m001")
    reg.make_live("risk", "eu-m001", reason="age")
    old = first["build"]["build_id"]
    assert reg.builder("POST", "/v1/slots/1/release", json={}).status_code == 200
    assert reg.reserve(old).json()["slot_no"] == 1
    third = reg.make_live("risk", "eu-m001", reason="repair")   # takes slot 3; slot 2 drains
    assert due() == [old]
    refused = reg.builder("POST", f"/v1/builds/{old}/retire", json={})
    assert (refused.status_code, reg.code(refused)) == (409, "slot_state_conflict")
    reg.release_and_retire(old, 1)
    assert build_of(old)["status"] == "retired" and due() == []
    assert reg.builder("POST", "/v1/slots/2/release", json={}).status_code == 200
    states = {number: slot["state"] for number, slot in slots().items()}
    assert states == {**{number: "idle" for number in range(1, reg.SLOTS + 1)}, 3: "assigned"}
    assert reg.resolve("risk", "eu-m001").json()["build"]["build_id"] == third["build"]["build_id"]


# ------------------------------------------------------------------ reading


def test_build_requests_are_listed_newest_first_with_filters_and_pages():
    made = []
    for projection, scope in reg.STANDING_PAIRS[:5]:
        made.append(reg.queue_standing(projection, scope).json()["request_id"])
    requested = reg.queue_requested("risk", "eu-m001").json()["request_id"]
    everything = reg.builder("GET", "/v1/build-requests").json()
    assert [item["request_id"] for item in everything["items"]] == [requested] + made[::-1]
    assert everything["next_cursor"] is None
    first_page = reg.builder("GET", "/v1/build-requests", params={"limit": "4"}).json()
    second_page = reg.builder("GET", "/v1/build-requests",
                              params={"limit": "4", "cursor": first_page["next_cursor"]}).json()
    assert [item["request_id"] for item in first_page["items"] + second_page["items"]] == [requested] + made[::-1]
    assert second_page["next_cursor"] is None
    of_person = reg.call("query-api", "GET", "/v1/build-requests", params={
        "projection": "risk", "wall_scope": "eu-m001", "requested_by": "person:" + reg.PERSON_A,
        "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"}).json()["items"]
    assert [item["request_id"] for item in of_person] == [requested]
    standing = reg.call("first-builds", "GET", "/v1/build-requests", params={"kind": "standing",
                                                                             "status": "queued"}).json()["items"]
    assert [item["request_id"] for item in standing] == made[::-1]
    none = reg.call("first-builds", "GET", "/v1/build-requests", params=[("status", "done"), ("status", "failed")])
    assert none.json()["items"] == []
    missing = reg.builder("GET", "/v1/build-requests/req_" + "0" * 32)
    assert (missing.status_code, reg.code(missing)) == (404, "not_found")


def test_builds_are_listed_newest_first_with_filters_and_pages():
    live = [reg.make_live(projection, scope)["build"]["build_id"] for projection, scope in reg.STANDING_PAIRS[:5]]
    newest_first = live[::-1]
    listed = reg.builder("GET", "/v1/builds").json()
    assert [item["build_id"] for item in listed["items"]] == newest_first and listed["next_cursor"] is None
    pages, cursor = [], None
    while True:
        params = {"limit": "2"} if cursor is None else {"limit": "2", "cursor": cursor}
        page = reg.builder("GET", "/v1/builds", params=params).json()
        pages += [item["build_id"] for item in page["items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert pages == newest_first
    risk = reg.builder("GET", "/v1/builds", params={"projection": "risk", "status": "live"}).json()["items"]
    assert {item["wall_scope"] for item in risk} == {"eu-m001", "eu-m002"}
    assert reg.builder("GET", "/v1/builds", params={"kind": "requested"}).json()["items"] == []
    assert reg.builder("GET", "/v1/builds", params=[("status", "failed"), ("status", "retired")]).json()["items"] == []
    missing = reg.builder("GET", "/v1/builds/b_" + "0" * 32)
    assert (missing.status_code, reg.code(missing)) == (404, "not_found")


@pytest.mark.parametrize("step", ["reserve-slot", "publish", "fail", "expire", "retire"])
def test_a_step_on_a_build_that_does_not_exist_is_not_found(step):
    body = {"reserve-slot": {}, "expire": {}, "retire": {}, "fail": {"failure_code": "tests_failed", "step": "test"},
            "publish": {"manifest": {}, "manifest_sha256": "0" * 64}}[step]
    answer = reg.builder("POST", f"/v1/builds/b_{'0' * 32}/{step}", json=body)
    assert (answer.status_code, reg.code(answer)) == (404, "not_found")
