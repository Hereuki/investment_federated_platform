"""Level L3, branch 27: QRY-22 (and BLD-18, the cut-off rule of fix E4 seen from the query API)
on the stack of checks/l2.sh, step 7b: the real registry queue, the real builder, policy engine
and Neo4j slots, first-builds having made the eight EU builds (8 slots assigned, 2 idle).

    1  rob.risk, risk x eu-m001, as-of 2026-06-30 known-at 2026-06-30T23:59:59Z: request_build
       202 queued, build.requested in the trail; called again until 200 done (the contract's
       way to follow a request); a session with that fixed time pair reads fund_holding_weight
       from the temporary build: 4.0 (demo-world.md 7.2, what was known then); the registry's
       build is kind requested, expires 24 h after live_at, its manifest says structural tests
       only; then it is expired (as the builder's command `expire` does) and its slot is idle
    2  clara.client, client x eu-m001, the same pair: the build leaves out internal.engagements,
       the one source that does not state when its rows became available (sources_left_out)
    3  rob.risk again: two more pairs at once, both 202 (rows 2 and 3 of his day); a fourth pair
       429 queue_cap_reached. The first of the two goes live (known-at 2026-07-15: 4.2, the
       restated figure); the second is refused by the policy engine at claim, no_free_slot,
       because a requested build is live and only one slot is idle; the live one is expired

Expected values are named by their case (demo-world.md 7.2, P1), as the test plan names them.
Written in branch 27; first run at integration.
"""

from __future__ import annotations

import datetime

import pytest

import lib

RISK_EARLY = {"as_of": "2026-06-30", "known_at": "2026-06-30T23:59:59Z"}       # P1: 4.0
RISK_RESTATED = {"as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"}    # P1: 4.2
RISK_OTHER = {"as_of": "2026-06-30", "known_at": "2026-07-16T23:59:59Z"}
RISK_FOURTH = {"as_of": "2026-06-30", "known_at": "2026-07-17T23:59:59Z"}
P1 = {"fund": "FND-GL-0001", "instrument": "INS-GL-0003"}
BUILD_WAIT = 420


def request_build(session: dict, pair: dict):
    return lib.ask(session, "request_build", pair)


def follow(session: dict, pair: dict, request_id: str) -> dict:
    """Wait until the request is finished, reading it at the registry as query-api does
    (5.7, with the session's wall scope). Once it is done, request_build answers 200 with the
    same request (a refused or failed request is not returned again: a new call would be a new
    request)."""
    scope = session["session"]["wall_scope"]

    def finished():
        response = lib.call("query-api", lib.REGISTRY, "GET", f"/v1/build-requests/{request_id}",
                            params={"wall_scope": scope})
        assert response.status_code == 200, response.text
        state = response.json()
        return state if state["status"] in ("done", "failed", "refused") else None
    state = lib.wait(finished, timeout=BUILD_WAIT, every=3, what="the requested build")
    if state["status"] == "done":
        again = request_build(session, pair)
        assert again.status_code == 200 and again.json()["status"] == "done", again.text
        assert again.json()["request_id"] == request_id and again.json()["build_id"] == state["build_id"]
    return state


def as_builder(method: str, path: str, **kw):
    return lib.call("projection-builder", lib.REGISTRY, method, path, **kw)


def expire_and_wait(build_id: str) -> None:
    """What `python -m app.cli expire --build B` does: the registry ends the life now; the
    builder retires it in its next round, so its slot is idle again."""
    response = as_builder("POST", f"/v1/builds/{build_id}/expire", json_body={})
    assert response.status_code == 200, response.text
    lib.wait(lambda: as_builder("GET", f"/v1/builds/{build_id}").json()["status"] == "retired", timeout=120,
             what="the expired build retired")
    lib.wait(lambda: sum(1 for s in as_builder("GET", "/v1/slots").json()["items"] if s["state"] == "idle") >= 2,
             timeout=120, what="two idle slots again")


def parse(text: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))


@pytest.mark.builds
def test_qry_22_requested_build_queued_followed_and_answered_from_the_temporary_build():
    slots = as_builder("GET", "/v1/slots").json()["items"]
    idle_before = {s["slot_no"] for s in slots if s["state"] == "idle"}
    assert len(idle_before) >= 2, "the test needs the two spare slots of the cell"
    holder_session = lib.open_session("risk", "eu-m001", username="rob.risk")
    first = request_build(holder_session, RISK_EARLY)
    assert first.status_code == 202 and first.json()["status"] == "queued", first.text
    request_id = first.json()["request_id"]
    events = lib.audit_rows("SELECT event_type, fields FROM aud.event WHERE event_type = 'build.requested' "
                            "AND fields->>'request_id' = %s", (request_id,))
    assert len(events) == 1 and events[0]["fields"]["time_mode"] == "fixed"
    done = follow(holder_session, RISK_EARLY, request_id)
    assert done["status"] == "done" and done["request_id"] == request_id and done["build_id"]
    lib.close_session(holder_session["session"]["sid"])

    build = as_builder("GET", f"/v1/builds/{done['build_id']}").json()
    assert build["kind"] == "requested" and build["time_mode"] == "fixed" and build["status"] == "live"
    assert (build["as_of"], build["known_at"]) == (RISK_EARLY["as_of"], RISK_EARLY["known_at"])
    assert build["slot_no"] in idle_before                                       # a spare slot
    assert parse(build["expires_at"]) - parse(build["live_at"]) == datetime.timedelta(hours=24)
    assert build["manifest"]["publish_tests"]["mode"] == "structural"           # fix E4: structural only
    assert build["sources_left_out"] == []                                       # risk: every source states it

    fixed = lib.open_session("risk", "eu-m001", username="rob.risk", time_pair={"mode": "fixed", **RISK_EARLY})
    answer = lib.ask(fixed, "fund_holding_weight", P1)
    assert answer.status_code == 200, answer.text
    body = answer.json()["body"]
    assert body["build"]["build_id"] == done["build_id"]
    assert body["time_pair"] == {"mode": "fixed", **RISK_EARLY}
    assert [fact["values"]["weight_pct"] for fact in body["facts"]] == ["4.0"]   # P1, what was known then
    lib.close_session(fixed["session"]["sid"])
    expire_and_wait(done["build_id"])


@pytest.mark.builds
def test_bld_18_a_requested_client_build_names_the_source_it_left_out():
    session = lib.open_session("client", "eu-m001", username="clara.client")
    asked = request_build(session, RISK_EARLY)
    assert asked.status_code == 202, asked.text
    done = follow(session, RISK_EARLY, asked.json()["request_id"])
    lib.close_session(session["session"]["sid"])
    assert done["status"] == "done", done
    build = as_builder("GET", f"/v1/builds/{done['build_id']}").json()
    assert build["sources_left_out"] == ["internal.engagements"]
    assert build["manifest"]["sources_left_out"] == ["internal.engagements"]
    assert "internal.engagements" not in [s["data_product"] for s in build["manifest"]["sources"]]
    expire_and_wait(done["build_id"])


@pytest.mark.builds
def test_qry_22_above_the_cap_of_one_person_and_a_second_build_while_one_is_live():
    session = lib.open_session("risk", "eu-m001", username="rob.risk")
    restated, other = request_build(session, RISK_RESTATED), request_build(session, RISK_OTHER)
    assert (restated.status_code, other.status_code) == (202, 202), (restated.text, other.text)
    fourth = request_build(session, RISK_FOURTH)
    assert fourth.status_code == 429 and fourth.json()["error"]["code"] == "queue_cap_reached", fourth.text
    live = follow(session, RISK_RESTATED, restated.json()["request_id"])
    refused = follow(session, RISK_OTHER, other.json()["request_id"])
    lib.close_session(session["session"]["sid"])
    assert live["status"] == "done", live
    assert (refused["status"], refused["refusal_code"]) == ("refused", "no_free_slot"), refused  # BLD-19
    fixed = lib.open_session("risk", "eu-m001", username="rob.risk", time_pair={"mode": "fixed", **RISK_RESTATED})
    answer = lib.ask(fixed, "fund_holding_weight", P1)
    assert answer.status_code == 200, answer.text
    assert [fact["values"]["weight_pct"] for fact in answer.json()["body"]["facts"]] == ["4.2"]  # P1, restated
    lib.close_session(fixed["session"]["sid"])
    expire_and_wait(live["build_id"])
