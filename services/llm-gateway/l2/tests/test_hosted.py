"""The hosted route in containers (level L2, branch 29): the gateway image with ANTHROPIC_API_KEY=
fake-key, the llm-egress image allowing fake-anthropic:8000 only, the fake-anthropic image.
Run by checks/l2_hosted.sh over compose.test.yaml + compose.hosted.yaml (project ifp-t29-gateway).

Marked "phase" (never in the main suite of checks/l2.sh) and "hosted" or "no_key":
    hosted    LLM-20, LLM-21, LLM-23, LLM-25, LLM-28 (EU), LLM-29 over HTTP, as the cell runs them
    no_key    LLM-16: the gateway restarted with an empty key: "not configured", the fake gets nothing
"""

from __future__ import annotations

import json
import os

import httpx
import pytest

import gw

FAKE = os.environ.get("FAKE_URL", "http://fake-anthropic:8000")
NOTHING = "Nothing was found in this view."
CALL = '[[fake:call issuer_profile {"issuer": "ISS-GL-0001"}]]'


def fake_requests() -> list[dict]:
    return httpx.get(FAKE + "/_test/requests", timeout=10).json()


def fake_clear() -> None:
    httpx.delete(FAKE + "/_test/requests", timeout=10).raise_for_status()


def public_run(question: str) -> tuple[str, dict, dict]:
    token, claims = gw.session("eu-public", question=question)
    opened = gw.open_run(token, claims, question, resident=False)
    assert opened.status_code == 201, opened.text
    return token, claims, opened.json()


def hand_back_for(token: str, claims: dict, request_id: str, envelope: dict | None, error_code: str | None = None):
    return gw.call(claims["holder"], "POST", f"/v1/runs/{claims['run']}/tool-results", bearer=token,
                   json={"results": [{"request_id": request_id, "envelope": envelope, "error_code": error_code}]})


@pytest.fixture(autouse=True)
def _clear_fake(request):
    if request.node.get_closest_marker("hosted") or request.node.get_closest_marker("no_key"):
        fake_clear()


@pytest.mark.phase
@pytest.mark.hosted
def test_preview_says_hosted_for_a_public_scope_and_global_rows(ready):
    response = gw.call("ask-service", "POST", "/v1/route-preview", json={
        "wall_scope": "eu-public", "build": {"build_id": "b_" + "2" * 32, "synthetic": True, "resident": False}})
    body = response.json()
    assert (body["route"], body["backend"], body["location"], body["hosted_configured"]) == (
        "hosted", "anthropic", "outside", True)


@pytest.mark.phase
@pytest.mark.hosted
def test_llm_20_a_normal_answer_through_llm_egress(ready):
    token, claims, opened = public_run("What is the profile of issuer ISS-GL-0001?")
    assert (opened["route"], opened["plan_mode"]) == ("hosted", "model")
    step = gw.step(token, claims)
    # The fake answers without asking for a tool: since branch 39 the run looked nothing up and
    # ends refused no_approved_query (api/llm-gateway.md 6.3); the text is not released.
    assert step.status_code == 200 and step.json()["kind"] == "refused", step.text
    answer = gw.answer(token, claims).json()
    assert answer["status"] == "refused" and answer["refusal"]["code"] == "no_approved_query"
    assert answer["answer"]["text"] is None and answer["envelopes"] == []
    received = fake_requests()
    assert len(received) == 1 and received[0]["body"]["model"] == "claude-opus-5-5"
    assert "x-api-key" not in received[0]["headers"] and "authorization" not in received[0]["headers"]


@pytest.mark.phase
@pytest.mark.hosted
def test_llm_21_and_llm_29_a_tool_round_with_the_envelope_body_without_its_signature(ready):
    token, claims, _ = public_run(f"Profile please. {CALL}")
    first = gw.step(token, claims).json()
    assert first["kind"] == "tool_requests"
    request = first["tool_requests"][0]
    envelope = gw.envelope(claims, ["Issuer ISS-GL-0001 is Northwind Energy SE."], operation="issuer_profile",
                           resident=False)
    assert hand_back_for(token, claims, request["request_id"], envelope).status_code == 200
    assert gw.step(token, claims).json()["kind"] == "final"
    answer = gw.answer(token, claims).json()
    assert answer["answer"]["text"] == "Issuer ISS-GL-0001 is Northwind Energy SE. [1]"
    one, two = fake_requests()
    assert two["body"]["messages"][:len(one["body"]["messages"])] == one["body"]["messages"]
    assert two["body"]["messages"][1]["content"][0]["type"] == "thinking"
    assert '"sig"' not in json.dumps(two["body"]["messages"])
    assert all(tool["strict"] is True for tool in two["body"]["tools"]) and two["body"]["tool_choice"] == {"type": "auto"}
    assert not {"temperature", "top_p", "top_k", "thinking"} & set(two["body"])


@pytest.mark.phase
@pytest.mark.hosted
def test_llm_23_the_model_declines(ready):
    token, claims, _ = public_run("Explain. [[fake:refusal]]")
    step = gw.step(token, claims).json()
    assert step["kind"] == "refused" and step["refusal"] == {"category": "cyber"}
    assert gw.answer(token, claims).json()["status"] == "refused"


@pytest.mark.phase
@pytest.mark.hosted
def test_llm_25_overloaded_every_time(ready):
    token, claims, _ = public_run("Profile. [[fake:overloaded 9]]")
    response = gw.step(token, claims)
    assert response.status_code == 503 and gw.code(response) == "hosted_model_overloaded"
    assert len(fake_requests()) == 3


@pytest.mark.phase
@pytest.mark.hosted
def test_llm_27_a_cut_stream_through_the_proxy(ready):
    token, claims, _ = public_run("Profile. [[fake:stream_cut]]")
    response = gw.step(token, claims)
    assert response.status_code == 503 and gw.code(response) == "hosted_model_overloaded"
    assert gw.answer(token, claims).json()["answer"]["text"] is None


@pytest.mark.phase
@pytest.mark.hosted
def test_llm_28_an_eu_walled_question_sends_the_fake_nothing(ready):
    token, claims = gw.session("eu-m001")
    opened = gw.open_run(token, claims, resident=False).json()
    assert opened["route"] == "local" and opened["rule"] == "walled-or-resident"
    gw.hand_back(token, claims, [gw.envelope(claims, ["Portfolio PRT-EU-M001 has an exposure of 0.42."])])
    assert gw.step(token, claims).json()["kind"] == "final"
    assert fake_requests() == []


@pytest.mark.phase
@pytest.mark.hosted
def test_the_runner_is_not_on_llm_out_but_reaches_the_fake_only_through_egress(ready):
    # The runner shares egress with the fake (to read its record) - and so with the proxy; the
    # proxy still lets only fake-anthropic:8000 through.
    proxy = os.environ.get("EGRESS_URL", "http://llm-egress-eu:8000")
    with httpx.Client(proxy=proxy, trust_env=False, timeout=10) as client:
        assert client.get("http://example.org/").status_code == 403
        assert client.get(FAKE + "/healthz").status_code == 200


@pytest.mark.phase
@pytest.mark.no_key
def test_llm_16_without_a_key_the_hosted_route_is_not_configured(ready):
    response = gw.call("ask-service", "POST", "/v1/route-preview", json={
        "wall_scope": "eu-public", "build": {"build_id": "b_" + "2" * 32, "synthetic": True, "resident": False}})
    body = response.json()
    assert (body["route"], body["hosted_configured"], body["permitted"]) == ("local", False, ["local", "hosted"])
    token, claims = gw.session("eu-public", question="What is the profile of issuer ISS-GL-0001?")
    opened = gw.open_run(token, claims, "What is the profile of issuer ISS-GL-0001?", resident=False).json()
    assert opened["route"] == "local" and opened["backend"] == "stub"
    assert gw.step(token, claims).json()["kind"] == "final"
    assert fake_requests() == []
