"""State, close and the expiry sweep (api/session-service.md, 5.8 and 5.9): the L1 half of test
plan cases SES-08 and SES-09, and contract cases 12 and 13. The L2 half runs against a real
PostgreSQL (l2/tests/test_l2.py)."""

from __future__ import annotations

import datetime

from conftest import arun, decode, error_code, session_body
from ifp_common import clock


def open_one(call, person="ria.one", context="eu-m001", agent="risk") -> str:
    response = call("ask-service", "POST", "/v1/sessions", json=session_body(context, agent),
                    bearer=call.parts.realm.token(person))
    assert response.status_code == 201, response.text
    return response.json()["session"]["sid"]


def state(call, sid, caller="query-api"):
    return call(caller, "GET", f"/v1/sessions/{sid}/state")


def close(call, sid, reason="answer_filed", caller="ask-service"):
    return call(caller, "POST", f"/v1/sessions/{sid}/close", json={"reason": reason})


def test_ses08_closed_open_and_unknown(call, parts):
    open_sid, closed_sid = open_one(call), open_one(call)
    assert close(call, closed_sid).status_code == 200
    answer = state(call, open_sid).json()
    assert answer["open"] is True and answer["closed_at"] is None and answer["close_reason"] is None
    answer = state(call, closed_sid).json()
    assert answer["open"] is False and answer["close_reason"] == "answer_filed" and answer["closed_at"]
    unknown = "ses_" + "0" * 32
    assert (state(call, unknown).status_code, error_code(state(call, unknown))) == (404, "not_found")
    assert error_code(state(call, "not-an-id")) == "not_found"


def test_ses09_expired_but_never_closed_counts_as_closed(call, parts):
    sid = open_one(call)
    expires = parts.store.rows[sid]["expires_at"]
    clock.freeze(expires + datetime.timedelta(seconds=1))
    answer = state(call, sid).json()
    assert answer == {"sid": sid, "open": False, "expires_at": clock.ts(expires), "closed_at": None,
                      "close_reason": None}


def test_the_sweep_closes_expired_sessions_once(call, parts):
    from app.api import sweep_expired

    first, second = open_one(call), open_one(call)
    close(call, second, "turn_failed")
    later = parts.store.rows[first]["expires_at"] + datetime.timedelta(seconds=1)
    clock.freeze(later)
    assert arun(sweep_expired(parts.runtime)) == 1
    assert arun(sweep_expired(parts.runtime)) == 0
    assert state(call, first).json()["close_reason"] == "expired"
    expired = [e for e in parts.audit.of_type("session.closed") if e["reason_code"] == "expired"]
    assert len(expired) == 1
    assert expired[0]["ids"] == {"session_id": first} and expired[0]["fields"] == {"closed_by": "session-service"}


def test_the_sweep_waits_for_the_audit_service_and_loses_no_close(call, parts):
    """Branch 37, found on the second start of the clean run: session-service is up before
    audit-service and sweeps the sessions that expired while the platform was down. A session is
    closed only once its session.closed is stored; while the event fails it stays open (it gives
    no access: SES-09) and the next sweep closes it with its event."""
    from app.api import sweep_expired

    first, second = open_one(call), open_one(call)
    clock.freeze(parts.store.rows[second]["expires_at"] + datetime.timedelta(seconds=1))
    parts.audit.fail_types = {"session.closed"}
    assert arun(sweep_expired(parts.runtime)) == 0
    assert parts.store.rows[first]["closed_at"] is None and parts.store.rows[second]["closed_at"] is None
    assert state(call, first).json()["open"] is False  # expired: no access, closed or not
    parts.audit.fail_types = set()
    assert arun(sweep_expired(parts.runtime)) == 2
    closes = [e for e in parts.audit.of_type("session.closed") if e["reason_code"] == "expired"]
    assert sorted(e["ids"]["session_id"] for e in closes) == sorted([first, second])


def test_one_close_that_keeps_failing_holds_back_no_other_and_ends(call, parts, monkeypatch):
    """Branch 37, found on the second start: a sweep stopped between its event and its commit
    leaves a session whose close audit-service refuses ever after (409 pair_already_closed, which
    the client reports as unavailable). The other sessions are closed with their events; that one
    is closed without a new event once it has been expired for SWEEP_GIVE_UP."""
    from app.api import SWEEP_GIVE_UP, sweep_expired
    from ifp_common.errors import IfpError

    stuck, other = open_one(call), open_one(call)
    real = parts.audit.event

    async def refusing(event_type, **kw):
        if event_type == "session.closed" and (kw.get("ids") or {}).get("session_id") == stuck:
            raise IfpError(503, "audit_unavailable", "The audit trail cannot be written.")
        return await real(event_type, **kw)

    monkeypatch.setattr(parts.audit, "event", refusing)
    expires = max(parts.store.rows[stuck]["expires_at"], parts.store.rows[other]["expires_at"])
    clock.freeze(expires + datetime.timedelta(seconds=1))
    assert arun(sweep_expired(parts.runtime)) == 1
    assert parts.store.rows[other]["closed_at"] and parts.store.rows[stuck]["closed_at"] is None
    clock.freeze(expires + SWEEP_GIVE_UP + datetime.timedelta(seconds=61))
    assert arun(sweep_expired(parts.runtime)) == 1
    assert parts.store.rows[stuck]["close_reason"] == "expired"
    closes = [e["ids"]["session_id"] for e in parts.audit.of_type("session.closed")]
    assert closes == [other]  # no second event for the stuck one


def test_case12_state_is_for_the_query_instances_and_the_gateway(call, parts):
    sid = open_one(call)
    for caller in ("query-api", "steward-query", "systems-query", "xregion-query", "llm-gateway"):
        assert state(call, sid, caller).status_code == 200
    for caller in ("ask-service", "agent-risk-m001", "wall-tests"):
        assert error_code(state(call, sid, caller)) == "caller_not_allowed"
    assert parts.audit.of_type("call.refused")  # refused credentials are audited
    assert [e for e in parts.audit.events if e["event_type"] not in ("session.opened", "call.refused")] == []


def test_case13_close_twice_by_the_wrong_service_and_without_audit(call, parts):
    sid = open_one(call)
    first = close(call, sid)
    assert first.status_code == 200
    body = first.json()
    assert body["open"] is False and body["close_reason"] == "answer_filed" and body["audit_ref"]
    [event] = parts.audit.of_type("session.closed")
    assert event["event_id"] == body["audit_ref"] and event["reason_code"] == "answer_filed"
    assert event["ids"] == {"session_id": sid} and event["fields"] == {"closed_by": "ask-service"}

    again = close(call, sid, "cancelled")
    assert again.status_code == 200
    assert again.json()["close_reason"] == "answer_filed" and again.json()["closed_at"] == body["closed_at"]
    assert len(parts.audit.of_type("session.closed")) == 1

    other = open_one(call)
    for caller in ("oversight-service", "projection-builder", "xregion-broker"):
        assert (close(call, other, caller=caller).status_code, error_code(close(call, other, caller=caller))) \
            == (404, "not_found")
    assert error_code(close(call, other, caller="query-api")) == "caller_not_allowed"
    assert parts.store.rows[other]["closed_at"] is None

    parts.audit.fail = True
    response = close(call, other, "turn_failed")
    assert response.status_code == 200 and response.json()["audit_ref"] is None
    assert parts.store.rows[other]["close_reason"] == "turn_failed"


def test_close_an_expired_session_records_the_close(call, parts):
    sid = open_one(call)
    clock.freeze(parts.store.rows[sid]["expires_at"] + datetime.timedelta(seconds=30))
    response = close(call, sid, "cancelled")
    assert response.status_code == 200 and response.json()["close_reason"] == "cancelled"


def test_close_reasons(call, parts):
    sid = open_one(call)
    for reason in ("expired", "revoked", "done", ""):
        assert error_code(close(call, sid, reason)) == "validation_failed"
    assert error_code(call("ask-service", "POST", f"/v1/sessions/{sid}/close", json={"reason": "work_done",
                                                                                     "extra": 1})) \
        == "validation_failed"
    assert close(call, sid, "work_done").status_code == 200


def test_a_closed_session_token_still_verifies_but_is_closed(call, parts):
    """Check 7 of tokens.md, 3.3 is the state, not the signature: what require_open sees."""
    from ifp_common.session import verify_session_token

    response = call("ask-service", "POST", "/v1/sessions", json=session_body(), bearer=parts.realm.token())
    token = response.json()["session_token"]
    sid = decode(token)[1]["sid"]
    close(call, sid)
    assert verify_session_token(token, "query-api", parts.keys.keyset()).sid == sid
    assert state(call, sid).json()["open"] is False
