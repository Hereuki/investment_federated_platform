"""The paths that name a turn: ownership, cancel, reading a stored turn, feedback; the contexts and
suggestions; follow-ups; the later branches (contract 5.1, 5.2, 5.5 to 5.9; ASK-03 in small,
ASK-18, ASK-23; contract cases 7, 9, 10, 13 to 15, 18, 22, 23, 26)."""

from __future__ import annotations

import pytest

from neighbours import SLICE_QUESTION


def code(response) -> str:
    return response.json()["error"]["code"]


def answered(ask, **kw) -> dict:
    response = ask.turn(**kw)
    assert response.status_code == 201, response.text
    turn = response.json()
    events = ask.events(turn["turn_id"], kw.get("who", "rob"))
    assert events[-1][2]["status"] == "answered", events[-1]
    return turn


# ------------------------------------------------------------------ 5.1 and 5.2


def test_contexts_list_views_agents_and_model_routes(ask):
    response = ask.call("GET", "/v1/contexts")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["next_cursor"] is None
    by_id = {item["context_id"]: item for item in body["items"]}
    assert list(by_id) == ["eu-m001", "eu-m002", "eu-public"]
    m001 = by_id["eu-m001"]
    assert (m001["label"], m001["region"], m001["barrier"]) == ("Mandate M-EU-001 (EU)", "EU", "mandate")
    assert m001["walls"] == [{"id": "M-EU-001", "kind": "mandate", "label": "Mandate M-EU-001"}]
    (risk,) = m001["agents"]
    assert risk["agent"] == "risk" and risk["default"] is True and risk["display_name"] == "Risk agent"
    assert risk["description"].startswith("Holdings, factor exposures")
    assert risk["view"]["state"] == "live" and risk["view"]["max_age_hours"] == 168
    assert risk["view"]["built_at"] == ask.platform.live[("eu-m001", "risk")]["published_at"]
    assert risk["model_route"] == {"route": "local", "engine": "stub", "rule": "walled-or-resident",
                                   "hosted_configured": False}
    assert m001["automatic_model_routes"] == ["local"] and m001["cross_region"] == []
    public = by_id["eu-public"]
    assert public["barrier"] == "none" and public["walls"] == []
    assert public["agents"][0]["view"] == {"state": "missing", "built_at": None, "max_age_hours": 168}


def test_contexts_without_registry_and_gateway_are_still_listed(ask):
    ask.platform.registry_down = True
    ask.platform.gateway_down = True
    body = ask.call("GET", "/v1/contexts").json()
    risk = body["items"][0]["agents"][0]
    assert risk["view"]["state"] == "missing" and risk["model_route"]["route"] == "none"
    assert body["items"][0]["automatic_model_routes"] == []
    assert ask.platform.of_type("call.refused") == []


def test_a_person_with_no_context_gets_an_empty_list(ask):
    assert ask.call("GET", "/v1/contexts", "nina").json() == {"items": [], "next_cursor": None}


def test_suggestions_of_the_scope_and_the_cell(ask):
    body = ask.call("GET", "/v1/contexts/eu-m001/suggestions").json()
    ids = [item["id"] for item in body["items"]]
    assert "risk-q1" in ids and "risk-q2" in ids and "risk-q1-m002" not in ids and "risk-slice" not in ids
    q1 = next(item for item in body["items"] if item["id"] == "risk-q1")
    assert q1 == {"id": "risk-q1", "agent": "risk", "question": "What are the largest factor exposures of mandate "
                                                                "M-EU-001?"}
    assert "{CELL}" not in str(body)


def test_suggestions_refusals(ask):
    clara = ask.call("GET", "/v1/contexts/eu-m001/suggestions", "clara").json()
    assert {item["agent"] for item in clara["items"]} <= {"client"}
    assert code(ask.call("GET", "/v1/contexts/eu-m002/suggestions", "clara")) == "not_entitled"
    assert ask.call("GET", "/v1/contexts/eu-nowhere/suggestions").status_code == 404
    assert ask.call("GET", "/v1/contexts/us-m001/suggestions").status_code == 404


# ------------------------------------------------------------------ case 7 / ASK-03 in small: ownership


def test_case7_another_person_gets_not_found_on_every_path_and_each_is_audited(ask):
    turn = answered(ask)
    path = f"/v1/turns/{turn['turn_id']}"
    calls = [("GET", path + "/events", None), ("POST", path + "/cancel", None), ("GET", path, None),
             ("POST", path + "/feedback", {"rating": 1, "category": "helpful"})]
    for method, url, body in calls:
        response = ask.call(method, url, "clara", body=body)
        assert response.status_code == 404 and code(response) == "not_found", (url, response.text)
        assert response.json()["error"]["audit_ref"] is not None
    ask.platform.persons["clara"].items.append(dict(ask.platform.persons["rob"].items[0]))
    follow = ask.turn(who="clara", conversation=turn["conversation_id"])
    assert follow.status_code == 404 and code(follow) == "not_found"
    refused = ask.platform.of_type("call.refused")
    assert len(refused) == 5
    clara = "person:" + ask.platform.persons["clara"].sub
    assert all(e["ids"]["actor"] == clara and e["reason_code"] == "not_found" for e in refused)
    unknown = ask.call("GET", "/v1/turns/trn_" + "0" * 32, "clara")
    assert unknown.status_code == 404 and unknown.json()["error"]["message"] == response.json()["error"]["message"]


def test_case9_a_follow_up_in_another_persons_conversation(ask):
    turn = answered(ask)
    ask.platform.persons["clara"].items.append(dict(ask.platform.persons["rob"].items[0]))
    response = ask.turn(who="clara", conversation=turn["conversation_id"])
    assert response.status_code == 404 and code(response) == "not_found"


# ------------------------------------------------------------------ cases 9 and 10, ASK-18: follow-ups


def test_case9_a_follow_up_receives_the_earlier_turn_as_history(ask):
    first = answered(ask)
    second = answered(ask, conversation=first["conversation_id"], question="And which moved least?")
    assert second["seq"] == 2 and second["conversation_id"] == first["conversation_id"]
    run = ask.platform.runs[ask.row(second["turn_id"])["run_id"]]
    (earlier,) = run.history
    assert earlier["seq"] == 1 and earlier["question"] == SLICE_QUESTION and len(earlier["envelopes"]) == 1
    reopened = [e for e in ask.platform.of_type("answer.reopened") if e["fields"].get("purpose") == "history"]
    assert len(reopened) == 1
    assert ask.platform.agent_bodies[-1]["question"] == "And which moved least?"  # no earlier turn to the agent


def test_case10_a_turn_citing_a_fact_restricted_since_is_left_out_of_the_history(ask):
    first = answered(ask)
    stored = ask.platform.answers[ask.row(first["turn_id"])["answer_ref"]]
    ask.platform.restricted.add(stored["answer"]["citations"][0]["fact_id"])
    second = answered(ask, conversation=first["conversation_id"], question="And which moved least?")
    assert ask.platform.runs[ask.row(second["turn_id"])["run_id"]].history == []


@pytest.mark.parametrize("change", [{"context": "eu-m002"},
                                    {"time_pair": {"mode": "fixed", "as_of": "2026-06-30",
                                                   "known_at": "2026-07-15T23:59:59Z"}},
                                    {"agent": "research", "context": "eu-public"}])
def test_ask18_a_follow_up_that_changes_context_time_or_agent_is_pinned(ask, change):
    first = answered(ask)
    response = ask.turn(conversation=first["conversation_id"], **change)
    assert response.status_code == 409 and code(response) == "conversation_pinned"


def test_case9_a_follow_up_while_the_previous_turn_runs(make_ask):
    ask = make_ask(TURN_TIMEOUT_SECONDS=30)
    ask.platform.agent_mode = "endless"
    first = ask.turn().json()
    response = ask.turn(conversation=first["conversation_id"])
    assert response.status_code == 409 and code(response) == "turn_in_progress"
    assert ask.call("POST", f"/v1/turns/{first['turn_id']}/cancel").status_code == 200


# ------------------------------------------------------------------ case 13: cancel


def test_case13_cancel_a_running_turn_and_then_a_finished_one(make_ask):
    ask = make_ask(TURN_TIMEOUT_SECONDS=30)
    ask.platform.agent_mode = "endless"
    turn = ask.turn().json()
    import time

    deadline = time.monotonic() + 5
    while not ask.platform.agent_runs and time.monotonic() < deadline:
        time.sleep(0.02)
    response = ask.call("POST", f"/v1/turns/{turn['turn_id']}/cancel")
    assert response.status_code == 200, response.text
    assert response.json() == {"turn_id": turn["turn_id"], "status": "cancelled"}
    row = ask.row(turn["turn_id"])
    assert (row["status"], row["refusal_code"]) == ("cancelled", "cancelled")
    assert ask.platform.closed_reason(row["session_id"]) == "cancelled"
    assert ask.platform.runs[row["run_id"]].close_reason == "cancelled"
    assert row["run_id"] in ask.platform.agent_cancelled
    events = ask.events(turn["turn_id"])
    assert events[-2][1] == "error" and events[-2][2]["code"] == "cancelled"
    assert events[-1][2]["status"] == "cancelled"
    assert ask.platform.of_type("answer.filed") == []
    again = ask.call("POST", f"/v1/turns/{turn['turn_id']}/cancel")
    assert again.status_code == 409 and code(again) == "turn_finished"


# ------------------------------------------------------------------ cases 14, 15: reading a stored turn


def test_case14_read_an_unchanged_answer(ask):
    turn = answered(ask)
    response = ask.call("GET", f"/v1/turns/{turn['turn_id']}")
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["status"], body["content_state"], body["question"]) == ("answered", "shown", SLICE_QUESTION)
    assert body["route"]["model_route"] == {"route": "local", "engine": "stub", "rule": None, "hosted_configured": None}
    assert body["route"]["alternatives"] == [] and body["route"]["reason_code"] == "rule"
    assert len(body["answer"]["citations"]) == 8 and all(c["verified"] for c in body["answer"]["citations"])
    assert len(body["evidence"]) == 1 and body["evidence"][0]["verified"] is True
    assert body["receipt"]["audit_ref"] == ask.row(turn["turn_id"])["answer_ref"]
    assert body["receipt"]["model"]["engine"] == "stub" and body["refusal"] is None
    assert body["withheld"] == {"items_outside_view": 117, "standing_restriction_notice": False,
                                "sources_left_out": []}
    reopened = ask.platform.of_type("answer.reopened")
    assert [e["fields"].get("stage") or e["fields"].get("state") for e in reopened] == ["released", "shown"]
    fresh = [sid for sid, held in ask.platform.sessions.items() if held["claims"]["run"] is None]
    assert len(fresh) == 1 and ask.platform.closed_reason(fresh[0]) == "answer_filed"


def test_case14_read_after_a_restriction_shows_only_the_question(ask):
    turn = answered(ask)
    stored = ask.platform.answers[ask.row(turn["turn_id"])["answer_ref"]]
    ask.platform.restricted.add(stored["answer"]["citations"][2]["fact_id"])
    body = ask.call("GET", f"/v1/turns/{turn['turn_id']}").json()
    assert (body["content_state"], body["question"], body["answer"], body["evidence"]) == \
        ("restricted_since", SLICE_QUESTION, None, [])
    assert "FAC-VALUE" not in str(body)
    assert ask.platform.of_type("answer.reopened")[-1]["fields"]["state"] == "restricted_since"


def test_case14_read_after_the_person_lost_the_context(ask):
    turn = answered(ask)
    ask.platform.session_refusal = (403, "not_entitled")
    response = ask.call("GET", f"/v1/turns/{turn['turn_id']}")
    assert response.status_code == 403 and code(response) == "not_entitled"


def test_case14_read_after_erasure(ask):
    turn = answered(ask)
    ask.platform.erased.add(ask.row(turn["turn_id"])["answer_ref"])
    body = ask.call("GET", f"/v1/turns/{turn['turn_id']}").json()
    assert (body["content_state"], body["question"], body["answer"]) == ("erased", None, None)
    assert ask.platform.of_type("answer.reopened")[-1]["fields"]["state"] == "erased"


@pytest.mark.parametrize("down,expected", [("query_down", "query_api_unavailable"),
                                           ("audit_down", "audit_unavailable")])
def test_case15_read_with_a_callee_stopped(ask, down, expected):
    turn = answered(ask)
    setattr(ask.platform, down, True)
    response = ask.call("GET", f"/v1/turns/{turn['turn_id']}")
    assert response.status_code == 503 and code(response) == expected
    assert SLICE_QUESTION not in response.text


def test_case15_the_own_answer_reopened_event_cannot_be_written(ask):
    turn = answered(ask)
    ask.platform.audit_fail.add("answer.reopened")
    response = ask.call("GET", f"/v1/turns/{turn['turn_id']}")
    assert response.status_code == 503 and code(response) == "audit_unavailable"


def test_reading_a_running_turn_opens_no_session(make_ask):
    ask = make_ask(TURN_TIMEOUT_SECONDS=30)
    ask.platform.agent_mode = "endless"
    turn = ask.turn().json()
    sessions = len(ask.platform.sessions)
    body = ask.call("GET", f"/v1/turns/{turn['turn_id']}").json()
    assert (body["status"], body["content_state"], body["question"]) == ("running", "pending", None)
    assert len(ask.platform.sessions) == sessions
    ask.call("POST", f"/v1/turns/{turn['turn_id']}/cancel")


# ------------------------------------------------------------------ case 23: feedback


def test_case23_feedback(ask):
    turn = answered(ask)
    path = f"/v1/turns/{turn['turn_id']}/feedback"
    response = ask.call("POST", path, body={"rating": -1, "category": "stale"})
    assert response.status_code == 200, response.text
    assert response.json()["rating"] == -1 and response.json()["category"] == "stale"
    event = ask.platform.of_type("feedback.recorded")[-1]
    assert event["fields"] == {"answer_ref": ask.row(turn["turn_id"])["answer_ref"], "rating": "down",
                               "category": "stale", "incident": False}
    assert event["ids"]["actor"] == "person:" + ask.platform.persons["rob"].sub
    assert ask.call("POST", path, body={"rating": -1, "category": "should_not_see"}).status_code == 200
    assert ask.platform.of_type("feedback.recorded")[-1]["fields"]["incident"] is True
    assert ask.call("POST", path, body={"rating": 1, "category": "wrong"}).status_code == 422
    assert ask.call("POST", path, body={"rating": 1, "category": "helpful", "text": "nice"}).status_code == 422


def test_case23_feedback_on_a_refused_turn(ask):
    ask.platform.answer_mode = "no_evidence:live_needs_latest"
    turn = ask.turn().json()
    ask.events(turn["turn_id"])
    response = ask.call("POST", f"/v1/turns/{turn['turn_id']}/feedback", body={"rating": 1, "category": "helpful"})
    assert response.status_code == 409 and code(response) == "turn_not_answered"


# ------------------------------------------------------------------ 5.9 the pass-through (branch 31)


def test_ask23_an_oversight_request_is_passed_on_unchanged(ask):
    token = ask.platform.keycloak_token("rob")
    response = ask.call("POST", "/v1/oversight/approvals", token=token, body={"kind": "erasure"})
    assert response.status_code == 200 and response.json() == {"echo": "/v1/oversight/approvals"}
    (forwarded,) = ask.platform.oversight_calls
    assert forwarded["authorization"] == "Bearer " + token and forwarded["body"] == b'{"kind":"erasure"}'


def test_ask23_the_path_query_and_answer_pass_unchanged(ask):
    token = ask.platform.keycloak_token("rob")
    response = ask.call("GET", "/v1/steward/glossary/ifp:Issuer", token=token, params={"q": "is suer", "limit": "5"})
    assert response.status_code == 200 and response.json() == {"echo": "/v1/steward/glossary/ifp:Issuer"}
    (forwarded,) = ask.platform.oversight_calls
    assert forwarded["method"] == "GET" and "q=is+suer&limit=5" in forwarded["query"] and forwarded["body"] == b""
    response = ask.call("DELETE", "/v1/oversight/restrictions/rst_" + "1" * 32, token=token,
                        params={"reason_code": "correction"})
    assert response.status_code == 200 and ask.platform.oversight_calls[-1]["method"] == "DELETE"


def test_ask23_an_error_answer_of_oversight_service_is_passed_on_unchanged(ask, monkeypatch):
    import httpx

    def refuse(request, path):
        return httpx.Response(403, json={"error": {"code": "same_person", "message": "A second person must decide.",
                                                   "audit_ref": "evt_" + "4" * 32}})

    monkeypatch.setattr(ask.platform, "_oversight", refuse)
    response = ask.call("POST", "/v1/oversight/approvals/apr_" + "1" * 32 + "/decision", body={"decision": "approve"})
    assert response.status_code == 403
    assert response.json() == {"error": {"code": "same_person", "message": "A second person must decide.",
                                         "audit_ref": "evt_" + "4" * 32}}


def test_ask23_oversight_service_stopped(ask, monkeypatch):
    import httpx

    def stopped(request, path):
        raise httpx.ConnectError("oversight-service is stopped")

    monkeypatch.setattr(ask.platform, "_oversight", stopped)
    monkeypatch.setattr("app.passthrough.CONNECT_WAIT_SECONDS", 0.3)
    response = ask.call("GET", "/v1/oversight/approvals")
    assert response.status_code == 503 and code(response) == "oversight_service_unavailable"


def test_ask23_nothing_of_a_passed_request_is_stored_or_audited_here(ask):
    events, turns = len(ask.platform.events), len(ask.rt.store.turns)
    sessions = dict(ask.platform.sessions)
    assert ask.call("POST", "/v1/oversight/approvals", body={"kind": "erasure"}).status_code == 200
    assert len(ask.platform.events) == events and ask.platform.sessions == sessions
    assert len(ask.rt.store.turns) == turns


def test_case22_an_agent_identity_is_refused_on_the_pass_through(ask):
    response = ask.call("GET", "/v1/oversight/approvals", caller="agent-risk-m001")
    assert response.status_code == 403 and code(response) == "caller_not_allowed"


def test_case26_cross_region_broker_stopped(ask):
    response = ask.turn(cross_region={"cell": "us", "context_id": "us-m001"})
    assert response.status_code == 503 and code(response) == "xregion_broker_unavailable"
    assert ask.platform.sessions == {}


@pytest.mark.xfail(strict=True, reason="branch 34 feat/xregion-broker: legs, the pair list and the receipt's "
                                       "cross_region")
def test_case26_cross_region_with_the_header_opens_a_leg(ask):
    ask.platform.broker_up = True
    response = ask.turn(cross_region={"cell": "us", "context_id": "us-m001"},
                        extra={"X-IFP-Remote-Authorization": "Bearer remote"})
    assert response.status_code == 201
    events = ask.events(response.json()["turn_id"])
    receipt = next(data for _, kind, data in events if kind == "receipt")
    assert receipt["cross_region"]["cell"] == "us"


def test_case18_ark08_an_earlier_date_built_on_request_is_answered(ask, monkeypatch):
    """Branch 27: request_build at query-api (202 queued), the request followed at the registry
    with the turn's wall scope, build_progress at each change, then the answer from the new
    build, whose left-out sources are passed on."""
    monkeypatch.setitem(ask.rt.settings.__dict__, "build_poll_seconds", 0)  # past the validator: no wait
    ask.platform.left_out_on_request = ["internal.engagements"]
    time_pair = {"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"}
    turn = ask.turn(time_pair=time_pair, build_if_missing=True).json()
    events = ask.events(turn["turn_id"])
    assert events[-1][2]["status"] == "answered", events[-1]
    statuses = [(data["code"], data["detail"]) for _, kind, data in events if kind == "status"]
    codes = [c for c, _ in statuses]
    requested = [detail for c, detail in statuses if c == "build_requested"]
    assert len(requested) == 1 and requested[0]["request_id"].startswith("req_")
    assert [detail["state"] for c, detail in statuses if c == "build_progress"] == ["queued", "building", "testing",
                                                                                   "live"]
    assert codes.index("build_requested") < codes.index("reading_view") < codes.index("writing_answer")
    (asked,) = ask.platform.requested_builds
    assert asked["pair"] == time_pair and asked["caller"] == "ask-service"
    assert (asked["projection"], asked["wall_scope"]) == ("risk", "eu-m001")
    withheld = next(data for _, kind, data in events if kind == "withheld")
    assert withheld["sources_left_out"] == ["internal.engagements"]
    receipt = next(data for _, kind, data in events if kind == "receipt")
    assert receipt["audit_ref"].startswith("evt_")


@pytest.mark.parametrize("states,code", [
    ([{"status": "queued", "build_status": None},
      {"status": "refused", "build_status": "failed", "refusal_code": "no_free_slot"}], "no_free_slot"),
    ([{"status": "claimed", "build_status": "building"},
      {"status": "refused", "build_status": "failed", "refusal_code": "time_pair_not_allowed"}],
     "time_pair_not_allowed"),
    ([{"status": "claimed", "build_status": "testing"},
      {"status": "failed", "build_status": "failed", "failure_code": "publish_test_failed"}], "build_failed"),
])
def test_case18_a_requested_build_that_is_refused_or_fails_ends_the_turn_refused(ask, monkeypatch, states, code):
    monkeypatch.setitem(ask.rt.settings.__dict__, "build_poll_seconds", 0)  # past the validator: no wait
    ask.platform.build_states = states
    time_pair = {"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"}
    turn = ask.turn(time_pair=time_pair, agent="risk", build_if_missing=True).json()
    events = ask.events(turn["turn_id"])
    error = next(data for _, kind, data in events if kind == "error")
    assert (error["code"], error["can_build"]) == (code, False)
    assert events[-1][2]["status"] == "refused"
    assert ask.platform.runs == {}  # no run was opened: nothing was asked of a model


def test_case18_a_requested_build_not_ready_in_time_is_build_not_ready(ask, monkeypatch):
    monkeypatch.setitem(ask.rt.settings.__dict__, "build_poll_seconds", 0)  # past the validator: no wait
    monkeypatch.setitem(ask.rt.settings.__dict__, "build_wait_max_seconds", 1)
    ask.platform.build_states = [{"status": "claimed", "build_status": "building"}]
    time_pair = {"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"}
    turn = ask.turn(time_pair=time_pair, agent="risk", build_if_missing=True).json()
    events = ask.events(turn["turn_id"])
    assert next(data for _, kind, data in events if kind == "error")["code"] == "build_not_ready"
    assert events[-1][2]["status"] == "refused"


def test_case18_no_free_slot_at_request_build_ends_the_turn_refused(ask):
    import httpx

    ask.platform.request_build_answer = httpx.Response(
        503, json={"error": {"code": "no_free_slot", "message": "slots", "audit_ref": None}})
    time_pair = {"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"}
    turn = ask.turn(time_pair=time_pair, agent="risk", build_if_missing=True).json()
    events = ask.events(turn["turn_id"])
    assert next(data for _, kind, data in events if kind == "error")["code"] == "no_free_slot"
    assert events[-1][2]["status"] == "refused"
    assert len(ask.platform.requested_builds) == 1  # an answer, not a callee that is starting: asked once


def test_case18_an_earlier_date_without_a_view_and_without_build_if_missing(ask):
    time_pair = {"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"}
    turn = ask.turn(time_pair=time_pair, agent="risk").json()
    events = ask.events(turn["turn_id"])
    error = next(data for _, kind, data in events if kind == "error")
    assert (error["code"], error["can_build"]) == ("no_build_for_time_pair", True)
    assert events[-1][2]["status"] == "refused"


def test_case18_an_earlier_date_with_a_live_view_is_answered(ask):
    time_pair = {"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"}
    ask.platform.add_build("eu-m001", "risk", kind="requested", time_pair=time_pair,
                           sources_left_out=["internal.engagements"])
    turn = ask.turn(time_pair=time_pair, agent="risk").json()
    events = ask.events(turn["turn_id"])
    assert events[-1][2]["status"] == "answered"
    withheld = next(data for _, kind, data in events if kind == "withheld")
    assert withheld["sources_left_out"] == ["internal.engagements"]
    read = ask.call("GET", f"/v1/turns/{turn['turn_id']}").json()
    assert read["time"] == time_pair and read["withheld"]["sources_left_out"] == ["internal.engagements"]


def test_case18_the_registry_refuses_a_requested_build_for_the_daily_cap(ask):
    import httpx

    ask.platform.request_build_answer = httpx.Response(
        429, json={"error": {"code": "queue_cap_reached", "message": "cap", "audit_ref": None}})
    time_pair = {"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"}
    turn = ask.turn(time_pair=time_pair, agent="risk", build_if_missing=True).json()
    events = ask.events(turn["turn_id"])
    assert next(data for _, kind, data in events if kind == "error")["code"] == "queue_cap_reached"
