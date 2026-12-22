"""Cases of later branches, written now and expected to fail until then (delivery plan,
section 1: "cases that depend on a later branch are marked expected to fail").

- LLM-20 to LLM-31 and contract cases 2, 14, 15, 16 (hosted part): the hosted route through
  the vendor's library, llm-egress and the fake-anthropic server - branch 29
  feat/access-hosted-route-and-fake. In this branch a step on the hosted route is 501.
- LLM-32 and contract case 20: the llama.cpp route - branch 28 feat/access-local-model. In
  this branch a step on LOCAL_ROUTE=llama is 501.

The hosted cases run here against the address the fake server will have
(HOSTED_BASE_URL=http://fake-anthropic:8000, ANTHROPIC_API_KEY=fake-key, as section 8 of the
contract starts the stack). Branch 29 runs them in L4 against the real fake container.
"""

from __future__ import annotations

import os

import httpx
import pytest

from conftest import error_code

UNTIL_29 = pytest.mark.xfail(strict=True, reason="expected to fail until 29 feat/access-hosted-route-and-fake")
UNTIL_28 = pytest.mark.xfail(strict=True, reason="expected to fail until 28 feat/access-local-model")

FAKE = {"ANTHROPIC_API_KEY": "fake-key", "HOSTED_BASE_URL": "http://fake-anthropic:8000"}
PUBLIC = {"scope": "eu-public", "agent": "research"}
GLOBAL_BUILD = {"build_id": "b_" + "2" * 32, "synthetic": True, "resident": False}


def hosted_run(gw, question: str):
    token, claims = gw.session(question=question, **PUBLIC)
    response = gw.open(token, claims, question=question, build=GLOBAL_BUILD)
    assert response.status_code == 201 and response.json()["route"] == "hosted"
    return token, claims


def fake_requests() -> list[dict]:
    return httpx.get("http://fake-anthropic:8000/_test/requests", timeout=5).json()


@UNTIL_29
def test_llm_20_hosted_normal_answer_through_the_vendor_library_and_llm_egress(make_gateway):
    gw = make_gateway(**FAKE)
    token, claims = hosted_run(gw, "What is the profile of issuer ISS-GL-0001?")
    step = gw.step(token, claims)
    assert step.status_code == 200 and step.json()["kind"] == "final"
    assert gw.answer(token, claims).json()["status"] == "final"


@UNTIL_29
def test_llm_21_and_case_2_fake_asks_for_a_tool_then_answers(make_gateway):
    gw = make_gateway(**FAKE)
    question = 'Profile please. [[fake:call issuer_profile {"issuer": "ISS-GL-0001"}]]'
    token, claims = hosted_run(gw, question)
    first = gw.step(token, claims).json()
    assert first["kind"] == "tool_requests" and first["tool_requests"][0]["operation"] == "issuer_profile"
    envelope = gw.tokens.envelope(claims, operation="issuer_profile", resident=False)
    gw.hand_back(token, claims, [{"request_id": first["tool_requests"][0]["request_id"], "envelope": envelope,
                                  "error_code": None}])
    assert gw.step(token, claims).json()["kind"] == "final"
    sent = fake_requests()[-1]["body"]
    assert all(tool.get("strict") is True for tool in sent["tools"]) and sent["tool_choice"] == {"type": "auto"}
    assert not {"temperature", "top_p", "top_k", "thinking"} & set(sent)
    assert '"sig"' not in str(sent["messages"])


@UNTIL_29
def test_llm_22_a_streamed_answer_is_assembled(make_gateway):
    gw = make_gateway(**FAKE)
    token, claims = hosted_run(gw, "What is the profile of issuer ISS-GL-0001?")
    gw.step(token, claims)
    assert gw.answer(token, claims).json()["answer"]["text"] == "Nothing was found in this view."


@UNTIL_29
def test_llm_23_and_case_14_the_model_declines(make_gateway):
    gw = make_gateway(**FAKE)
    token, claims = hosted_run(gw, "Explain. [[fake:refusal]]")
    step = gw.step(token, claims).json()
    assert step["kind"] == "refused" and step["refusal"] == {"category": "cyber"}
    assert gw.answer(token, claims).json()["status"] == "refused"
    assert gw.audit.of_type("model.call.closed")[-1]["outcome"] == "refused"


@UNTIL_29
def test_llm_24_too_many_requests_then_normally(make_gateway):
    gw = make_gateway(**FAKE)
    token, claims = hosted_run(gw, "Profile. [[fake:rate_limit 1]]")
    assert gw.step(token, claims).json()["kind"] == "final"


@UNTIL_29
def test_llm_25_and_case_15_overloaded_every_time(make_gateway):
    gw = make_gateway(**FAKE)
    token, claims = hosted_run(gw, "Profile. [[fake:overloaded 9]]")
    response = gw.step(token, claims)
    assert response.status_code == 503 and error_code(response) == "hosted_model_overloaded"
    assert gw.audit.of_type("model.call.closed")[-1]["reason_code"] == "hosted_model_overloaded"


@UNTIL_29
def test_llm_26_the_fake_never_answers(make_gateway):
    gw = make_gateway(HOSTED_TIMEOUT_SECONDS="1", **FAKE)
    token, claims = hosted_run(gw, "Profile. [[fake:slow 30]]")
    assert error_code(gw.step(token, claims)) == "hosted_model_overloaded"


@UNTIL_29
def test_llm_27_a_cut_stream_records_no_partial_answer(make_gateway):
    gw = make_gateway(**FAKE)
    token, claims = hosted_run(gw, "Profile. [[fake:stream_cut]]")
    assert error_code(gw.step(token, claims)) == "hosted_model_overloaded"
    assert gw.answer(token, claims).json()["answer"]["text"] is None


@UNTIL_29
def test_llm_28_the_fakes_record_after_an_eu_walled_question(make_gateway):
    httpx.delete("http://fake-anthropic:8000/_test/requests", timeout=5)
    gw = make_gateway(**FAKE)
    token, claims = gw.session()
    gw.open(token, claims, build={"build_id": "b_" + "3" * 32, "synthetic": True, "resident": True})
    gw.hand_back(token, claims, [{"request_id": None, "envelope": gw.tokens.envelope(claims), "error_code": None}])
    gw.step(token, claims)
    assert fake_requests() == []


@UNTIL_29
def test_llm_29_the_request_shape_seen_by_the_fake(make_gateway):
    gw = make_gateway(**FAKE)
    hosted_run(gw, "Profile.")
    body = fake_requests()[-1]["body"]
    assert body["model"] == "claude-opus-5-5" and body.get("tool_choice", {}).get("type") in (None, "auto")


@UNTIL_29
def test_llm_30_llm_egress_refuses_another_host():
    proxy = os.environ.get("HOSTED_PROXY_URL", "http://llm-egress-eu:8000")
    with httpx.Client(proxy=proxy, timeout=5) as client:
        response = client.get("https://example.org/")
    assert response.status_code == 403


@UNTIL_29
def test_llm_31_local_llm_reaches_nothing_but_the_gateway():
    with pytest.raises(httpx.HTTPError):
        httpx.get("http://local-llm-eu:8000/health", timeout=2)
    raise AssertionError("runs in the wall-tests suite (L4) from inside local-llm's network")


@UNTIL_29
def test_case_16_hosted_bad_tool_and_uncited(make_gateway):
    gw = make_gateway(**FAKE)
    token, claims = hosted_run(gw, "Profile. [[fake:bad_tool]]")
    assert error_code(gw.step(token, claims)) == "model_output_invalid"


@UNTIL_28
def test_llm_32_the_slice_question_with_the_real_local_model(make_gateway):
    gw = make_gateway(LOCAL_ROUTE="llama")
    token, claims = gw.session()
    gw.open(token, claims)
    gw.hand_back(token, claims, [{"request_id": None, "envelope": gw.tokens.envelope(claims), "error_code": None}])
    assert gw.step(token, claims).json()["kind"] == "final"
    assert gw.answer(token, claims).json()["answer"]["citations"]


@UNTIL_28
def test_case_20_local_model_stopped(make_gateway):
    gw = make_gateway(LOCAL_ROUTE="llama", LOCAL_LLM_URL="http://127.0.0.1:9")
    token, claims = gw.session()
    gw.open(token, claims)
    response = gw.step(token, claims)
    assert response.status_code == 503 and error_code(response) == "local_llm_unavailable"
