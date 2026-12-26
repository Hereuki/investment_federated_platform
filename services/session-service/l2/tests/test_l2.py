"""The database tests of session-service (level L2): the real image, a real PostgreSQL, the real
policy engine, stand-ins for audit-service and Keycloak.

    SES-01, SES-02, SES-16, SES-20   the L2 half (the L1 half: tests/test_sessions.py)
    SES-08, SES-09                   state, close and expiry on the database
    SES-21                           two instances on one database; a restart (checks/l2.sh)
    section 10                       opa, the audit service, the database, Keycloak away
"""

from __future__ import annotations

import base64
import concurrent.futures
import json
import time

import psycopg
import pytest

import ses
from conftest import get


def claims_of(token: str) -> dict:
    part = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


def code(response) -> str | None:
    return response.json()["error"]["code"] if response.status_code >= 400 else None


# ------------------------------------------------------------------ SES-21 two starts, one database


def test_ses21_two_instances_on_one_database_applied_the_migrations_once(first_start):
    assert first_start["migrations"] == [{"version": "0001", "name": "0001_session.sql"}]
    assert len(first_start["release_events"]) >= 2
    event = first_start["release_events"][0]
    assert set(event["fields"]) == {"release", "ontology_version", "compiler_version", "parts", "contract_versions"}
    for base in (ses.SESSION, ses.TWIN):
        ready = get(base, "/readyz").json()
        assert ready == {"status": "ready", "checks": {"db": True, "keys": True, "identity": True, "policy": True,
                                                       "audit": True}}


# ------------------------------------------------------------------ SES-01, SES-02 on the database


def test_ses01_a_session_is_a_row_and_an_event(serving):
    response = ses.open_session("ria.one")
    assert response.status_code == 201, response.text
    answer = response.json()
    sid = answer["session"]["sid"]
    raw = claims_of(answer["session_token"])
    assert raw["wall_scope"] == "eu-m001" and raw["walls"] == ["M-EU-001"] and raw["exp"] - raw["iat"] == 600
    row = ses.row(sid)
    assert row["kind"] == "agent" and row["wall_scope"] == "eu-m001" and row["all_walls"] is False
    assert row["holder"] == "agent-risk-m001" and row["purpose"] == "risk_oversight"
    assert row["run_id"] == raw["run"] and row["policy_decision_id"] == raw["pdi"]
    assert row["closed_at"] is None and row["close_reason"] is None
    assert int(row["expires_at"].timestamp()) == raw["exp"] and int(row["issued_at"].timestamp()) == raw["iat"]
    [event] = ses.audit_events("session.opened")
    assert event["event_id"] == answer["audit_ref"] and event["caller"] == "session-service"
    assert event["ids"]["session_id"] == sid and event["ids"]["decision_id"] == raw["pdi"]


def test_ses02_a_scope_outside_the_claims_leaves_no_row(serving):
    before = ses.sql("SELECT count(*) AS n FROM ses.session")[0]["n"]
    response = ses.open_session("ria.one", "eu-m002")
    assert (response.status_code, code(response)) == (403, "not_entitled")
    assert ses.sql("SELECT count(*) AS n FROM ses.session")[0]["n"] == before
    [event] = ses.audit_events("session.refused")
    assert event["reason_code"] == "not_entitled" and response.json()["error"]["audit_ref"] == event["event_id"]


# ------------------------------------------------------------------ SES-08, SES-09


def state(sid: str, base: str = ses.SESSION):
    return ses.call("query-api", "GET", f"/v1/sessions/{sid}/state", base=base)


def test_ses08_closed_open_and_unknown(serving):
    open_sid = ses.open_session().json()["session"]["sid"]
    closed_sid = ses.open_session().json()["session"]["sid"]
    closed = ses.call("ask-service", "POST", f"/v1/sessions/{closed_sid}/close", json={"reason": "answer_filed"})
    assert closed.status_code == 200 and closed.json()["open"] is False and closed.json()["audit_ref"]
    # Asked at either instance: the state is in the database.
    for base in (ses.SESSION, ses.TWIN):
        assert state(open_sid, base).json()["open"] is True
        answer = state(closed_sid, base).json()
        assert answer["open"] is False and answer["close_reason"] == "answer_filed"
        unknown = state("ses_" + "a" * 32, base)
        assert (unknown.status_code, code(unknown)) == (404, "not_found")
    assert ses.row(closed_sid)["close_reason"] == "answer_filed"
    [event] = ses.audit_events("session.closed")
    assert event["ids"] == {"session_id": closed_sid} and event["fields"] == {"closed_by": "ask-service"}
    again = ses.call("ask-service", "POST", f"/v1/sessions/{closed_sid}/close", json={"reason": "cancelled"},
                     base=ses.TWIN)
    assert again.status_code == 200 and again.json()["close_reason"] == "answer_filed"
    assert len(ses.audit_events("session.closed")) == 1


def test_ses09_expired_but_never_closed_is_closed(serving):
    """The twin issues 3-second sessions. Once past expires_at the state is "not open" at
    once; within a minute one of the two instances records the close (expired) and writes
    session.closed, exactly once."""
    response = ses.open_session(base=ses.TWIN)
    assert response.status_code == 201, response.text
    sid = response.json()["session"]["sid"]
    raw = claims_of(response.json()["session_token"])
    assert raw["exp"] - raw["iat"] == 3
    time.sleep(4)
    answer = state(sid).json()
    assert answer["open"] is False
    deadline = time.monotonic() + 75
    while ses.row(sid)["closed_at"] is None:
        assert time.monotonic() < deadline, "no instance closed the expired session"
        time.sleep(1)
    assert ses.row(sid)["close_reason"] == "expired"
    time.sleep(2)
    closed = [e for e in ses.audit_events("session.closed") if e["ids"].get("session_id") == sid]
    assert len(closed) == 1
    assert closed[0]["reason_code"] == "expired" and closed[0]["fields"] == {"closed_by": "session-service"}
    assert state(sid).json()["close_reason"] == "expired"


# ------------------------------------------------------------------ SES-16 on the database


def test_ses16_no_token_and_no_row_when_session_opened_cannot_be_written(serving):
    before = ses.sql("SELECT count(*) AS n FROM ses.session")[0]["n"]
    ses.audit_mode("unavailable", ["session.opened"])
    response = ses.open_session()
    assert (response.status_code, code(response)) == (503, "audit_unavailable")
    assert "session_token" not in response.text
    assert ses.sql("SELECT count(*) AS n FROM ses.session")[0]["n"] == before
    # Closing still works, and is not held back (5.9).
    ses.audit_mode("ok")
    sid = ses.open_session().json()["session"]["sid"]
    ses.audit_mode("unavailable")
    closed = ses.call("ask-service", "POST", f"/v1/sessions/{sid}/close", json={"reason": "turn_failed"})
    assert closed.status_code == 200 and closed.json()["audit_ref"] is None
    assert ses.row(sid)["close_reason"] == "turn_failed"
    # Contexts and state do not need the audit service (section 10).
    assert ses.call("ask-service", "GET", "/v1/contexts", bearer=ses.token("rob.risk")).status_code == 200
    assert state(sid).status_code == 200


# ------------------------------------------------------------------ SES-20 over a real HTTP server


@pytest.mark.parametrize("count", [200, 300])
def test_ses20_a_token_with_many_groups_through_the_server(serving, count):
    groups = ["/roles/risk-analyst", "/regions/EU", "/mandates/M-EU-001"] + \
        [f"/mandates/KCK10-{n:03d}" for n in range(1, count + 1)]
    token = ses.token("ria.one", groups=groups)
    assert len("Authorization: Bearer " + token) > (6000 if count == 200 else 8192)  # 300: over 8 KB
    response = ses.open_session(bearer=token)
    assert response.status_code == 201, response.text
    assert len(response.json()["session_token"]) < 2000


# ------------------------------------------------------------------ other kinds on the database


def test_build_test_session_and_its_close(serving):
    body = {"projection": "risk", "wall_scope": "eu-m001", "time_pair": {"mode": "latest"}}
    response = ses.call("projection-builder", "POST", "/v1/build-test-sessions", json=body)
    assert response.status_code == 201, response.text
    raw = claims_of(response.json()["session_token"])
    assert raw["exp"] - raw["iat"] == 900 and raw["aud"] == ["graph-slot"] and raw["kind"] == "build_test"
    closed = ses.call("projection-builder", "POST", f"/v1/sessions/{raw['sid']}/close", json={"reason": "work_done"})
    assert closed.status_code == 200
    assert ses.row(raw["sid"])["close_reason"] == "work_done"


def test_the_xregion_budget_holds_under_concurrent_requests(serving):
    token = ses.token("gina.global", azp="ifp-portal-us")

    def ask(_):
        return ses.call("xregion-broker", "POST", "/v1/xregion-sessions", json={"context_id": "eu-m001",
                                                                                 "agent": "risk"},
                        bearer=token, base=ses.SESSION if _ % 2 else ses.TWIN).status_code

    already = ses.sql("SELECT count(*) AS n FROM ses.session WHERE sub = %s AND kind = 'xregion' "
                      "AND issued_at >= date_trunc('day', now())", ("person:" + ses.sub_of("gina.global"),))[0]["n"]
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        statuses = list(pool.map(ask, range(25)))
    assert statuses.count(201) == 20 - already and statuses.count(429) == 25 - (20 - already)


# ------------------------------------------------------------------ the database's own rules


def test_the_app_role_cannot_delete_or_rewrite_a_session(serving):
    sid = ses.open_session().json()["session"]["sid"]
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        ses.sql("DELETE FROM ses.session WHERE sid = %s", (sid,), user="session_app")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        ses.sql("UPDATE ses.session SET wall_scope = 'eu-m002' WHERE sid = %s", (sid,), user="session_app")
    ses.call("ask-service", "POST", f"/v1/sessions/{sid}/close", json={"reason": "answer_filed"})
    with pytest.raises(psycopg.errors.CheckViolation):
        ses.sql("UPDATE ses.session SET close_reason = 'cancelled' WHERE sid = %s", (sid,), user="session_app")
    with pytest.raises(psycopg.errors.CheckViolation):
        ses.sql("INSERT INTO ses.approval (approval_id, kind, cell, status, requested_by, requested_at, "
                "request_auth_time, target, reason_code, decided_by) VALUES (%s, 'erasure', 'eu', 'pending', 'a', "
                "now(), now(), '{}', 'correction', 'a')", ("apr_" + "b" * 32,), user="session_app")


# ------------------------------------------------------------------ Keycloak away (section 10)


def test_keycloak_away_with_keys_kept(serving):
    assert ses.call("ask-service", "GET", "/v1/keycloak/jwks").status_code == 200
    ses.keycloak_up(False)
    assert ses.call("ask-service", "GET", "/v1/keycloak/jwks").status_code == 200
    assert ses.open_session().status_code == 201
    # State, close and build-test sessions never need Keycloak.
    body = {"projection": "ops", "wall_scope": "eu-public", "time_pair": {"mode": "latest"}}
    assert ses.call("projection-builder", "POST", "/v1/build-test-sessions", json=body).status_code == 201


# ------------------------------------------------------------------ phases (checks/l2.sh)


@pytest.mark.phase
@pytest.mark.restarted
def test_ses21_after_a_restart():
    ses.wait_ready(ses.SESSION)
    assert ses.sql("SELECT version FROM ses.schema_migration") == [{"version": "0001"}]
    deadline = time.monotonic() + 30
    while not ses.audit_events("release.loaded"):
        assert time.monotonic() < deadline, "no release.loaded after the restart"
        time.sleep(0.5)
    sid = ses.sql("SELECT sid FROM ses.session ORDER BY issued_at LIMIT 1")[0]["sid"]
    assert state(sid).status_code == 200  # sessions are in the database, not in the process
    assert ses.open_session().status_code == 201


@pytest.mark.phase
@pytest.mark.opa_down
def test_opa_stopped():
    before = ses.sql("SELECT count(*) AS n FROM ses.session")[0]["n"]
    response = ses.open_session()
    assert (response.status_code, code(response)) == (503, "policy_unavailable")
    assert ses.sql("SELECT count(*) AS n FROM ses.session")[0]["n"] == before
    assert ses.audit_events("session.refused")[-1]["reason_code"] == "policy_unavailable"
    assert ses.call("ask-service", "GET", "/v1/contexts", bearer=ses.token("rob.risk")).status_code == 200
    assert get(ses.SESSION, "/readyz").json()["checks"]["policy"] is False


@pytest.mark.phase
@pytest.mark.db_down
def test_database_stopped():
    response = ses.open_session()
    assert (response.status_code, code(response)) == (503, "platform_db_unavailable")
    unknown = state("ses_" + "c" * 32)
    assert (unknown.status_code, code(unknown)) == (503, "platform_db_unavailable")
    assert ses.call("ask-service", "GET", "/v1/keycloak/jwks").status_code == 200
    assert get(ses.SESSION, "/readyz").json()["checks"]["db"] is False


@pytest.mark.phase
@pytest.mark.db_back
def test_database_back():
    ses.wait_ready(ses.SESSION)
    response = ses.open_session()
    assert response.status_code == 201, response.text
