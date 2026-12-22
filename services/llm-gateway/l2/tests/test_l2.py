"""The container tests of llm-gateway (L2): the image as the platform builds it, with the keys
keys-init makes, the platform's opa image with the generated bundle, and stand-ins for
session-service and audit-service. LOCAL_ROUTE=stub, no API key (the EU cell's settings).
"""

from __future__ import annotations

import json
import time

import pytest

import gw

STATEMENT = "Portfolio PRT-EU-M001 has an exposure of 0.42 to factor Momentum, a change of +0.07 over the week."


def test_ready_with_every_check(ready):
    assert ready == {"status": "ready", "checks": {"keys": True, "generated": True, "session_service": True,
                                                    "policy": True, "audit": True, "local_route": True}}


def test_release_loaded_was_written_at_start_with_the_instruction_fingerprints(ready):
    deadline = time.monotonic() + 60
    while not gw.audit_events("release.loaded") and time.monotonic() < deadline:
        time.sleep(1)
    event = gw.audit_events("release.loaded")[0]
    assert event["caller"] == "llm-gateway"
    assert set(event["fields"]["instructions"]) == {"research", "risk", "client", "trading", "ops"}
    assert all(value.startswith("sha256:") for value in event["fields"]["instructions"].values())
    assert event["fields"]["release"].startswith("sha256:") and event["fields"]["policy_data"].startswith("sha256:")


def test_route_preview_against_the_real_policy_engine(ready):
    walled = gw.call("ask-service", "POST", "/v1/route-preview",
                     json={"wall_scope": "eu-m001", "build": {"build_id": "b_" + "1" * 32, "synthetic": True,
                                                              "resident": True}}).json()
    assert (walled["route"], walled["backend"], walled["location"], walled["rule"], walled["hosted_configured"]) == \
        ("local", "stub", "in_cell", "walled-or-resident", False)
    public = gw.call("ask-service", "POST", "/v1/route-preview",
                     json={"wall_scope": "eu-public", "build": {"build_id": "b_" + "1" * 32, "synthetic": True,
                                                                "resident": False}}).json()
    assert public["permitted"] == ["local", "hosted"] and public["route"] == "local"  # no key: not configured


def test_the_slice_question_end_to_end_on_the_stub(ready):
    gw.audit_reset()
    token, claims = gw.session()
    opened = gw.open_run(token, claims)
    assert opened.status_code == 201, opened.text
    assert opened.json()["route"] == "local" and opened.json()["plan_mode"] == "guided"
    envelope = gw.envelope(claims, [STATEMENT])
    assert gw.hand_back(token, claims, [envelope]).json()["envelopes_in_run"] == 1
    step = gw.step(token, claims).json()
    assert step["kind"] == "final" and step["citation_count"] == 1
    answer = gw.answer(token, claims).json()
    assert answer["answer"]["text"] == STATEMENT + " [1]"
    assert answer["answer"]["citations"] == [{"marker": 1, "fact_id": envelope["body"]["facts"][0]["fact_id"]}]
    assert answer["envelopes"] == [envelope]
    events = gw.audit_events()
    assert [e["event_type"] for e in events] == ["run.opened", "model.call.opened", "model.call.closed", "run.closed"]
    assert events[0]["session_id"] == claims["sid"] and events[0]["run_id"] == claims["run"]
    assert events[1]["payloads"][0]["kind"] == "prompt"
    assert STATEMENT not in json.dumps([e["fields"] for e in events])


def test_refusals_over_http(ready):
    token, claims = gw.session()
    gw.open_run(token, claims)
    other_token, other = gw.session()
    foreign = gw.envelope(other, [STATEMENT])
    assert gw.code(gw.hand_back(token, claims, [foreign])) == "envelope_foreign_session"
    assert gw.code(gw.call("agent-risk-m002", "POST", f"/v1/runs/{claims['run']}/steps", bearer=token,
                           json={})) == "session_holder_mismatch"
    assert gw.code(gw.call(claims["holder"], "GET", f"/v1/runs/{claims['run']}/answer", bearer=token)) == \
        "caller_not_allowed"
    assert gw.code(gw.call(claims["holder"], "POST", f"/v1/runs/{claims['run']}/steps", bearer=token,
                           json={"text": "free text"})) == "validation_failed"
    token2, claims2 = gw.session()
    assert gw.code(gw.open_run(token2, claims2, question=gw.SLICE_QUESTION + "!")) == "question_mismatch"
    gw.close_session(claims["sid"])
    assert gw.code(gw.step(token, claims)) == "session_closed"


# ------------------------------------------------------------------ phases (checks/l2.sh)


@pytest.mark.phase
@pytest.mark.audit_down
def test_audit_down_no_run_is_opened():
    token, claims = gw.session()
    response = gw.open_run(token, claims)
    assert response.status_code == 503 and gw.code(response) == "audit_unavailable"


@pytest.mark.phase
@pytest.mark.session_down
def test_session_service_down_every_session_path_is_refused():
    token, claims = gw.session()
    response = gw.open_run(token, claims)
    assert response.status_code == 503 and gw.code(response) == "session_state_unavailable"


@pytest.mark.phase
@pytest.mark.opa_down
def test_opa_down_no_preview_and_no_run():
    preview = gw.call("ask-service", "POST", "/v1/route-preview", json={"wall_scope": "eu-m001", "build": None})
    assert preview.status_code == 503 and gw.code(preview) == "policy_unavailable"
    token, claims = gw.session()
    assert gw.code(gw.open_run(token, claims)) == "policy_unavailable"


STATE = "/state/run.json"


@pytest.mark.phase
@pytest.mark.restart_prepare
def test_before_the_restart_a_run_is_open():
    gw.audit_reset()
    token, claims = gw.session()
    assert gw.open_run(token, claims).status_code == 201
    with open(STATE, "w") as handle:
        json.dump({"token": token, "claims": claims}, handle)


@pytest.mark.phase
@pytest.mark.restarted
def test_after_a_restart_release_loaded_again_and_open_runs_are_gone():
    gw.wait_ready()
    deadline = time.monotonic() + 60
    while not gw.audit_events("release.loaded") and time.monotonic() < deadline:
        time.sleep(1)
    assert len(gw.audit_events("release.loaded")) == 1
    with open(STATE) as handle:
        saved = json.load(handle)
    response = gw.answer(saved["token"], saved["claims"])
    assert response.status_code == 404 and gw.code(response) == "not_found"  # ask-service marks the turn interrupted
