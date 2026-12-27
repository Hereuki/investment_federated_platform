"""POST /v1/turns and the life of a turn (contract 5.3, 5.4, section 6; test plan ASK-01, ASK-02,
ASK-05 to ASK-11, ASK-13 to ASK-15, ASK-21, ASK-22; contract cases 1 to 13, 16, 19 to 21, 24, 25)."""

from __future__ import annotations

import json
import re

import pytest

from ifp_common.ids import new_id

from conftest import parse_sse
from neighbours import LEAK, LEAK_TEXT, SLICE_FACTS, SLICE_QUESTION

ANSWERED_ORDER = ["status:checking_access", "route", "status:access_confirmed", "status:reading_view",
                  "status:calling_operation", "status:writing_answer", "status:filing_answer"]


def code(response) -> str:
    return response.json()["error"]["code"]


def kinds(events) -> list[str]:
    return [f"{kind}:{data['code']}" if kind == "status" else kind for _, kind, data in events]


def answered_turn(ask, **kw):
    response = ask.turn(**kw)
    assert response.status_code == 201, response.text
    turn = response.json()
    events = ask.events(turn["turn_id"], kw.get("who", "rob"))
    return turn, events


# ------------------------------------------------------------------ ASK-01, ASK-02, case 1, case 24


def test_ask01_a_turn_has_a_random_id_its_owner_and_context_and_no_text(ask):
    response = ask.turn()
    assert response.status_code == 201, response.text
    turn = response.json()
    assert re.fullmatch(r"trn_[0-9a-f]{32}", turn["turn_id"])
    assert re.fullmatch(r"cnv_[0-9a-f]{32}", turn["conversation_id"])
    assert turn["seq"] == 1 and turn["status"] == "running"
    assert turn["context"] == {"context_id": "eu-m001", "label": "Mandate M-EU-001 (EU)", "region": "EU"}
    assert turn["time"] == {"mode": "latest"}
    ask.events(turn["turn_id"])
    row = ask.row(turn["turn_id"])
    assert row["owner_sub"] == ask.platform.persons["rob"].sub
    assert row["wall_scope"] == "eu-m001"
    stored = json.dumps([ask.rt.store.turns, ask.rt.store.conversations], default=str)
    assert SLICE_QUESTION not in stored and "exposure" not in stored.lower()


def test_ask02_ten_thousand_turn_ids_never_repeat_and_have_128_random_bits():
    ids = {new_id("trn") for _ in range(10_000)}
    assert len(ids) == 10_000
    assert all(re.fullmatch(r"trn_[0-9a-f]{32}", value) for value in ids)


def test_case1_the_happy_path_events_order_answer_receipt_and_session(ask):
    turn, events = answered_turn(ask)
    names = kinds(events)
    assert names[:7] == ANSWERED_ORDER
    assert names[7:] == ["evidence", "text"] + ["citation"] * 8 + ["withheld", "receipt", "done"]
    assert [seq for seq, _, _ in events] == list(range(1, len(events) + 1))
    assert all(data["seq"] == seq and data["turn_id"] == turn["turn_id"] for seq, _, data in events)
    by_kind = {kind: data for _, kind, data in events}
    run = next(iter(ask.platform.runs.values()))
    assert by_kind["text"]["text"] == run.record["answer"]["text"]  # the answer of record, unchanged
    assert by_kind["done"]["status"] == "answered" and by_kind["done"]["evidence_state"] == "verified"
    receipt = by_kind["receipt"]
    (filed,) = ask.platform.of_type("answer.filed")
    assert receipt["audit_ref"] == filed["event_id"] == by_kind["done"]["receipt_ref"]
    assert receipt["model"] == {"route": "local", "engine": "stub", "name": "stub", "ran_in": "EU cell",
                                "plan_mode": "guided"}
    assert receipt["operations"][0]["name"] == "factor_exposure_changes"
    assert receipt["builds"][0]["max_age_seconds"] == 168 * 3600
    assert receipt["dropped_items"] == 0 and receipt["cross_region"] is None
    citations = [data for _, kind, data in events if kind == "citation"]
    assert [c["marker"] for c in citations] == list(range(1, 9)) and all(c["verified"] for c in citations)
    assert by_kind["withheld"] == dict(by_kind["withheld"], items_outside_view=117,
                                       standing_restriction_notice=False, sources_left_out=[])
    row = ask.row(turn["turn_id"])
    assert (row["status"], row["evidence_state"], row["answer_ref"], row["model_route"]) == \
        ("answered", "verified", filed["event_id"], "stub")
    assert ask.platform.closed_reason(row["session_id"]) == "answer_filed"
    assert filed["fields"]["operations"] == ["risk/factor_exposure_changes"]
    assert filed["fields"]["evidence_state"] == "verified" and filed["fields"]["agent"] == "risk"
    (question,) = ask.platform.of_type("question.received")
    assert question["with_session"] and question["payloads"][0] == {"kind": "question", "text": SLICE_QUESTION,
                                                                    "subjects": []}
    assert question["fields"] == {"agent": "risk", "routed": "automatic", "route_reason_code": "rule",
                                  "time_mode": "latest", "seq": 1}


def test_case1_the_figures_shown_come_from_the_verified_envelope(ask):
    _, events = answered_turn(ask)
    (envelope,) = [data["envelope"] for _, kind, data in events if kind == "evidence"]
    got = [(f["values"]["factor"], f["values"]["weekly_change"], f["values"]["previous_value"],
            f["values"]["exposure_value"]) for f in envelope["facts"]]
    assert got == SLICE_FACTS
    text = next(data["text"] for _, kind, data in events if kind == "text")
    assert text.index("FAC-MOMENTUM exposure of the M-EU-001 portfolio changed by -0.12 this week, from -0.19 to "
                      "-0.31") < text.index("FAC-SIZE") < text.index("FAC-VALUE")


def test_case24_no_question_or_answer_text_in_the_database_or_the_logs(ask, capsys):
    for _ in range(3):
        answered_turn(ask)
    stored = json.dumps([ask.rt.store.turns, ask.rt.store.conversations], default=str)
    out = capsys.readouterr().out
    for text in (SLICE_QUESTION, "changed by", "-0.31", "PRT-EU-M001", "eyJ"):
        assert text not in stored
        assert text not in out
    assert '"turn_created"' in out and '"turn_answered"' in out


# ------------------------------------------------------------------ the answer is released only after filing


def test_ask15_filing_fails_the_answer_is_not_released_and_the_session_is_closed(ask):
    ask.platform.audit_fail.add("answers")
    response = ask.turn()
    events = ask.events(response.json()["turn_id"])
    assert "text" not in kinds(events) and "evidence" not in kinds(events) and "receipt" not in kinds(events)
    error = next(data for _, kind, data in events if kind == "error")
    assert (error["code"], error["fatal"], error["can_build"]) == ("answer_not_recorded", True, False)
    assert events[-1][1] == "done" and events[-1][2]["status"] == "not_recorded"
    row = ask.row(response.json()["turn_id"])
    assert (row["status"], row["refusal_code"], row["answer_ref"]) == ("not_recorded", "answer_not_recorded", None)
    assert ask.platform.closed_reason(row["session_id"]) == "turn_failed"
    run = next(iter(ask.platform.runs.values()))
    assert run.close_reason == "turn_failed"
    assert not any(SLICE_FACTS[0][3] in json.dumps(data) for _, _, data in events)


def test_case2_text_is_never_in_the_stream_before_answer_filed(ask):
    _, events = answered_turn(ask)
    names = kinds(events)
    assert names.index("status:filing_answer") < names.index("text")
    (filed,) = ask.platform.of_type("answer.filed")
    text_event = next(data for _, kind, data in events if kind == "text")
    assert filed["event_time"] <= text_event["at"]


# ------------------------------------------------------------------ ASK-06, case 3: the question cannot be recorded


def test_ask06_the_question_cannot_be_recorded(ask):
    ask.platform.audit_fail.add("question.received")
    response = ask.turn()
    assert response.status_code == 503 and code(response) == "audit_unavailable"
    assert ask.rt.store.turns == {}
    (sid,) = ask.platform.sessions
    assert ask.platform.closed_reason(sid) == "turn_failed"
    assert ask.platform.runs == {} and ask.platform.agent_runs == []
    assert not [c for c in ask.platform.calls if c[0] == "llm-gateway-eu" and c[2] == "/v1/runs"]


# ------------------------------------------------------------------ ASK-05, case 8: credentials


@pytest.mark.parametrize("caller", ["agent-risk-m001", "llm-gateway", "wall-tests"])
def test_ask05_a_caller_other_than_the_portal_is_refused(ask, caller):
    response = ask.turn(caller=caller)
    assert response.status_code == 403 and code(response) == "caller_not_allowed"
    assert ask.rt.store.turns == {} and ask.platform.sessions == {}
    (refused,) = ask.platform.of_type("call.refused")
    assert refused["fields"]["caller"] == caller and refused["reason_code"] == "caller_not_allowed"


def test_case8_credentials(ask):
    p = ask.platform
    assert code(ask.turn(who=None)) == "unauthenticated"
    response = ask.turn(token=p.keycloak_token("rob", audience="ifp-portal-eu"))
    assert response.status_code == 401 and code(response) == "keycloak_wrong_audience"
    response = ask.turn(token=p.keycloak_token("rob", azp="sys-sample-dashboard", system="sample-dashboard"))
    assert response.status_code == 403 and code(response) == "keycloak_client_not_allowed"
    response = ask.turn(token=p.keycloak_token("rob", exp_in=-60))
    assert response.status_code == 401 and code(response) == "keycloak_token_invalid"
    path = "/v1/turns"
    response = ask.client.post(path, json={}, headers={"Authorization": "Bearer " + p.keycloak_token("rob")})
    assert response.status_code == 401 and code(response) == "assertion_missing"
    assert ask.rt.store.turns == {} and p.sessions == {}


def test_case8_an_expired_token_on_the_event_stream(ask):
    turn, _ = answered_turn(ask)
    response = ask.client.get(f"/v1/turns/{turn['turn_id']}/events", headers=ask.headers(
        "GET", f"/v1/turns/{turn['turn_id']}/events", token=ask.platform.keycloak_token("rob", exp_in=-60)))
    assert response.status_code == 401 and code(response) == "keycloak_token_invalid"


def test_identity_unavailable_without_keycloak_keys(make_ask, platform):
    platform.jwks_down = True
    ask = make_ask()
    response = ask.turn()
    assert response.status_code == 503 and code(response) == "identity_unavailable"


@pytest.mark.parametrize("change", [
    {"question": "   "}, {"question": "x" * 2001}, {"agent": "boss"}, {"context_id": "EU M001"},
    {"conversation_id": "cnv_short"}, {"shown_model_routes": ["local", "local"]}, {"shown_model_routes": ["model"]},
    {"time": {"mode": "fixed", "as_of": "2026-13-01", "known_at": "2026-12-01T00:00:00Z"}},
    {"time": {"mode": "fixed", "as_of": "2026-12-02", "known_at": "2026-12-01T00:00:00Z"}},
    {"time": {"mode": "fixed", "as_of": "2026-12-01", "known_at": "2099-12-01T00:00:00Z"}},
    {"time": {"mode": "later"}}, {"extra": 1}, {"build_if_missing": "yes"},
])
def test_case1_a_request_of_the_wrong_shape_is_refused(ask, change):
    body = {"question": SLICE_QUESTION, "context_id": "eu-m001", "conversation_id": None, "agent": "automatic",
            "time": {"mode": "latest"}, "shown_model_routes": ["local"], "build_if_missing": False,
            "cross_region": None}
    body.update(change)
    response = ask.call("POST", "/v1/turns", body=body)
    assert response.status_code == 422 and code(response) == "validation_failed"
    assert ask.rt.store.turns == {} and ask.platform.sessions == {}


def test_a_missing_field_is_refused(ask):
    body = {"question": SLICE_QUESTION, "context_id": "eu-m001", "agent": "automatic", "time": {"mode": "latest"},
            "shown_model_routes": ["local"], "build_if_missing": False, "cross_region": None}
    assert code(ask.call("POST", "/v1/turns", body=body)) == "validation_failed"


# ------------------------------------------------------------------ ASK-10, case 4: entitlement


def test_case4_a_context_not_in_the_persons_list(ask):
    response = ask.turn(who="clara", context="eu-m002")
    assert response.status_code == 403 and code(response) == "not_entitled"
    assert ask.rt.store.turns == {} and ask.platform.sessions == {} and ask.platform.runs == {}
    assert ask.platform.of_type("question.received") == []


@pytest.mark.parametrize("refusal", [(403, "not_entitled"), (403, "policy_denied"), (503, "policy_unavailable")])
def test_ask10_the_session_service_refuses_and_its_reason_reaches_the_caller(ask, refusal):
    ask.platform.session_refusal = refusal
    response = ask.turn()
    assert (response.status_code, code(response)) == refusal
    assert ask.rt.store.turns == {} and ask.platform.runs == {} and ask.platform.agent_runs == []
    assert ask.platform.of_type("question.received") == []


def test_the_session_service_down_with_keycloak_keys_cached(ask):
    assert ask.call("GET", "/v1/contexts").status_code == 200  # Keycloak's keys are now cached
    ask.platform.session_down = True
    response = ask.turn()
    assert response.status_code == 503 and code(response) == "session_service_unavailable"


# ------------------------------------------------------------------ ASK-07 to ASK-09, case 6: routing


def test_ask07_the_slice_question_is_routed_to_the_risk_agent_without_a_model(ask):
    turn = ask.turn().json()
    assert turn["route"] == {"agent": "risk", "display_name": "Risk agent", "routed": "automatic",
                             "reason_code": "rule", "alternatives": [],
                             "model_route": {"route": "local", "engine": "stub", "rule": "walled-or-resident",
                                             "hosted_configured": False}}
    ask.events(turn["turn_id"])
    # One agent: routed by rule, with no model and no embedding for the routing itself. Since branch 56b
    # the question and the agent's routing questions are embedded once to rank the run's candidates (ASK-26).
    assert SLICE_QUESTION in ask.platform.embedded and ask.platform.candidates_seen[-1]


def test_case6_similarity_routing_among_several_live_agents(ask):
    p = ask.platform
    for agent in ("client", "trading"):
        p.add_build("eu-m001", agent)
    turn = ask.turn("What are the largest factor exposures of mandate M-EU-001?", who="multi").json()
    assert (turn["route"]["agent"], turn["route"]["reason_code"]) == ("risk", "similarity")
    assert [a["agent"] for a in turn["route"]["alternatives"]] == ["client", "trading"]
    ask.events(turn["turn_id"], "multi")


def test_case6_below_the_threshold_the_role_default(ask):
    p = ask.platform
    for agent in ("client", "trading"):
        p.add_build("eu-m001", agent)
    p.persons["multi"].items[0]["agents"] = ["client", "risk", "trading"]
    turn = ask.turn("zebra quantum lighthouse", who="multi").json()
    assert (turn["route"]["agent"], turn["route"]["reason_code"]) == ("client", "role_default")


def test_case6_embedding_stopped_the_role_default(ask):
    p = ask.platform
    p.embedding_down = True
    for agent in ("client", "trading"):
        p.add_build("eu-m001", agent)
    turn = ask.turn("What are the largest factor exposures of mandate M-EU-001?", who="multi").json()
    assert (turn["route"]["agent"], turn["route"]["reason_code"]) == ("risk", "role_default")


def test_ask08_only_agents_with_a_live_view_and_none_is_a_refusal(ask):
    p = ask.platform
    p.live.clear()
    p.add_build("eu-m001", "trading")
    turn = ask.turn("What are the largest factor exposures of mandate M-EU-001?", who="multi").json()
    assert (turn["route"]["agent"], turn["route"]["reason_code"]) == ("trading", "rule")
    ask.events(turn["turn_id"], "multi")
    p.live.clear()
    response = ask.turn(who="multi")
    assert response.status_code == 409 and code(response) == "no_agent_for_context"
    assert ask.platform.of_type("question.received")[-1]["ids"]["turn_id"] == turn["turn_id"]


def test_registry_down_automatic_routing_has_no_candidate(ask):
    ask.platform.registry_down = True
    response = ask.turn()
    assert response.status_code == 409 and code(response) == "no_agent_for_context"


def test_ask09_a_named_agent_skips_routing_and_is_in_the_audit_event(ask):
    turn = ask.turn(agent="risk").json()
    assert (turn["route"]["routed"], turn["route"]["reason_code"]) == ("chosen", "chosen")
    (question,) = ask.platform.of_type("question.received")
    assert question["fields"]["routed"] == "chosen" and question["fields"]["route_reason_code"] is None
    ask.events(turn["turn_id"])
    row = ask.row(turn["turn_id"])
    assert (row["routed"], row["route_reason_code"]) == ("chosen", None)


def test_case6_a_named_agent_of_another_role(ask):
    response = ask.turn(agent="client")
    assert response.status_code == 403 and code(response) == "policy_denied"
    assert ask.platform.sessions == {}


def test_case6_a_named_agent_with_no_live_view_is_accepted_and_refused_later(ask):
    ask.platform.live.clear()
    response = ask.turn(agent="risk")
    assert response.status_code == 201
    events = ask.events(response.json()["turn_id"])
    error = next(data for _, kind, data in events if kind == "error")
    assert error["code"] == "build_unavailable" and events[-1][2]["status"] == "refused"


# ------------------------------------------------------------------ case 5: the model route


def test_case5_a_route_that_was_not_shown(ask):
    ask.platform.route = dict(ask.platform.route, route="hosted", backend="anthropic", model="claude-opus-5-5",
                              location="outside", plan_mode="model")
    response = ask.turn(shown=["local"])
    assert response.status_code == 409 and code(response) == "model_route_not_shown"
    assert ask.platform.sessions == {} and ask.platform.of_type("question.received") == []


def test_case5_the_route_changes_after_it_was_shown(ask):
    ask.platform.route_after_preview = dict(ask.platform.route, route="hosted", backend="anthropic",
                                            model="claude-opus-5-5", location="outside", plan_mode="model")
    turn = ask.turn(shown=["local"]).json()
    events = ask.events(turn["turn_id"])
    error = next(data for _, kind, data in events if kind == "error")
    assert error["code"] == "model_route_not_shown" and events[-1][2]["status"] == "refused"
    assert ask.platform.agent_runs == []


def test_no_model_permitted_is_a_refusal(ask):
    ask.platform.route = dict(ask.platform.route, route=None, backend=None, model=None, location=None,
                              plan_mode=None, permitted=[], refusal_code="no_model_permitted")
    turn = ask.turn(shown=["local"]).json()
    assert turn["route"]["model_route"]["route"] == "none"
    events = ask.events(turn["turn_id"])
    assert next(data for _, kind, data in events if kind == "error")["code"] == "no_model_permitted"


# ------------------------------------------------------------------ ASK-13, case 12: what the agent sends


def test_ask13_text_and_fact_values_in_the_agents_stream_never_reach_the_outgoing_stream(ask):
    ask.platform.agent_mode = "leaky"
    turn = ask.turn().json()
    raw = ask.events_raw(turn["turn_id"]).text
    assert LEAK not in raw and LEAK_TEXT not in raw
    events = parse_sse(raw)
    statuses = [data for _, kind, data in events if kind == "status"]
    assert {s["code"] for s in statuses} <= {"checking_access", "access_confirmed", "reading_view",
                                            "calling_operation", "writing_answer", "filing_answer"}
    for status in statuses:
        if status["code"] == "calling_operation":
            assert set(status["detail"]) == {"operation", "summary"}
            assert status["detail"]["operation"] == "factor_exposure_changes"
    assert events[-1][2]["status"] == "answered"


def test_case12_a_false_done_ends_the_turn_failed(ask):
    ask.platform.agent_mode = "false_done"
    turn = ask.turn().json()
    events = ask.events(turn["turn_id"])
    assert next(data for _, kind, data in events if kind == "error")["code"] == "run_failed"
    assert events[-1][2]["status"] == "failed" and "text" not in kinds(events)


def test_case12_a_stream_that_never_ends(make_ask):
    ask = make_ask(TURN_TIMEOUT_SECONDS=1)
    ask.platform.agent_mode = "endless"
    turn = ask.turn().json()
    events = ask.events(turn["turn_id"])
    assert next(data for _, kind, data in events if kind == "error")["code"] == "run_failed"
    assert events[-1][2]["status"] == "failed"
    run_id = ask.row(turn["turn_id"])["run_id"]
    assert run_id in ask.platform.agent_cancelled
    assert ask.platform.runs[run_id].close_reason == "turn_failed"


@pytest.mark.parametrize("mode,expected", [("busy", "agent_unavailable"), ("down", "agent_unavailable")])
def test_the_agent_cannot_start(ask, mode, expected):
    ask.platform.agent_mode = mode
    turn = ask.turn().json()
    events = ask.events(turn["turn_id"])
    assert next(data for _, kind, data in events if kind == "error")["code"] == expected
    assert ask.row(turn["turn_id"])["status"] == "failed"


def test_the_agent_receives_exactly_the_five_fields(ask):
    turn = ask.turn().json()
    ask.events(turn["turn_id"])
    (body,) = ask.platform.agent_bodies
    row = ask.row(turn["turn_id"])
    assert body == {"run_id": row["run_id"], "question": SLICE_QUESTION, "plan_mode": "guided",
                    "time_pair": {"mode": "latest"}, "cross_region": False}


# ------------------------------------------------------------------ ASK-14, case 11: the evidence check


@pytest.mark.parametrize("mode", ["bad_signature", "foreign"])
def test_ask14_a_bad_signature_and_another_session_are_dropped_and_counted(ask, mode):
    ask.platform.answer_mode = mode
    turn = ask.turn().json()
    events = ask.events(turn["turn_id"])
    evidence = [data for _, kind, data in events if kind == "evidence"]
    assert len(evidence) == 1
    assert all("FAC-BROKEN" not in json.dumps(e) and "FAC-FOREIGN" not in json.dumps(e) for e in evidence)
    citations = {data["marker"]: data for _, kind, data in events if kind == "citation"}
    assert citations[10] == dict(citations[10], fact_id=None, verified=False)
    if mode == "bad_signature":
        assert citations[9]["verified"] is False and citations[9]["fact_id"] is None
    done = events[-1][2]
    assert (done["status"], done["evidence_state"]) == ("answered", "incomplete")
    receipt = next(data for _, kind, data in events if kind == "receipt")
    dropped = 4 if mode == "bad_signature" else 2
    assert receipt["dropped_items"] == dropped and receipt["evidence_state"] == "incomplete"
    (filed,) = ask.platform.of_type("answer.filed")
    assert filed["fields"]["envelope_count"] == 1
    assert len(filed["fields"]["envelope_ids"]) == 1
    stored = ask.platform.answers[filed["event_id"]]
    assert all(c["marker"] <= 8 for c in stored["answer"]["citations"])


def test_case11_a_citation_to_an_unknown_fact(ask):
    ask.platform.answer_mode = "unknown_citation"
    events = ask.events(ask.turn().json()["turn_id"])
    citations = {data["marker"]: data for _, kind, data in events if kind == "citation"}
    assert citations[9]["verified"] is False and citations[9]["fact_id"] is None
    assert events[-1][2]["evidence_state"] == "incomplete"


def test_unresolved_citations_at_the_gateway_make_the_evidence_incomplete(ask):
    ask.platform.answer_mode = "unresolved"
    events = ask.events(ask.turn().json()["turn_id"])
    assert events[-1][2] == dict(events[-1][2], status="answered", evidence_state="incomplete")


# ------------------------------------------------------------------ cases 19 to 21: views, the model, operations


def test_case19_a_stale_view(ask):
    ask.platform.live.clear()
    ask.platform.add_build("eu-m001", "risk", age_hours=169)
    events = ask.events(ask.turn().json()["turn_id"])
    assert next(data for _, kind, data in events if kind == "error")["code"] == "build_too_stale"
    assert events[-1][2]["status"] == "refused"


def test_case20_the_model_declined_the_refusal_is_filed(ask):
    ask.platform.answer_mode = "refused"
    turn = ask.turn().json()
    events = ask.events(turn["turn_id"])
    error = next(data for _, kind, data in events if kind == "error")
    (filed,) = ask.platform.of_type("answer.filed")
    assert (error["code"], error["audit_ref"]) == ("model_refused", filed["event_id"])
    assert (filed["outcome"], filed["reason_code"]) == ("refused", "model_refused")
    assert ask.platform.answers[filed["event_id"]]["answer"] == {"text": "", "citations": []}
    assert "text" not in kinds(events) and events[-1][2]["status"] == "refused"
    read = ask.call("GET", f"/v1/turns/{turn['turn_id']}").json()
    assert read["refusal"] == {"code": "model_refused", "message": read["refusal"]["message"],
                               "audit_ref": filed["event_id"]}
    assert read["receipt"] is None and read["content_state"] == "none"


def test_no_approved_query_the_run_looked_nothing_up(ask):
    """Branch 39 (api/ask-service.md 5.4, api/web.md): the answer of record is refused with
    refusal.code no_approved_query: the refusal is filed with that reason, the turn ends refused
    with that code, and the message says what the agent can answer, from its compiled contract."""
    ask.platform.answer_mode = "nothing_looked_up"
    turn = ask.turn().json()
    events = ask.events(turn["turn_id"])
    error = next(data for _, kind, data in events if kind == "error")
    (filed,) = ask.platform.of_type("answer.filed")
    assert (error["code"], error["audit_ref"]) == ("no_approved_query", filed["event_id"])
    assert (filed["outcome"], filed["reason_code"]) == ("refused", "no_approved_query")
    assert error["message"].startswith("This agent has no approved query for this kind of question, so nothing "
                                       "was looked up. It can answer: ")
    description = ask.rt.release.agent("risk").description
    assert error["message"].endswith(" ".join(description.split()).rstrip(".") + ".")
    assert "text" not in kinds(events) and events[-1][2]["status"] == "refused"
    read = ask.call("GET", f"/v1/turns/{turn['turn_id']}").json()
    assert read["refusal"]["code"] == "no_approved_query" and read["refusal"]["audit_ref"] == filed["event_id"]
    assert read["refusal"]["message"] == error["message"]


def test_case21_an_operation_refused_and_no_evidence(ask):
    ask.platform.answer_mode = "no_evidence:live_needs_latest"
    events = ask.events(ask.turn().json()["turn_id"])
    assert next(data for _, kind, data in events if kind == "error")["code"] == "live_needs_latest"
    assert events[-1][2]["status"] == "refused" and ask.platform.of_type("answer.filed") == []


@pytest.mark.parametrize("failure,status,expected", [("transcript_too_large", "failed", "transcript_too_large"),
                                                     ("model_output_invalid", "failed", "run_failed"),
                                                     ("policy_unavailable", "failed", "policy_unavailable"),
                                                     ("no_model_permitted", "refused", "no_model_permitted")])
def test_a_failed_run_at_the_gateway(ask, failure, status, expected):
    ask.platform.answer_mode = "failed:" + failure
    events = ask.events(ask.turn().json()["turn_id"])
    assert next(data for _, kind, data in events if kind == "error")["code"] == expected
    assert events[-1][2]["status"] == status


@pytest.mark.parametrize("refusal,expected", [((413, "transcript_too_large"), "transcript_too_large"),
                                              ((503, "audit_unavailable"), "run_failed"),
                                              ((409, "question_mismatch"), "run_failed")])
def test_the_gateway_refuses_to_open_the_run(ask, refusal, expected):
    ask.platform.open_refusal = refusal
    events = ask.events(ask.turn().json()["turn_id"])
    assert next(data for _, kind, data in events if kind == "error")["code"] == expected
    assert ask.platform.agent_runs == []


def test_the_gateway_down_after_the_turn_was_accepted(ask):
    ask.platform.runs_down = True
    turn = ask.turn().json()
    events = ask.events(turn["turn_id"])
    assert next(data for _, kind, data in events if kind == "error")["code"] == "llm_gateway_unavailable"


# ------------------------------------------------------------------ case 25: too many turns in progress


def test_case25_too_many_turns_in_progress(make_ask):
    ask = make_ask(TURN_TIMEOUT_SECONDS=30)
    ask.platform.agent_mode = "endless"
    first, second = ask.turn().json(), ask.turn().json()
    response = ask.turn()
    assert response.status_code == 429 and code(response) == "too_many_turns"
    for turn in (first, second):
        assert ask.call("POST", f"/v1/turns/{turn['turn_id']}/cancel").status_code == 200


# ------------------------------------------------------------------ ASK-21, case 16: resume


def test_ask21_resume_from_the_last_event_id_with_no_repeat_and_no_gap(ask):
    turn, events = answered_turn(ask)
    total = len(events)
    for last in (3, 7, total - 1):
        again = ask.events(turn["turn_id"], last_event_id=last)
        assert [seq for seq, _, _ in again] == list(range(last + 1, total + 1))
        assert again == events[last:]
    again = ask.events(turn["turn_id"], after=5)
    assert [seq for seq, _, _ in again] == list(range(6, total + 1))
    both = ask.events(turn["turn_id"], after=2, last_event_id=9)  # the header wins
    assert both[0][0] == 10


def test_ask21_the_first_line_and_the_headers_of_the_stream(ask):
    turn, _ = answered_turn(ask)
    response = ask.events_raw(turn["turn_id"])
    assert response.text.startswith("retry: 2000\n\nid: 1\nevent: status\ndata: {")
    assert response.headers["content-type"] == "text/event-stream; charset=utf-8"
    assert response.headers["cache-control"] == "no-store"


def test_case16_after_the_buffer_time_one_done_event_built_from_the_row(ask, monkeypatch):
    from app import events as events_module

    turn, events = answered_turn(ask)
    later = events_module._monotonic() + 601
    monkeypatch.setattr(events_module, "_monotonic", lambda: later)
    again = ask.events(turn["turn_id"], last_event_id=4)
    assert len(again) == 1
    seq, kind, data = again[0]
    assert (seq, kind, data["status"], data["receipt_ref"], data["evidence_state"]) == \
        (5, "done", "answered", events[-1][2]["receipt_ref"], "verified")


@pytest.mark.parametrize("value", ["-1", "x", "1e3"])
def test_a_wrong_resume_number_is_refused(ask, value):
    turn, _ = answered_turn(ask)
    path = f"/v1/turns/{turn['turn_id']}/events"
    response = ask.client.get(path, params={"after": value}, headers=ask.headers("GET", path))
    assert response.status_code == 422


# ------------------------------------------------------------------ ASK-22, case 17: restart


def test_ask22_a_restart_during_a_turn_marks_it_interrupted_and_finished_turns_stay_readable(make_ask, stopped):
    first = make_ask()
    done_turn, _ = answered_turn(first)
    first.platform.agent_mode = "endless"
    running = first.turn().json()
    stopped(first)
    assert first.rt.store.turns[running["turn_id"]]["status"] == "running"
    second = make_ask()
    row = second.row(running["turn_id"])
    assert (row["status"], row["refusal_code"]) == ("interrupted", "run_interrupted")
    assert row["finished_at"] is not None
    events = second.events(running["turn_id"])
    assert [(kind, data["status"]) for _, kind, data in events] == [("done", "interrupted")]
    read = second.call("GET", f"/v1/turns/{running['turn_id']}").json()
    assert read["refusal"]["code"] == "run_interrupted" and read["content_state"] == "none"
    second.platform.agent_mode = "normal"
    reread = second.call("GET", f"/v1/turns/{done_turn['turn_id']}").json()
    assert reread["content_state"] == "shown" and reread["status"] == "answered"


# ------------------------------------------------------------------ branch 56b: candidates for the fallback (ASK-26)


def test_ask_26_the_run_is_opened_with_the_closest_operations(ask):
    """api/ask-service.md 6.1: the three closest routing questions of the chosen agent give their
    operations, distinct, never semantic_search or query_plan; names only."""
    turn = ask.turn(SLICE_QUESTION).json()
    ask.events(turn["turn_id"])
    sent = ask.platform.candidates_seen[-1]
    assert isinstance(sent, list) and 1 <= len(sent) <= 3 and len(set(sent)) == len(sent)
    assert not {"semantic_search", "query_plan"} & set(sent)
    tools = {t.get("name") for t in ask.release.agent("risk").tools} if hasattr(ask, "release") else None
    if tools:
        assert set(sent) <= tools


def test_ask_26_without_the_embedding_server_no_candidate_is_sent(ask):
    ask.platform.embedding_down = True
    turn = ask.turn(SLICE_QUESTION).json()
    ask.events(turn["turn_id"])
    assert ask.platform.candidates_seen[-1] is None
