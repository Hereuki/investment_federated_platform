"""Races, run for real: several processes send their requests at the same moment, to two
registry instances that share one database (REG-02, REG-06, and the cases where a check
could be passed by being quick).

After every round the rules of the registry's state are read from the tables (reg.problems).
"""

import collections
import random
import threading

import httpx

import reg

J = reg.job
BASES = (reg.REGISTRY, reg.TWIN)
CLAIM = "/v1/build-requests/claim"


def publish_job(build_id: str, manifest: dict, base: str, rollback: bool = False) -> tuple:
    body = {"manifest": manifest, "manifest_sha256": reg.sha256_of(manifest)}
    if rollback:
        body["rollback"] = True
    return J("projection-builder", "POST", f"/v1/builds/{build_id}/publish", base=base, json=body)


def statuses(answers: list) -> list:
    return sorted(status for status, _, _ in answers)


def codes(answers: list, status: int) -> set:
    return {body["error"]["code"] for got, body, _ in answers if got == status}


def count(query: str, params=()) -> int:
    return reg.sql(query, params)[0]["n"]


def test_reg_06_two_builders_claim_the_same_request_at_once_and_exactly_one_gets_it(racers):
    """REG-06, 200 rounds. Six claims at the same moment, three to each instance, for one
    queued request. Exactly one answer is the new claim (resumed: false); the others are told
    of the same request as already claimed (resumed: true, contract 5.8) - never a second
    build, never a second claimed request."""
    rounds, new_claims = 200, 0
    for number in range(rounds):
        reg.reset_state()
        request = reg.queue_standing("risk", "eu-m001").json()["request_id"]
        answers = racers.race([J("projection-builder", "POST", CLAIM, base=BASES[i % 2], json={}) for i in range(6)])
        assert statuses(answers) == [200] * 6, answers
        fresh = [body for _, body, _ in answers if body["resumed"] is False]
        assert len(fresh) == 1, f"round {number}: {len(fresh)} claims got the request"
        assert {body["request"]["request_id"] for _, body, _ in answers} == {request}
        assert len({body["build_id"] for _, body, _ in answers}) == 1
        assert reg.sql("SELECT build_id, status FROM reg.build") == [
            {"build_id": fresh[0]["build_id"], "status": "building"}]
        assert reg.sql("SELECT request_id, build_id FROM reg.build_request WHERE status = 'claimed'") == [
            {"request_id": request, "build_id": fresh[0]["build_id"]}]
        assert reg.problems() == []
        new_claims += len(fresh)
    assert new_claims == rounds
    print(f"REG-06: {rounds} rounds of 6 simultaneous claims from {len(racers.pids)} processes, "
          f"{new_claims} requests claimed, each once")


def test_reg_06_claims_at_once_with_several_requests_queued_give_one_claim_at_a_time(racers):
    """With eight requests queued, six claims at once still claim exactly one."""
    for _ in range(25):
        reg.reset_state()
        for projection, scope in reg.STANDING_PAIRS:
            assert reg.queue_standing(projection, scope).status_code == 201
        answers = racers.race([J("projection-builder", "POST", CLAIM, base=BASES[i % 2], json={}) for i in range(6)])
        assert statuses(answers) == [200] * 6
        assert sum(1 for _, body, _ in answers if body["resumed"] is False) == 1
        assert len({body["build_id"] for _, body, _ in answers}) == 1
        assert count("SELECT count(*) AS n FROM reg.build_request WHERE status = 'claimed'") == 1
        assert count("SELECT count(*) AS n FROM reg.build") == 1
        assert reg.problems() == []


def test_a_slot_is_never_handed_out_twice_and_there_is_never_an_eleventh(racers):
    """Fourteen builds ask for a slot at the same moment, 30 rounds. As many as the Ontop pool
    holds (reg.SLOTS, 9 in the fixture's state) get one, each slot once; the others are told
    there is none."""
    slots, others = reg.SLOTS, 14 - reg.SLOTS
    for number in range(30):
        reg.reset_state()
        builds = reg.seed_building("risk", "eu-m001", 14)
        answers = racers.race([J("projection-builder", "POST", f"/v1/builds/{build_id}/reserve-slot",
                                 base=BASES[i % 2], json={}) for i, build_id in enumerate(builds)])
        got = [body["slot_no"] for status, body, _ in answers if status == 200]
        assert sorted(got) == list(range(1, slots + 1)), f"round {number}: slots {sorted(got)}"
        assert statuses(answers) == [200] * slots + [409] * others and codes(answers, 409) == {"no_free_slot"}
        rows = reg.sql("SELECT slot_no, state, build_id, generation FROM reg.slot WHERE pool = 'ontop' ORDER BY slot_no")
        assert len(rows) == slots and all(row["state"] == "assigned" and row["generation"] == 1 for row in rows)
        assert len({row["build_id"] for row in rows}) == slots
        assert count("SELECT count(*) AS n FROM reg.build WHERE status = 'testing'") == slots
        assert count("SELECT count(*) AS n FROM reg.build WHERE status = 'building' AND slot_no IS NULL") == others
        assert reg.problems() == []


def test_the_same_build_asking_twice_at_once_gets_one_slot(racers):
    for _ in range(30):
        reg.reset_state()
        build_id = reg.seed_building("risk", "eu-m001")[0]
        answers = racers.race([J("projection-builder", "POST", f"/v1/builds/{build_id}/reserve-slot",
                                 base=BASES[i % 2], json={}) for i in range(6)])
        assert statuses(answers) == [200] + [409] * 5
        assert codes(answers, 409) == {"build_state_conflict"}
        assert count("SELECT count(*) AS n FROM reg.slot WHERE state <> 'idle'") == 1
        assert reg.problems() == []


def test_two_switches_at_once_for_the_same_projection_and_scope_leave_exactly_one_live(racers):
    """Four tested builds of one projection and scope are published at the same moment, on
    top of a live one; 40 rounds. Never two live. Every switch that answered 200 has its
    event; a publish that lost answers 409 and its build is still `testing` (contract test 3)."""
    winners = collections.Counter()
    for number in range(40):
        reg.reset_state()
        reg.audit_reset()
        old = reg.make_live("risk", "eu-m001")["build"]["build_id"]
        builds = reg.seed_building("risk", "eu-m001", 4)
        manifests = {}
        for build_id in builds:
            assert reg.reserve(build_id).status_code == 200
            manifests[build_id] = reg.manifest_of(reg.seeded_row(build_id, "risk", "eu-m001"))
        answers = racers.race([publish_job(build_id, manifests[build_id], BASES[i % 2])
                               for i, build_id in enumerate(builds)])
        got = collections.Counter(status for status, _, _ in answers)
        assert set(got) <= {200, 409} and got[200] >= 1, answers
        assert codes(answers, 409) <= {"build_state_conflict"}
        live = reg.sql("SELECT build_id FROM reg.build WHERE status = 'live'")
        assert len(live) == 1, f"round {number}: {len(live)} live builds"
        won = [body["build"]["build_id"] for status, body, _ in answers if status == 200]
        assert live[0]["build_id"] in won
        by_status = collections.Counter(
            row["status"] for row in reg.sql("SELECT status FROM reg.build WHERE build_id = ANY(%s)", (builds,)))
        assert by_status["live"] == 1 and by_status["previous"] == got[200] - 1
        assert by_status["testing"] == got[409]
        assert reg.sql("SELECT status FROM reg.build WHERE build_id = %s", (old,))[0]["status"] == "previous"
        switched = [event for event in reg.audit_events("build.switched") if event["ids"]["build_id"] in builds]
        assert sorted(event["ids"]["build_id"] for event in switched) == sorted(won)
        # each switch replaced the build that was live just before it: the events form one chain
        chain = {event["fields"]["previous_build_id"] for event in switched}
        assert len(chain) == len(switched) and old in chain
        assert reg.resolve("risk", "eu-m001").json()["build"]["build_id"] == live[0]["build_id"]
        assert reg.problems() == []
        winners[got[200]] += 1
        # a loser can try again: it then replaces the winner
        losers = [build_id for build_id in builds if build_id not in won]
        if losers:
            again = reg.publish(losers[0], manifests[losers[0]])
            assert again.status_code == 200 and again.json()["replaced"]["build_id"] == live[0]["build_id"]
            assert reg.problems() == []
    print(f"concurrent switches, 40 rounds of 4: rounds by number of switches that went through: {dict(winners)}")


def test_a_first_switch_and_its_rivals_at_once_with_no_live_build_before(racers):
    """The same without an old build: there is no row to lock, only the unique index decides."""
    for number in range(40):
        reg.reset_state()
        builds = reg.seed_building("client", "eu-m002", 3)
        manifests = {}
        for build_id in builds:
            assert reg.reserve(build_id).status_code == 200
            manifests[build_id] = reg.manifest_of(reg.seeded_row(build_id, "client", "eu-m002"))
        answers = racers.race([publish_job(build_id, manifests[build_id], BASES[i % 2])
                               for i, build_id in enumerate(builds)])
        assert set(statuses(answers)) <= {200, 409} and 200 in statuses(answers), answers
        assert count("SELECT count(*) AS n FROM reg.build WHERE status = 'live'") == 1, number
        assert reg.problems() == []


def test_a_rollback_and_a_new_build_at_once_leave_exactly_one_live(racers):
    """The previous build (with a slot reserved for a rollback) and a newly tested build are
    published at the same moment, through the API only; 25 rounds."""
    for number in range(25):
        reg.reset_state()
        first = reg.make_live("risk", "eu-m001")
        reg.make_live("risk", "eu-m001", reason="age")
        assert reg.builder("POST", "/v1/slots/1/release", json={}).status_code == 200
        assert reg.reserve(first["build"]["build_id"]).status_code == 200
        third = reg.to_testing("risk", "eu-m001", reason="repair")
        answers = racers.race([
            publish_job(first["build"]["build_id"], first["manifest"], reg.REGISTRY, rollback=True),
            publish_job(third["build_id"], reg.manifest_of(third), reg.TWIN),
        ])
        assert set(statuses(answers)) <= {200, 409} and 200 in statuses(answers), answers
        assert count("SELECT count(*) AS n FROM reg.build WHERE status = 'live'") == 1, number
        assert reg.resolve("risk", "eu-m001").status_code == 200
        assert reg.problems() == []


def test_a_rollback_onto_a_draining_slot_and_the_release_of_that_slot_at_once_keep_the_live_build_on_a_slot(racers):
    """Right after a switch: the previous build still names its old slot, which drains. At the
    same moment the builder asks for a rollback to it and releases that slot, on two
    instances; 40 rounds. The rollback is refused every time (a draining slot is not a
    reserved one), the release goes through, and the live build keeps its own slot - never a
    live build without a slot."""
    for number in range(40):
        reg.reset_state()
        first = reg.make_live("risk", "eu-m001")
        second = reg.make_live("risk", "eu-m001", reason="age")
        old, new = first["build"]["build_id"], second["build"]["build_id"]
        answers = racers.race([
            publish_job(old, first["manifest"], BASES[number % 2], rollback=True),
            J("projection-builder", "POST", "/v1/slots/1/release", base=BASES[(number + 1) % 2], json={}),
        ])
        assert answers[0][0] == 409 and answers[0][1]["error"]["code"] == "build_state_conflict", (number, answers)
        assert answers[1][0] == 200, (number, answers)
        resolved = reg.resolve("risk", "eu-m001")
        assert resolved.status_code == 200
        build = resolved.json()["build"]
        assert (build["build_id"], build["status"], build["slot_no"], build["slot_identity"]) == \
            (new, "live", 2, "ontop-slot-02"), number
        rows = {row["build_id"]: row for row in reg.sql("SELECT build_id, status, slot_no FROM reg.build")}
        assert (rows[old]["status"], rows[old]["slot_no"]) == ("previous", None)
        assert count("SELECT count(*) AS n FROM reg.build WHERE status = 'live' AND slot_no IS NULL") == 0
        assert reg.problems() == []


def test_a_rollback_and_the_release_of_its_reserved_slot_at_once_give_one_or_the_other(racers):
    """A slot is reserved for a rollback. At the same moment the rollback is published and the
    reserved slot is released (the rollback is given up), on two instances; 40 rounds. Either
    the build is live on its slot and the release was refused, or the slot is idle and the
    publish was refused - never a live build without a slot, never a lost slot."""
    outcomes = collections.Counter()
    for number in range(40):
        reg.reset_state()
        first = reg.make_live("risk", "eu-m001")
        second = reg.make_live("risk", "eu-m001", reason="age")
        old, new = first["build"]["build_id"], second["build"]["build_id"]
        assert reg.builder("POST", "/v1/slots/1/release", json={}).status_code == 200
        assert reg.reserve(old).json()["slot_no"] == 1
        published, released = racers.race([
            publish_job(old, first["manifest"], BASES[number % 2], rollback=True),
            J("projection-builder", "POST", "/v1/slots/1/release", base=BASES[(number + 1) % 2], json={}),
        ])
        assert sorted((published[0], released[0])) == [200, 409], (number, published, released)
        slot = reg.sql("SELECT state, build_id FROM reg.slot WHERE pool = 'ontop' AND slot_no = 1")[0]
        live = reg.resolve("risk", "eu-m001").json()["build"]
        if published[0] == 200:
            assert released[1]["error"]["code"] == "slot_state_conflict"
            assert (live["build_id"], live["slot_no"]) == (old, 1) and slot == {"state": "assigned", "build_id": old}
            outcomes["rolled back"] += 1
        else:
            assert published[1]["error"]["code"] == "build_state_conflict"
            assert (live["build_id"], live["slot_no"]) == (new, 2) and slot == {"state": "idle", "build_id": None}
            assert reg.sql("SELECT slot_no FROM reg.build WHERE build_id = %s", (old,)) == [{"slot_no": None}]
            outcomes["given up"] += 1
        assert reg.problems() == []
    print(f"rollback against the release of its reserved slot, 40 rounds: {dict(outcomes)}")


def test_reg_02_a_reader_during_switches_always_gets_the_old_or_the_new_build_never_none():
    """REG-02. Four readers (two per instance) resolve and list the live build as fast as they
    can while the same projection and scope is switched 60 times. Thousands of reads: every
    one returns a build; no reader ever sees an older build after a newer one."""
    switches = 60
    first = reg.make_live("risk", "eu-m001")["build"]["build_id"]
    order = {first: 0}
    stop = threading.Event()
    seen = {index: [] for index in range(4)}
    failures = []

    def reader(index: int) -> None:
        client = httpx.Client(base_url=BASES[index % 2], timeout=30)
        try:
            while not stop.is_set():
                if index < 2:
                    token = reg.assertion("query-api", "POST", "/v1/builds/resolve")
                    answer = client.post("/v1/builds/resolve", headers={"X-IFP-Assertion": token}, json={
                        "projection": "risk", "wall_scope": "eu-m001", "time_pair": {"mode": "latest"}})
                    build_id = answer.json()["build"]["build_id"] if answer.status_code == 200 else None
                else:
                    token = reg.assertion("ask-service", "GET", "/v1/live-builds")
                    answer = client.get("/v1/live-builds", headers={"X-IFP-Assertion": token},
                                        params={"wall_scope": "eu-m001"})
                    items = answer.json()["items"] if answer.status_code == 200 else []
                    build_id = items[0]["build_id"] if len(items) == 1 else None
                if build_id is None:
                    failures.append((index, answer.status_code, answer.text[:200]))
                seen[index].append(build_id)
        except Exception as exc:  # a reader must not die silently
            failures.append((index, "exception", repr(exc)))
        finally:
            client.close()

    threads = [threading.Thread(target=reader, args=(index,)) for index in range(4)]
    for thread in threads:
        thread.start()
    try:
        to_retire = None
        for number in range(1, switches + 1):
            base = BASES[number % 2]
            testing = reg.to_testing("risk", "eu-m001", reason="age", base=base)
            published = reg.publish(testing["build_id"], reg.manifest_of(testing), base=base)
            assert published.status_code == 200, published.text
            order[testing["build_id"]] = number
            # the builder's clean-up, so that the ten slots are enough for all the switches
            replaced = published.json()["replaced"]
            assert reg.builder("POST", f"/v1/slots/{replaced['slot_no']}/release", json={}).status_code == 200
            if to_retire is not None:
                assert reg.builder("POST", f"/v1/builds/{to_retire}/retire", json={}).status_code == 200
            to_retire = replaced["build_id"]
    finally:
        stop.set()
        for thread in threads:
            thread.join(timeout=60)
    assert failures == [], failures[:5]
    total = sum(len(reads) for reads in seen.values())
    assert total >= 2000, f"only {total} reads were made during the switches"
    for index, reads in seen.items():
        assert len(reads) >= 200
        positions = [order[build_id] for build_id in reads]  # KeyError: a build that was never live
        assert positions == sorted(positions), f"reader {index} went back to an older build"
        assert len(set(positions)) >= 10  # the reader did see the switches happen
    assert len(reg.audit_events("build.switched")) == switches + 1
    print(f"REG-02: {total} reads during {switches} switches, none without a build; reads per reader: "
          f"{[len(reads) for reads in seen.values()]}")


def test_reg_02_readers_in_other_processes_during_one_switch(racers):
    """The same from other processes: one switch, and twelve reads sent from the same moment
    on, 4 milliseconds apart, so that they fall before, into and after the switch; 40 rounds.
    Each read gets the old or the new build."""
    resolve = {"projection": "risk", "wall_scope": "eu-m001", "time_pair": {"mode": "latest"}}
    seen = collections.Counter()
    for number in range(40):
        reg.reset_state()
        old = reg.make_live("risk", "eu-m001")["build"]["build_id"]
        testing = reg.to_testing("risk", "eu-m001", reason="age")
        jobs = [publish_job(testing["build_id"], reg.manifest_of(testing), BASES[number % 2])]
        jobs += [J("query-api", "POST", "/v1/builds/resolve", base=BASES[i % 2], json=resolve, delay=i * 0.004)
                 for i in range(12)]
        answers = racers.race(jobs)
        assert answers[0][0] == 200, answers[0]
        for status, body, _ in answers[1:]:
            assert status == 200, (number, status, body)
            assert body["build"]["build_id"] in (old, testing["build_id"])
            seen["old" if body["build"]["build_id"] == old else "new"] += 1
    assert seen["old"] > 0 and seen["new"] > 0, seen  # the reads did fall on both sides of the switch
    print(f"REG-02: reads sent around a switch, 40 rounds of 12: {dict(seen)}")


def test_a_retire_during_a_switch_never_removes_the_build_that_is_still_live(racers):
    """While a new build is switched in, five retire calls for the old build arrive, 5
    milliseconds apart from the moment the switch is sent; 40 rounds. The old build is live or holds a slot at every moment of the
    switch, so every retire is refused - and resolve never finds nothing."""
    refusals = collections.Counter()
    for number in range(40):
        reg.reset_state()
        old = reg.make_live("risk", "eu-m001")["build"]["build_id"]
        testing = reg.to_testing("risk", "eu-m001", reason="age")
        jobs = [publish_job(testing["build_id"], reg.manifest_of(testing), reg.REGISTRY)]
        jobs += [J("projection-builder", "POST", f"/v1/builds/{old}/retire", base=BASES[i % 2], json={},
                   delay=i * 0.005) for i in range(5)]
        jobs += [J("query-api", "POST", "/v1/builds/resolve", base=BASES[i % 2], delay=i * 0.004,
                   json={"projection": "risk", "wall_scope": "eu-m001", "time_pair": {"mode": "latest"}})
                 for i in range(6)]
        answers = racers.race(jobs)
        assert answers[0][0] == 200, answers[0]
        for status, body, _ in answers[1:6]:
            assert status == 409 and body["error"]["code"] in ("build_is_live", "slot_state_conflict"), (number, body)
            refusals[body["error"]["code"]] += 1
        for status, body, _ in answers[6:]:
            assert status == 200 and body["build"]["build_id"] in (old, testing["build_id"]), (number, body)
        rows = {row["build_id"]: row for row in reg.sql("SELECT build_id, status, slot_no, retired_at FROM reg.build")}
        assert (rows[old]["status"], rows[old]["retired_at"], rows[old]["slot_no"]) == ("previous", None, 1)
        assert rows[testing["build_id"]]["status"] == "live"
        assert reg.problems() == []
    print(f"retire during a switch, 40 rounds of 5 retires: {dict(refusals)}")


def test_a_retire_and_a_rollback_reservation_at_once_never_give_a_retired_build_a_slot(racers):
    """A previous build without a slot: at the same moment it is retired and a slot is reserved
    for its rollback (3 calls each); 40 rounds. Either it is retired and gets no slot, or it
    gets one slot and is not retired."""
    outcomes = collections.Counter()
    for number in range(40):
        reg.reset_state()
        first = reg.make_live("risk", "eu-m001")["build"]["build_id"]
        reg.make_live("risk", "eu-m001", reason="age")
        assert reg.builder("POST", "/v1/slots/1/release", json={}).status_code == 200
        jobs = []
        for i in range(3):
            jobs.append(J("projection-builder", "POST", f"/v1/builds/{first}/retire", base=BASES[i % 2], json={}))
            jobs.append(J("projection-builder", "POST", f"/v1/builds/{first}/reserve-slot", base=BASES[(i + 1) % 2],
                          json={}))
        random.shuffle(jobs)
        answers = racers.race(jobs)
        assert set(statuses(answers)) <= {200, 409}, answers
        row = reg.sql("SELECT status, slot_no, retired_at FROM reg.build WHERE build_id = %s", (first,))[0]
        holding = count("SELECT count(*) AS n FROM reg.slot WHERE build_id = %s", (first,))
        if row["status"] == "retired":
            assert row["slot_no"] is None and holding == 0, number
        else:
            assert row["status"] == "previous" and row["slot_no"] is not None and holding == 1, number
            assert row["retired_at"] is None
        outcomes[row["status"]] += 1
        assert reg.problems() == []
    print(f"retire against rollback reservation, 40 rounds: {dict(outcomes)}")


def test_the_same_build_request_from_six_callers_at_once_is_one_request_and_one_event(racers):
    for number in range(30):
        reg.reset_state()
        reg.audit_reset()
        body = reg.standing_body("risk", "eu-m001")
        answers = racers.race([J("first-builds", "POST", "/v1/build-requests", base=BASES[i % 2], json=body)
                               for i in range(6)])
        assert statuses(answers) == [200] * 5 + [201], (number, answers)
        assert len({answer["request_id"] for _, answer, _ in answers}) == 1
        assert count("SELECT count(*) AS n FROM reg.build_request") == 1
        events = reg.audit_events("build.requested")
        assert len(events) == 1
        assert [answer["audit_ref"] for status, answer, _ in answers if status == 201] == [events[0]["event_id"]]


def test_one_person_asking_for_six_builds_at_once_gets_three(racers):
    """The daily cap cannot be passed by asking quickly: six different time pairs at the same
    moment, by one person, to two instances; 30 rounds."""
    pairs = [(f"2026-0{month}-28", f"2026-0{month + 1}-15T23:59:59Z") for month in range(1, 7)]
    for number in range(30):
        reg.reset_state()
        answers = racers.race([
            J("query-api", "POST", "/v1/build-requests", base=BASES[i % 2],
              json=reg.requested_body("risk", "eu-m001", as_of=as_of, known_at=known_at))
            for i, (as_of, known_at) in enumerate(pairs)])
        assert statuses(answers) == [201, 201, 201, 429, 429, 429], (number, answers)
        assert codes(answers, 429) == {"queue_cap_reached"}
        assert count("SELECT count(*) AS n FROM reg.build_request") == 3


def test_one_approval_used_by_six_calls_at_once_adds_one_restriction(racers):
    """An approval is for one use. Six calls with the same token at the same moment; 30 rounds."""
    entities = [{"class": "ifp:Issuer", "id": "ISS-GL-0042"}]
    for number in range(30):
        reg.reset_state()
        reg.audit_reset()
        token = reg.approval("restriction_add", {"entities": entities})
        answers = racers.race([
            J("oversight-service", "POST", "/v1/restrictions", base=BASES[i % 2], headers={"X-IFP-Approval": token},
              json={"entities": entities, "reason_code": "inside_information"}) for i in range(6)])
        assert statuses(answers) == [201] + [409] * 5, (number, answers)
        assert codes(answers, 409) == {"approval_already_used"}
        assert count("SELECT count(*) AS n FROM reg.restriction") == 1
        assert len(reg.audit_events("restriction.added")) == 1


def test_one_restriction_removed_by_six_calls_at_once_is_removed_once(racers):
    entities = [{"class": "ifp:Issuer", "id": "ISS-GL-0042"}]
    for number in range(30):
        reg.reset_state()
        reg.audit_reset()
        made = reg.call("oversight-service", "POST", "/v1/restrictions",
                        headers={"X-IFP-Approval": reg.approval("restriction_add", {"entities": entities})},
                        json={"entities": entities, "reason_code": "inside_information"}).json()
        path = f"/v1/restrictions/{made['restriction_id']}"
        answers = racers.race([
            J("oversight-service", "DELETE", path, base=BASES[i % 2], headers={
                "X-IFP-Approval": reg.approval("restriction_remove", {"restriction_id": made["restriction_id"]})})
            for i in range(6)])
        assert statuses(answers) == [200] + [409] * 5, (number, answers)
        assert codes(answers, 409) == {"restriction_not_active"}
        assert len(reg.audit_events("restriction.removed")) == 1


def test_the_races_were_run_by_several_processes_against_two_instances(racers):
    assert len(racers.pids) == 14
    assert reg.REGISTRY != reg.TWIN
    for base in BASES:
        assert reg.http(base).get("/healthz").status_code == 200
