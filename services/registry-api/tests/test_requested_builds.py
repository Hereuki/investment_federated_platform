"""Builds for an earlier date asked for by a person (branch 27), the routes without a database
(level L1): REG-07 (the caps named in the refusal) and REG-08 (a temporary build past its
lifetime), as far as a route decides them. The SQL that counts a person's requests and the idle
slots, and the expiry in the tables, are covered with a real PostgreSQL in
l2/tests/test_lifecycle.py (REG-07, REG-08, contract cases 7a, 7d, 20).
"""

from __future__ import annotations

import datetime

import pytest

from ifp_common.errors import IfpError

from app import repo

from conftest import error_code

UTC = datetime.timezone.utc
T0 = datetime.datetime(2026, 12, 21, 8, 40, 11, tzinfo=UTC)
BUILD = "b_7e6d5c4b3a2f4e1d0c9b8a7f6e5d4c3b"
REQUEST = "req_8f7e6d5c4b3a29180f7e6d5c4b3a2918"
PERSON = "person:0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
REQUESTED = {"projection": "risk", "wall_scope": "eu-m001", "kind": "requested", "time_mode": "fixed",
             "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z", "requested_by": PERSON}


def returns(value):
    async def stand_in(*args, **kw):
        stand_in.calls.append((args, kw))
        if isinstance(value, Exception):
            raise value
        return value
    stand_in.calls = []
    return stand_in


@pytest.fixture
def rows(monkeypatch):
    def put(**functions):
        made = {}
        for name, value in functions.items():
            made[name] = returns(value)
            monkeypatch.setattr(repo, name, made[name])
        return made
    return put


def requested_build(**changes) -> dict:
    row = {
        "build_id": BUILD, "projection": "risk", "wall_scope": "eu-m001", "walls": ["M-EU-001"], "region": "EU",
        "kind": "requested", "time_mode": "fixed", "as_of": datetime.date(2026, 6, 30),
        "known_at": datetime.datetime(2026, 7, 15, 23, 59, 59, tzinfo=UTC), "cutoff": T0, "status": "live",
        "slot_no": 9, "manifest_sha256": "a" * 64, "synthetic": True, "resident": True, "items_outside_view": 4,
        "sources_left_out": ["internal.engagements"], "request_id": REQUEST, "created_at": T0, "published_at": T0,
        "live_at": T0, "retired_at": None, "expires_at": T0 + datetime.timedelta(hours=24), "failure_code": None,
        "manifest": {"build_id": BUILD},
    }
    row.update(changes)
    return row


# ------------------------------------------------------------------ REG-07: the caps, named


def test_reg_07_the_daily_cap_of_one_person_is_429_queue_cap_reached_and_nothing_is_audited(call, parts, rows):
    made = rows(queue_request=IfpError(429, "queue_cap_reached", "You have asked for as many views as allowed."))
    response = call.request("query-api", "POST", "/v1/build-requests", json=REQUESTED)
    assert (response.status_code, error_code(response)) == (429, "queue_cap_reached")
    kw = made["queue_request"].calls[0][1]
    assert kw["cap_per_day"] == 3 and kw["requested_by"] == PERSON         # caps.requested_builds_per_person_per_day
    assert parts[1].events == []                                           # no build.requested for a refusal
    assert parts[2].transactions[-1]["outcome"] == "rolled_back"           # no row is made


def test_reg_07_fewer_than_two_idle_slots_is_503_no_free_slot(call, parts, rows):
    rows(queue_request=IfpError(503, "no_free_slot", "No slot is free for a view for an earlier date."))
    response = call.request("query-api", "POST", "/v1/build-requests", json=REQUESTED)
    assert (response.status_code, error_code(response)) == (503, "no_free_slot")
    assert parts[1].events == [] and parts[2].transactions[-1]["outcome"] == "rolled_back"


def test_reg_07_a_request_the_builder_refused_for_a_cap_carries_the_code(call, rows):
    row = {"request_id": REQUEST, **REQUESTED, "as_of": datetime.date(2026, 6, 30),
           "known_at": datetime.datetime(2026, 7, 15, 23, 59, 59, tzinfo=UTC), "reason": "question",
           "requested_at": T0, "status": "refused", "claimed_at": T0, "finished_at": T0, "build_id": BUILD,
           "refusal_code": "row_cap_exceeded", "build_status": "failed", "failure_code": "row_cap_exceeded"}
    rows(get_request=row)
    response = call.request("query-api", "GET", f"/v1/build-requests/{REQUEST}", params={"wall_scope": "eu-m001"})
    assert response.status_code == 200, response.text
    assert (response.json()["status"], response.json()["refusal_code"]) == ("refused", "row_cap_exceeded")


def test_a_session_caller_reads_a_request_only_with_its_wall_scope(call, rows):
    """ask-service follows a build-one request with the turn's scope (branch 27 found the poll
    without it)."""
    rows(get_request=None)
    response = call.request("ask-service", "GET", f"/v1/build-requests/{REQUEST}")
    assert (response.status_code, error_code(response)) == (422, "validation_failed")


# ------------------------------------------------------------------ REG-08: past its lifetime


def test_reg_08_expire_ends_the_life_of_a_live_requested_build_now(call, rows):
    from ifp_common import clock

    clock.freeze(T0 + datetime.timedelta(hours=2))
    made = rows(expire=requested_build(expires_at=T0 + datetime.timedelta(hours=2)))
    response = call.request("projection-builder", "POST", f"/v1/builds/{BUILD}/expire", json={})
    assert response.status_code == 200, response.text
    assert response.json()["expires_at"] == "2026-12-21T10:40:11Z" and response.json()["kind"] == "requested"
    assert made["expire"].calls[0][0][1:] == (BUILD, T0 + datetime.timedelta(hours=2))


def test_reg_08_a_requested_build_past_its_lifetime_is_listed_for_the_builder_to_retire(call, rows):
    from ifp_common import clock

    later = T0 + datetime.timedelta(hours=25)
    clock.freeze(later)
    made = rows(due_for_retire=[requested_build()])
    response = call.request("projection-builder", "GET", "/v1/builds/due-for-retire")
    assert response.status_code == 200, response.text
    (item,) = response.json()["items"]
    assert (item["build_id"], item["kind"], item["sources_left_out"]) == (BUILD, "requested", ["internal.engagements"])
    assert made["due_for_retire"].calls[0][0][1] == later                   # decided with the clock of now


def test_reg_08_only_the_builder_may_expire_or_list_what_is_due(call, rows):
    rows(expire=requested_build(), due_for_retire=[])
    for identity in ("query-api", "ask-service", "first-builds", "oversight-service"):
        response = call.request(identity, "POST", f"/v1/builds/{BUILD}/expire", json={})
        assert (response.status_code, error_code(response)) == (403, "caller_not_allowed"), identity
