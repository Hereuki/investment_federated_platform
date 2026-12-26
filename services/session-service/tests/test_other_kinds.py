"""Build-test sessions (5.6, contract case 16), cross-region sessions (5.7, contract case 27, the
side of the cell that is asked) and the JWKS path (5.1, contract case 25)."""

from __future__ import annotations

import datetime

import pytest

from conftest import SUBS, FakeOpa, decode, error_code, session_body
from ifp_common import clock
from ifp_common.session import verify_session_token

BUILD = "/v1/build-test-sessions"
XREGION = "/v1/xregion-sessions"
JWKS = "/v1/keycloak/jwks"


# ------------------------------------------------------------------ 5.6 build-test sessions


def test_case16_the_builder_gets_a_build_test_session(call, parts):
    body = {"projection": "risk", "wall_scope": "eu-m001", "time_pair": {"mode": "latest"}}
    response = call("projection-builder", "POST", BUILD, json=body)
    assert response.status_code == 201, response.text
    answer = response.json()
    token = answer["session_token"]
    claims = verify_session_token(token, "graph-slot", parts.keys.keyset())
    raw = decode(token)[1]
    assert raw["exp"] == raw["iat"] + 900
    assert (raw["kind"], raw["sub"], raw["sub_type"], raw["roles"]) == ("build_test", "service:projection-builder",
                                                                         "service", [])
    assert (raw["agent"], raw["projection"], raw["contract"], raw["holder"]) == (None, "risk", "risk", None)
    assert raw["purpose"] == "build_verification" and raw["aud"] == ["graph-slot"]  # case 30
    assert (raw["wall_scope"], raw["walls"]) == ("eu-m001", ["M-EU-001"]) and claims.region == "EU"
    assert (raw["run"], raw["cnv"], raw["trn"], raw["qh"]) == (None, None, None, None)
    [event] = parts.audit.of_type("session.opened")
    assert event["ids"]["actor"] == "service:projection-builder" and event["fields"]["kind"] == "build_test"
    assert event["fields"]["asked_by"] == "projection-builder"
    row = parts.store.rows[raw["sid"]]
    assert row["kind"] == "build_test" and row["sub"] == "service:projection-builder"
    # The builder closes it when its tests are done (5.9), with work_done.
    closed = call("projection-builder", "POST", f"/v1/sessions/{raw['sid']}/close", json={"reason": "work_done"})
    assert closed.status_code == 200 and closed.json()["close_reason"] == "work_done"


def test_case16_a_fixed_time_pair_and_every_standing_projection(call, parts):
    tp = {"mode": "fixed", "as_of": "2026-12-18", "known_at": "2026-12-18T23:59:59Z"}
    clock.freeze(datetime.datetime(2026, 12, 21, 9, 0, tzinfo=datetime.timezone.utc))
    for projection, scope in (("risk", "eu-m002"), ("research", "eu-rl01"), ("client", "eu-m001"),
                              ("trading", "eu-m001"), ("ops", "eu-public")):
        response = call("projection-builder", "POST", BUILD,
                        json={"projection": projection, "wall_scope": scope, "time_pair": tp})
        assert response.status_code == 201, (projection, response.text)
        assert decode(response.json()["session_token"])[1]["tp"] == tp


def test_case16_only_the_builder(call, parts):
    body = {"projection": "risk", "wall_scope": "eu-m001", "time_pair": {"mode": "latest"}}
    for caller in ("ask-service", "first-builds", "registry-api"):
        response = call(caller, "POST", BUILD, json=body)
        assert (response.status_code, error_code(response)) == (403, "caller_not_allowed"), caller
    assert parts.store.rows == {}


@pytest.mark.parametrize("body", [
    {"projection": "steward", "wall_scope": "eu-m001", "time_pair": {"mode": "latest"}},
    {"projection": "risk", "wall_scope": "eu-all", "time_pair": {"mode": "latest"}},
    {"projection": "risk", "wall_scope": "us-m001", "time_pair": {"mode": "latest"}},
    {"projection": "risk", "wall_scope": "eu-m001"},
    {"projection": "risk", "wall_scope": "eu-m001", "time_pair": {"mode": "latest"}, "agent": "risk"},
])
def test_case16_unknown_projection_or_scope(call, parts, body):
    response = call("projection-builder", "POST", BUILD, json=body)
    assert (response.status_code, error_code(response)) == (422, "validation_failed")


def test_case16_opa_is_asked(call, parts):
    fake = FakeOpa("deny")
    parts.runtime.opa = fake.engine()
    response = call("projection-builder", "POST", BUILD,
                    json={"projection": "risk", "wall_scope": "eu-m001", "time_pair": {"mode": "latest"}})
    assert error_code(response) == "policy_denied"
    assert fake.inputs[0]["kind"] == "build_test" and fake.inputs[0]["subject"] == {
        "type": "service", "id": "projection-builder", "auth_time": None}
    assert fake.inputs[0]["entitlements"] == {"roles": [], "regions": [], "mandates": [], "restricted_lists": [],
                                              "walls": []}


# ------------------------------------------------------------------ 5.7 cross-region sessions (this cell's side)


def xregion(call, person, context="eu-m001", agent="risk", **token):
    return call("xregion-broker", "POST", XREGION, json={"context_id": context, "agent": agent},
                bearer=call.parts.realm.token(person, **token))


def test_case27_a_token_exchanged_by_the_other_cells_portal(call, parts):
    # gina.global asks in the US cell; the US portal exchanged her token for THIS cell's audience.
    response = xregion(call, "gina.global", azp="ifp-portal-us")
    assert response.status_code == 201, response.text
    raw = decode(response.json()["session_token"])[1]
    assert raw["kind"] == "xregion" and raw["flags"]["aggregate_only"] is True and raw["holder"] is None
    assert raw["purpose"] == "cross_region_aggregate" and raw["aud"] == ["xregion-query", "graph-slot",
                                                                          "audit-service"]
    assert (raw["run"], raw["cnv"], raw["trn"], raw["qh"], raw["tp"]) == (None, None, None, None, {"mode": "latest"})
    assert raw["sub"] == "person:" + SUBS["gina.global"] and raw["wall_scope"] == "eu-m001"
    # Every other check is unchanged: the audience must be this cell's.
    assert error_code(xregion(call, "gina.global", azp="ifp-portal-us", aud="ifp-platform-us")) \
        == "keycloak_wrong_audience"
    assert error_code(xregion(call, "gina.global", azp="sys-sample-dashboard")) == "keycloak_client_not_allowed"


def test_case27_a_person_without_the_context_in_this_cell(call, parts):
    assert error_code(xregion(call, "ulf.risk", azp="ifp-portal-us")) == "not_entitled"
    assert error_code(xregion(call, "gina.global", context="eu-m002", azp="ifp-portal-us")) == "not_entitled"
    assert parts.audit.of_type("session.refused")[0]["fields"]["kind"] == "xregion"


def test_case27_the_21st_session_of_a_day(call, parts):
    assert parts.policy.xregion_per_day() == 20
    for _ in range(20):
        assert xregion(call, "gina.global", azp="ifp-portal-us").status_code == 201
    response = xregion(call, "gina.global", azp="ifp-portal-us")
    assert (response.status_code, error_code(response)) == (429, "xregion_budget_exhausted")
    assert parts.audit.of_type("session.refused")[-1]["reason_code"] == "xregion_budget_exhausted"
    # Another person and another kind are not counted.
    assert xregion(call, "rob.risk", azp="ifp-portal-us").status_code == 201
    response = call("ask-service", "POST", "/v1/sessions", json=session_body(), bearer=parts.realm.token("gina.global"))
    assert response.status_code == 201


def test_case27_only_the_broker_closes_it(call, parts):
    sid = xregion(call, "gina.global", azp="ifp-portal-us").json()["session"]["sid"]
    assert error_code(call("ask-service", "POST", f"/v1/sessions/{sid}/close", json={"reason": "answer_filed"})) \
        == "not_found"
    assert call("xregion-broker", "POST", f"/v1/sessions/{sid}/close", json={"reason": "answer_filed"}).status_code == 200


def test_xregion_only_for_the_broker(call, parts):
    token = parts.realm.token("gina.global", azp="ifp-portal-us")
    response = call("ask-service", "POST", XREGION, json={"context_id": "eu-m001", "agent": "risk"}, bearer=token)
    assert error_code(response) == "caller_not_allowed"


# ------------------------------------------------------------------ 5.1 the JWKS


def test_case25_jwks_up_cached_and_never_reachable(call, parts, monkeypatch):
    response = call("ask-service", "GET", JWKS)
    assert response.status_code == 200 and response.json() == parts.realm.jwks()
    assert response.headers["Cache-Control"] == "max-age=600"
    assert call("oversight-service", "GET", JWKS).status_code == 200
    assert error_code(call("query-api", "GET", JWKS)) == "caller_not_allowed"
    parts.realm.up = False
    assert call("ask-service", "GET", JWKS).status_code == 200  # from the cache
    assert parts.audit.events == [] or all(e["event_type"] == "call.refused" for e in parts.audit.events)


def test_case25_keycloak_never_reachable(call, parts):
    parts.realm.up = False
    response = call("ask-service", "GET", JWKS)
    assert (response.status_code, error_code(response)) == (503, "identity_unavailable")
