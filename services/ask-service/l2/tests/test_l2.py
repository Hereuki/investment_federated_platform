"""The database tests of ask-service (level L2): the real image against the real platform database
(database ask, roles ask_owner and ask_app), with the neighbours as stand-ins.

Test plan cases ASK-03, ASK-04, ASK-25; the restart of ASK-22 for real; the failure behaviour of
the database (api/ask-service.md, section 10).
"""

from __future__ import annotations

import time

import httpx
import pytest

import ask
from ask import SLICE_QUESTION, call, events, sql, turn_body


def code(response) -> str:
    return response.json()["error"]["code"]


def answered(who="rob", base=ask.ASK, **kw) -> dict:
    response = call("POST", "/v1/turns", who, body=turn_body(**kw), base=base)
    assert response.status_code == 201, response.text
    turn = response.json()
    found = events(turn["turn_id"], who, base=base)
    assert found[-1][2]["status"] == "answered", found[-1]
    return turn


# ------------------------------------------------------------------ ASK-25: two starts on one database


@pytest.mark.phase
@pytest.mark.after_start
def test_ask25_the_migrations_were_applied_once_by_two_instances_starting_together():
    for base in (ask.ASK, ask.TWIN):
        ask.wait_ready(base)
    rows = sql("SELECT version, name FROM ask.schema_migration ORDER BY version")
    assert [(row["version"], row["name"]) for row in rows] == [("0001", "0001_ask.sql")]
    tables = sql("SELECT table_name FROM information_schema.tables WHERE table_schema = 'ask' ORDER BY 1")
    assert [row["table_name"] for row in tables] == ["conversation", "schema_migration", "turn"]


@pytest.mark.phase
@pytest.mark.after_start
def test_ask25_each_start_wrote_release_loaded():
    deadline = time.monotonic() + 60
    while len(ask.audit_events("release.loaded")) < 2 and time.monotonic() < deadline:
        time.sleep(0.5)
    loaded = ask.audit_events("release.loaded")
    assert len(loaded) == 2
    assert all(event["ids"]["actor"] == "service:ask-service" for event in loaded)
    assert all(set(event["fields"]) == {"release", "ontology_version", "compiler_version", "parts",
                                        "contract_versions"} for event in loaded)


def test_the_app_role_can_change_only_the_columns_of_a_turns_progress():
    grants = sql("SELECT table_name, privilege_type FROM information_schema.role_table_grants "
                 "WHERE grantee = 'ask_app' AND table_schema = 'ask' ORDER BY 1, 2")
    assert {(g["table_name"], g["privilege_type"]) for g in grants} == {
        ("conversation", "INSERT"), ("conversation", "SELECT"), ("turn", "INSERT"), ("turn", "SELECT")}
    columns = sql("SELECT table_name, column_name FROM information_schema.column_privileges "
                  "WHERE grantee = 'ask_app' AND table_schema = 'ask' AND privilege_type = 'UPDATE' ORDER BY 1, 2")
    assert {(c["table_name"], c["column_name"]) for c in columns} == {
        ("conversation", "last_turn_at"), ("turn", "agent"), ("turn", "answer_ref"), ("turn", "evidence_state"),
        ("turn", "finished_at"), ("turn", "model_route"), ("turn", "refusal_code"), ("turn", "run_id"),
        ("turn", "session_id"), ("turn", "status")}


# ------------------------------------------------------------------ a whole turn on the real database


def test_a_turn_is_indexed_with_owner_and_context_and_no_text():
    turn = answered()
    (row,) = sql("SELECT * FROM ask.turn WHERE turn_id = %s", (turn["turn_id"],))
    (conversation,) = sql("SELECT * FROM ask.conversation WHERE conversation_id = %s", (turn["conversation_id"],))
    assert row["status"] == "answered" and row["evidence_state"] == "verified" and row["seq"] == 1
    assert row["answer_ref"].startswith("evt_") and row["question_ref"].startswith("evt_")
    assert row["owner_sub"] == conversation["owner_sub"] and conversation["wall_scope"] == "eu-m001"
    assert (row["routed"], row["route_reason_code"], row["model_route"]) == ("automatic", "rule", "stub")
    everything = str(sql("SELECT * FROM ask.turn")) + str(sql("SELECT * FROM ask.conversation"))
    assert SLICE_QUESTION not in everything and "changed by" not in everything
    sessions = ask.control("sessions")
    assert sessions[row["session_id"]] == "answer_filed"


def test_a_follow_up_is_turn_2_of_the_conversation():
    first = answered()
    second = answered(conversation=first["conversation_id"], question="And which moved least?")
    rows = sql("SELECT seq FROM ask.turn WHERE conversation_id = %s ORDER BY seq", (first["conversation_id"],))
    assert [r["seq"] for r in rows] == [1, 2] and second["seq"] == 2
    runs = ask.control("runs")
    assert sorted(run["history"] for run in runs.values()) == [0, 1]


def test_the_twin_instance_reads_the_same_index():
    turn = answered()
    response = call("GET", f"/v1/turns/{turn['turn_id']}", base=ask.TWIN)
    assert response.status_code == 200 and response.json()["status"] == "answered"
    again = events(turn["turn_id"], base=ask.TWIN)  # its events are not in the twin's memory
    assert [(kind, data["status"]) for _, kind, data in again] == [("done", "answered")]


# ------------------------------------------------------------------ ASK-03: not the owner


def test_ask03_another_person_is_refused_on_stream_cancel_follow_up_and_reopen_and_each_is_audited():
    turn = answered("rob")
    before = sql("SELECT count(*) AS n FROM ask.turn")[0]["n"]
    path = f"/v1/turns/{turn['turn_id']}"
    refused = [call("GET", path + "/events", "clara"), call("POST", path + "/cancel", "clara"),
               call("POST", "/v1/turns", "clara", body=turn_body(conversation=turn["conversation_id"])),
               call("GET", path, "clara")]
    for response in refused:
        assert response.status_code == 404 and code(response) == "not_found", response.text
        assert set(response.json()) == {"error"} and response.json()["error"]["audit_ref"].startswith("evt_")
    assert sql("SELECT count(*) AS n FROM ask.turn")[0]["n"] == before
    audited = ask.audit_events("call.refused")
    assert len(audited) == 4
    assert {e["ids"]["actor"] for e in audited} == {"person:2b1e7f00-1a2b-4c3d-8e9f-0a1b2c3d4e5f"}
    assert {e["fields"]["path"] for e in audited} == {path + "/events", path + "/cancel", "/v1/turns", path}
    assert [r.json()["error"]["audit_ref"] for r in refused] == [e["event_id"] for e in audited]


# ------------------------------------------------------------------ ASK-04: no person token, an expired one


def test_ask04_no_person_token_and_an_expired_one_are_refused_and_no_turn_is_created():
    before = sql("SELECT count(*) AS n FROM ask.turn")[0]["n"]
    missing = call("POST", "/v1/turns", None, body=turn_body())
    assert missing.status_code == 401 and code(missing) == "unauthenticated"
    expired = call("POST", "/v1/turns", person=ask.token("rob", exp_in=-120), body=turn_body())
    assert expired.status_code == 401 and code(expired) == "keycloak_token_invalid"
    assert sql("SELECT count(*) AS n FROM ask.turn")[0]["n"] == before
    assert ask.control("sessions") == {}
    assert len(ask.audit_events("call.refused")) == 2


# ------------------------------------------------------------------ ASK-22 for real: a restart during a turn


@pytest.mark.phase
@pytest.mark.before_restart
def test_ask22_a_turn_is_running_when_the_service_is_restarted():
    ask.control("reset")
    finished = answered()
    ask.control("set", {"agent_mode": "endless"})
    response = call("POST", "/v1/turns", body=turn_body())
    assert response.status_code == 201
    deadline = time.monotonic() + 10
    while not ask.control("agent")["runs"][1:] and time.monotonic() < deadline:
        time.sleep(0.2)
    rows = sql("SELECT status FROM ask.turn WHERE turn_id = %s", (response.json()["turn_id"],))
    assert rows[0]["status"] == "running"
    assert sql("SELECT status FROM ask.turn WHERE turn_id = %s", (finished["turn_id"],))[0]["status"] == "answered"


@pytest.mark.phase
@pytest.mark.after_restart
def test_ask25_the_restart_wrote_release_loaded_again_and_applied_nothing():
    deadline = time.monotonic() + 60
    while not ask.audit_events("release.loaded") and time.monotonic() < deadline:
        time.sleep(0.5)
    assert len(ask.audit_events("release.loaded")) == 1  # the stand-ins were reset before the restart
    assert len(sql("SELECT version FROM ask.schema_migration")) == 1


@pytest.mark.phase
@pytest.mark.after_restart
def test_ask22_after_the_restart_the_turn_is_interrupted_and_finished_turns_are_readable():
    ask.control("set", {"agent_mode": "normal"})
    rows = sql("SELECT turn_id, status, refusal_code, finished_at FROM ask.turn WHERE refusal_code = 'run_interrupted'")
    assert rows and all(r["status"] == "interrupted" and r["finished_at"] is not None for r in rows)
    assert sql("SELECT count(*) AS n FROM ask.turn WHERE status IN ('received', 'running', 'filing')")[0]["n"] == 0
    found = events(rows[0]["turn_id"])
    assert [(kind, data["status"]) for _, kind, data in found] == [("done", "interrupted")]
    read = call("GET", f"/v1/turns/{rows[0]['turn_id']}").json()
    assert read["refusal"]["code"] == "run_interrupted" and read["content_state"] == "none"
    (finished,) = sql("SELECT turn_id FROM ask.turn WHERE status = 'answered' ORDER BY created_at DESC LIMIT 1")
    reopened = call("GET", f"/v1/turns/{finished['turn_id']}")
    assert reopened.status_code == 200 and reopened.json()["content_state"] == "shown"


# ------------------------------------------------------------------ the database stopped


@pytest.mark.phase
@pytest.mark.db_down
def test_with_the_database_stopped_every_call_is_503_platform_db_unavailable():
    before = ask.control("sessions")
    response = call("POST", "/v1/turns", body=turn_body())
    assert response.status_code == 503 and code(response) == "platform_db_unavailable"
    assert ask.control("sessions") == before  # refused before any session was asked for
    ready = httpx.get(ask.ASK + "/readyz", timeout=10)
    assert ready.status_code == 503 and ready.json()["checks"]["db"] is False


@pytest.mark.phase
@pytest.mark.after_restarts
def test_with_the_database_back_the_service_goes_on_without_a_restart():
    ask.control("reset")
    answered()
