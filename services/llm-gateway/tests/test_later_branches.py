"""Cases of later branches, written now and expected to fail until then (delivery plan,
section 1: "cases that depend on a later branch are marked expected to fail").

- LLM-32 and contract case 20: the llama.cpp route - branch 28 feat/access-local-model. Until
  then a step on LOCAL_ROUTE=llama is 501.

The hosted cases (LLM-20 to LLM-30, contract cases 2, 14, 15, 16) were here until branch 29;
they run now in test_hosted.py against the real llm-egress and fake-anthropic. LLM-31 (from
local-llm's network nothing but the gateway is reachable) is a stack case: it runs in
checks/hosted_stack_check.sh.
"""

from __future__ import annotations

import pytest

from conftest import error_code

UNTIL_28 = pytest.mark.xfail(strict=True, reason="expected to fail until 28 feat/access-local-model")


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
