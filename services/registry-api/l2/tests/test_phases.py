"""The cases that need an action on a container between two steps: the audit stand-in
stopped, the database stopped, the service stopped or killed during a switch (REG-18).

A test cannot stop a container (no Docker socket is mounted anywhere), so checks/l2.sh does
it and runs these tests step by step, by marker. What one step must hand to the next is kept
as small JSON files on the volume mounted at /state.
"""

import threading
import time

import httpx
import pytest

import reg
from conftest import load, save
from test_audit import open_transactions
from test_restrictions import ISSUER, add, remove

pytestmark = pytest.mark.phase

RESOLVE = {"projection": "risk", "wall_scope": "eu-m001", "time_pair": {"mode": "latest"}}


def wait_for(condition, seconds: float, what: str):
    deadline = time.monotonic() + seconds
    while True:
        value = condition()
        if value:
            return value
        assert time.monotonic() < deadline, f"after {seconds} seconds: {what}"
        time.sleep(0.25)


def ready(base: str) -> bool:
    try:
        return httpx.get(base + "/readyz", timeout=5).status_code == 200
    except httpx.HTTPError:
        return False


def comparable(dump: dict) -> dict:
    """A dump as it comes back from a JSON file."""
    import json

    return json.loads(json.dumps(dump, default=str, sort_keys=True))


@pytest.mark.reset_only
def test_reset_the_registry_and_the_audit_stand_in():
    reg.audit_reset()
    reg.reset_state()
    assert reg.problems() == []


# ------------------------------------------------------------------ the audit service stopped


@pytest.mark.audit_prepare
def test_audit_prepare_a_live_build_a_tested_build_and_a_restriction():
    reg.audit_reset()
    reg.reset_state()
    old = reg.make_live("risk", "eu-m001")["build"]["build_id"]
    testing = reg.to_testing("risk", "eu-m001", reason="age")
    restriction = add(ISSUER).json()["restriction_id"]
    save("audit", {"old": old, "testing": testing, "restriction": restriction, "dump": comparable(reg.dump())})


@pytest.mark.audit_down
def test_contract_17_with_the_audit_service_stopped_no_audited_change_is_made():
    """The container of the audit stand-in is stopped: its name does not resolve, nothing answers."""
    with pytest.raises(httpx.HTTPError):
        httpx.get(reg.AUDIT + "/healthz", timeout=3)
    state = load("audit")
    testing = state["testing"]
    changes = {
        "add a restriction": lambda: add([{"class": "ifp:Issuer", "id": "ISS-GL-0099"}]),
        "remove a restriction": lambda: remove(state["restriction"]),
        "queue a standing build": lambda: reg.queue_standing("client", "eu-m002"),
        "switch": lambda: reg.publish(testing["build_id"], reg.manifest_of(testing)),
    }
    for name, change in changes.items():
        started = time.monotonic()
        answer = change()
        assert (answer.status_code, reg.code(answer)) == (503, "audit_unavailable"), (name, answer.text)
        assert time.monotonic() - started < 25, name
        assert comparable(reg.dump()) == state["dump"], name
    assert open_transactions() == 0
    # what needs no audit event goes on: the old build answers, the list is read, a wrong caller is refused
    assert httpx.get(reg.REGISTRY + "/readyz", timeout=5).status_code == 200
    resolved = reg.resolve("risk", "eu-m001")
    assert resolved.status_code == 200 and resolved.json()["build"]["build_id"] == state["old"]
    assert reg.call("query-api", "GET", "/v1/restrictions").status_code == 200
    refused = reg.call("ask-service", "GET", "/v1/restrictions")
    assert (refused.status_code, reg.code(refused)) == (403, "caller_not_allowed")
    assert refused.json()["error"]["audit_ref"] is None


@pytest.mark.audit_down
def test_an_instance_started_while_the_audit_service_is_down_is_healthy_and_serves_nothing():
    """checks/l2.sh restarted the second instance after it stopped the audit stand-in. It
    cannot write release.loaded, so it answers no /v1/ route (section 7) - and it did start."""
    assert httpx.get(reg.TWIN + "/healthz", timeout=5).status_code == 200
    answer = httpx.get(reg.TWIN + "/readyz", timeout=5)
    assert answer.status_code == 503
    assert answer.json()["checks"] == {"platform_db": True, "release_recorded": False}
    for identity, method, path, params, body in (
        ("query-api", "POST", "/v1/builds/resolve", None, RESOLVE),
        ("query-api", "GET", "/v1/restrictions", None, None),
        ("projection-builder", "POST", "/v1/build-requests/claim", None, {}),
    ):
        answer = reg.call(identity, method, path, params=params, json=body, base=reg.TWIN)
        assert (answer.status_code, reg.code(answer)) == (503, "registry_api_unavailable")


@pytest.mark.audit_back
def test_with_the_audit_service_back_the_waiting_instance_serves_and_the_changes_are_made():
    state = load("audit")
    wait_for(lambda: ready(reg.TWIN), 60, "the second instance did not write release.loaded")
    loaded = reg.audit_events("release.loaded")
    assert len(loaded) == 1 and loaded[0]["service"] == "registry-api"  # the restarted instance, once
    assert comparable(reg.dump()) == state["dump"]
    testing = state["testing"]
    published = reg.publish(testing["build_id"], reg.manifest_of(testing), base=reg.TWIN)
    assert published.status_code == 200, published.text
    assert published.json()["replaced"]["build_id"] == state["old"]
    assert remove(state["restriction"]).status_code == 200
    assert [event["event_type"] for event in reg.audit_events()] == ["release.loaded", "build.switched",
                                                                     "restriction.removed"]
    assert reg.problems() == []


# ------------------------------------------------------------------ the database stopped


@pytest.mark.db_prepare
def test_db_prepare_a_state_to_find_again():
    reg.audit_reset()
    reg.reset_state()
    live = reg.make_live("risk", "eu-m001")["build"]["build_id"]
    reg.make_live("client", "eu-m002")
    reg.queue_standing("research", "eu-public")
    restriction = add(ISSUER).json()["restriction_id"]
    marker = reg.sql("SELECT pg_postmaster_start_time() AS started")[0]["started"]
    save("db", {"live": live, "restriction": restriction, "dump": comparable(reg.dump()), "started": str(marker),
                "events": len(reg.audit_events())})


@pytest.mark.db_down
def test_contract_18_with_the_database_stopped_every_route_answers_registry_api_unavailable():
    for base in (reg.REGISTRY, reg.TWIN):
        assert httpx.get(base + "/healthz", timeout=5).status_code == 200  # alive, not ready
        answer = httpx.get(base + "/readyz", timeout=15)
        assert answer.status_code == 503 and answer.json()["checks"]["platform_db"] is False
        calls = (
            ("ask-service", "GET", "/v1/live-builds", {"wall_scope": "eu-m001"}, None, None),
            ("query-api", "POST", "/v1/builds/resolve", None, RESOLVE, None),
            ("oversight-service", "GET", "/v1/builds", {"wall_scope": "eu-m001"}, None, None),
            ("oversight-service", "GET", "/v1/slots", {"wall_scope": "eu-m001"}, None, None),
            ("query-api", "GET", "/v1/restrictions", None, None, None),
            ("first-builds", "POST", "/v1/build-requests", None, reg.standing_body("risk", "eu-m002"), None),
            ("projection-builder", "POST", "/v1/build-requests/claim", None, {}, None),
            ("projection-builder", "GET", "/v1/builds/due-for-retire", None, None, None),
            ("projection-builder", "POST", "/v1/slots/1/release", None, {}, None),
            ("oversight-service", "POST", "/v1/restrictions", None,
             {"entities": ISSUER, "reason_code": "inside_information"},
             {"X-IFP-Approval": reg.approval("restriction_add", {"entities": ISSUER})}),
        )
        for identity, method, path, params, body, headers in calls:
            answer = reg.call(identity, method, path, params=params, json=body, headers=headers, base=base)
            assert (answer.status_code, reg.code(answer)) == (503, "registry_api_unavailable"), (base, path)
            assert "platform-db" not in answer.text and "psycopg" not in answer.text
        # the allow-list does not need the database
        refused = reg.call("ask-service", "GET", "/v1/restrictions", base=base)
        assert (refused.status_code, reg.code(refused)) == (403, "caller_not_allowed")
    # no event was written for a change that was not made (a refused caller is still recorded)
    events = reg.audit_events()
    assert len([event for event in events if event["event_type"] != "call.refused"]) == load("db")["events"]


@pytest.mark.db_back
def test_dbp_02_after_the_database_restart_the_data_is_intact_and_the_service_goes_on_by_itself():
    """DBP-02 for the registry's data, and the service's side of contract test 18: no restart
    of registry-api is needed."""
    state = load("db")
    started = reg.sql("SELECT pg_postmaster_start_time() AS started")[0]["started"]
    assert str(started) != state["started"]  # the server did restart
    assert comparable(reg.dump()) == state["dump"]
    assert reg.sql("SELECT version FROM reg.schema_migration ORDER BY version") == [
        {"version": "0001"}, {"version": "0002"}, {"version": "0003"}]
    for base in (reg.REGISTRY, reg.TWIN):
        wait_for(lambda: ready(base), 30, f"{base} did not become ready again")
        resolved = reg.resolve("risk", "eu-m001", base=base)
        assert resolved.status_code == 200 and resolved.json()["build"]["build_id"] == state["live"]
        assert resolved.json()["restricted_entities"] == ISSUER
    claimed = reg.claim()
    assert claimed.status_code == 200 and claimed.json()["request"]["projection"] == "research"
    testing = claimed.json()
    assert reg.reserve(testing["build_id"]).status_code == 200
    assert reg.publish(testing["build_id"], reg.manifest_of(testing), base=reg.TWIN).status_code == 200
    assert reg.problems() == []


# ------------------------------------------------------------------ REG-18: stopped or killed during a switch


@pytest.mark.kill_prepare
def test_reg_18_prepare_a_switch_that_waits_for_its_audit_event():
    """An old build is live, a new one is tested. The publish of the new one is sent to the
    first instance; the audit stand-in holds the event build.switched, so the instance has
    made the switch inside its transaction and waits. checks/l2.sh stops or kills it now."""
    wait_for(lambda: ready(reg.REGISTRY) and ready(reg.TWIN), 60, "the instances are not ready")
    reg.audit_reset()
    reg.reset_state()
    old = reg.make_live("risk", "eu-m001")
    testing = reg.to_testing("risk", "eu-m001", reason="age")
    reg.audit_mode("hold", ["build.switched"])
    manifest = reg.manifest_of(testing)
    path = f"/v1/builds/{testing['build_id']}/publish"
    headers = {"X-IFP-Assertion": reg.assertion("projection-builder", "POST", path)}

    def switch():
        try:
            httpx.post(reg.REGISTRY + path, json={"manifest": manifest, "manifest_sha256": reg.sha256_of(manifest)},
                       headers=headers, timeout=300)
        except httpx.HTTPError:
            pass

    threading.Thread(target=switch, daemon=True).start()
    wait_for(lambda: reg.audit_state()["held"] == 1, 20, "the switch never asked for its audit event")
    assert open_transactions() == 1
    # what everybody else sees at this moment
    rows = {row["build_id"]: row["status"] for row in reg.sql("SELECT build_id, status FROM reg.build")}
    assert rows == {old["build"]["build_id"]: "live", testing["build_id"]: "testing"}
    save("kill", {"old": old["build"]["build_id"], "testing": testing, "manifest": manifest,
                  "dump": comparable(reg.dump()), "events": len(reg.audit_events("build.switched"))})


@pytest.mark.kill_check
def test_reg_18_after_the_stop_during_the_switch_the_state_is_fully_old():
    """The first instance is gone. Its transaction never committed: the database holds the
    state from before the switch, whole - the old build live on its slot, the new one still
    tested on its own - and the other instance answers from it."""
    state = load("kill")
    with pytest.raises(httpx.HTTPError):
        httpx.get(reg.REGISTRY + "/healthz", timeout=3)
    wait_for(lambda: open_transactions() == 0, 60, "the transaction of the stopped instance is still open")
    assert comparable(reg.dump()) == state["dump"]
    assert reg.problems() == []
    resolved = reg.resolve("risk", "eu-m001", base=reg.TWIN)
    assert resolved.status_code == 200 and resolved.json()["build"]["build_id"] == state["old"]
    shown = reg.call("ask-service", "GET", "/v1/live-builds", params={"wall_scope": "eu-m001"}, base=reg.TWIN)
    assert [item["build_id"] for item in shown.json()["items"]] == [state["old"]]
    # Let the stand-in go on. The held event may or may not be stored now: an event without its
    # change is the one direction that can happen (README, "Choices"); a change without its
    # event is the one that must not, and the tables above show there was no change.
    reg.audit_release()
    reg.audit_mode("ok")
    time.sleep(1)
    assert len(reg.audit_events("build.switched")) - state["events"] in (0, 1)


@pytest.mark.kill_after
def test_reg_18_after_the_restart_the_service_serves_the_old_build_and_the_switch_can_be_made():
    state = load("kill")
    wait_for(lambda: ready(reg.REGISTRY), 90, "the restarted instance did not become ready")
    assert comparable(reg.dump()) == state["dump"]
    assert reg.resolve("risk", "eu-m001").json()["build"]["build_id"] == state["old"]
    testing = state["testing"]
    # The builder repeats the publish it never got an answer for, with the manifest it has.
    # Whether or not the audit stand-in stored the event of the first try, the trail holds
    # exactly one build.switched for this switch afterwards: the repeat carries the same key.
    published = reg.publish(testing["build_id"], state["manifest"])
    assert published.status_code == 200, published.text
    assert published.json()["replaced"]["build_id"] == state["old"]
    of_this_switch = [event for event in reg.audit_events("build.switched")
                      if event["ids"]["build_id"] == testing["build_id"]]
    assert len(of_this_switch) == 1 and of_this_switch[0]["event_id"] == published.json()["audit_ref"]
    assert len(reg.audit_events("build.switched")) == state["events"] + 1
    rows = {row["build_id"]: row["status"] for row in reg.sql("SELECT build_id, status FROM reg.build")}
    assert rows == {state["old"]: "previous", testing["build_id"]: "live"}  # fully new
    for base in (reg.REGISTRY, reg.TWIN):
        assert reg.resolve("risk", "eu-m001", base=base).json()["build"]["build_id"] == testing["build_id"]
    assert reg.problems() == []
