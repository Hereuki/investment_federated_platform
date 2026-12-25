"""The llama route (api/llm-gateway.md, 7.2; branch 28 feat/access-local-model), in L1.

The llama.cpp server is a stand-in here (FakeLlama, behind httpx.MockTransport) that answers in
the server's OpenAI-compatible chat shape and records every request. What runs is the real
gateway with LOCAL_ROUTE=llama and the real backend (app.llama.LlamaBackend).

Cases: LLM-32 (the L1 part: the slice question in guided mode gives an answer with citations
through the llama backend), contract case 20 (the local model stopped), the error mapping of
7.2, the translation to the chat shape and back, thinking off (LLC-06, the gateway's part),
the time of a step, /readyz. The real model: LLM-32 and LLC-01 to LLC-14 run in the stack
(tests/local-model/checks/l3.sh and stack_check.sh); the last test here marks that.
"""

from __future__ import annotations

import json

import httpx
import pytest

from app import llama
from app.backends import Backend, ModelOutput
from app.llama import LlamaBackend, chat_messages, chat_request, clean_text, has_thought, read_answer
from conftest import SLICE_QUESTION, error_code

IN_THE_STACK = pytest.mark.xfail(strict=True, reason="L3/L4: the real model runs in tests/local-model/checks/")
LLAMA_URL = "http://local-llm-eu:8000"
STATEMENTS = [
    "The exposure of PRT-EU-M001 to the factor Momentum changed by -0.12 over the week, from -0.19 to -0.31.",
    "The exposure of PRT-EU-M001 to the factor Size changed by 0.08 over the week, from 0.10 to 0.18.",
]


def chat(content: str | None = "Done.", *, reasoning: str | None = None, tool_calls: list | None = None,
         finish: str | None = None, usage: dict | None = None) -> dict:
    message: dict = {"role": "assistant", "content": content}
    if reasoning is not None:
        message["reasoning_content"] = reasoning
    if tool_calls is not None:
        message["tool_calls"] = tool_calls
    return {"id": "chatcmpl-1", "object": "chat.completion", "model": "Qwen3-4B-Q4_K_M.gguf",
            "choices": [{"index": 0, "message": message,
                         "finish_reason": finish or ("tool_calls" if tool_calls else "stop")}],
            "usage": usage or {"prompt_tokens": 1234, "completion_tokens": 56, "total_tokens": 1290}}


class FakeLlama:
    """The llama.cpp server: GET /health and POST /v1/chat/completions. `answers` are taken in
    order (a dict is the JSON body of a 200; an int a status with an error body; an exception
    is raised; a callable gets the request); the last one repeats."""

    def __init__(self, *answers, health: int = 200):
        self.answers = list(answers) or [chat()]
        self.health = health
        self.requests: list[dict] = []
        self.timeouts: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(self.health, json={"status": "ok" if self.health == 200 else "loading model"})
        assert request.method == "POST" and request.url.path == "/v1/chat/completions", request.url
        assert "authorization" not in request.headers  # 7.2: no credential
        self.requests.append(json.loads(request.content))
        self.timeouts.append(dict(request.extensions.get("timeout") or {}))
        answer = self.answers[min(len(self.requests) - 1, len(self.answers) - 1)]
        if callable(answer) and not isinstance(answer, type):
            answer = answer(request)
        if isinstance(answer, BaseException):
            raise answer
        if isinstance(answer, int):
            return httpx.Response(answer, json={"error": {"code": answer, "message": "error", "type": "server_error"}})
        return httpx.Response(200, json=answer)

    def backend(self, **kw) -> LlamaBackend:
        kw.setdefault("connect_retry_seconds", 0.3)
        return LlamaBackend(LLAMA_URL, transport=httpx.MockTransport(self.handler), **kw)


class Recorder(Backend):
    """The hosted route: must never be reached from a run on the local route."""

    name = "anthropic"

    def __init__(self):
        self.calls: list = []

    async def call(self, run, request):
        self.calls.append(request)
        return ModelOutput("final", "end_turn", "claude-opus-5-5", [{"type": "text", "text": "x"}], text="x")


def item(envelope=None, request_id=None, error_code=None):
    return {"request_id": request_id, "envelope": envelope, "error_code": error_code}


def llama_gateway(make_gateway, fake: FakeLlama, *, hosted: Backend | None = None, backend_kw: dict | None = None,
                  **env):
    backends = {"local": fake.backend(**(backend_kw or {}))}
    if hosted is not None:
        backends["hosted"] = hosted
    return make_gateway(LOCAL_ROUTE="llama", backends=backends, **env)


def slice_run(gw, statements=STATEMENTS):
    token, claims = gw.session()
    opened = gw.open(token, claims)
    assert opened.status_code == 201, opened.json()
    envelope = gw.tokens.envelope(claims, statements=statements)
    assert gw.hand_back(token, claims, [item(envelope)]).status_code == 200
    return token, claims, envelope


# ------------------------------------------------------------------ LLM-32, the L1 part


def test_llm_32_guided_slice_through_the_llama_backend_gives_an_answer_with_citations(make_gateway):
    fake = FakeLlama(chat("Momentum moved most: -0.12, from -0.19 to -0.31 [F1]. Size moved by 0.08 [F2]."))
    hosted = Recorder()
    gw = llama_gateway(make_gateway, fake, hosted=hosted)
    token, claims, envelope = slice_run(gw)
    step = gw.step(token, claims)
    assert step.status_code == 200 and step.json()["kind"] == "final" and step.json()["citation_count"] == 2
    answer = gw.answer(token, claims).json()
    facts = envelope["body"]["facts"]
    assert answer["status"] == "final"
    assert answer["answer"]["text"] == "Momentum moved most: -0.12, from -0.19 to -0.31 [1]. Size moved by 0.08 [2]."
    assert [c["fact_id"] for c in answer["answer"]["citations"]] == [facts[0]["fact_id"], facts[1]["fact_id"]]
    assert answer["model"]["route"] == "local" and answer["model"]["backend"] == "llama"
    assert answer["model"]["model"] == "Qwen3-4B-Q4_K_M" and answer["model"]["location"] == "in_cell"
    assert answer["model"]["plan_mode"] == "guided"
    assert answer["usage"] == {"steps": 1, "input_tokens": 1234, "output_tokens": 56}
    assert hosted.calls == []
    closed = gw.audit.of_type("model.call.closed")[-1]
    assert closed["fields"]["answered_by_model"] == "Qwen3-4B-Q4_K_M" and closed["outcome"] == "ok"
    assert closed["fields"]["stop_reason"] == "end_turn" and closed["fields"]["vendor_status"] is None
    assert closed["payloads"][0]["json"]["choices"][0]["message"]["content"].startswith("Momentum")  # raw, unchanged


def test_the_request_the_llama_server_sees_in_guided_mode(make_gateway):
    fake = FakeLlama(chat("Momentum moved most [F1]."))
    gw = llama_gateway(make_gateway, fake, backend_kw={"max_tokens": 256})  # LOCAL_MAX_TOKENS: see test_main_*
    token, claims, envelope = slice_run(gw)
    gw.step(token, claims)
    sent = fake.requests[0]
    assert sent["model"] == "Qwen3-4B-Q4_K_M" and sent["stream"] is False and sent["max_tokens"] == 256
    assert sent["chat_template_kwargs"] == {"enable_thinking": False}
    assert "tools" not in sent and "tool_choice" not in sent  # guided: no tool is offered (5.1)
    roles = [message["role"] for message in sent["messages"]]
    assert roles == ["system", "user"]
    system, user = sent["messages"][0]["content"], sent["messages"][1]["content"]
    assert system.startswith("# Risk agent") and "Answer rules of the platform" in system
    assert user.startswith(SLICE_QUESTION)
    short = json.loads(user.split("\n\n", 1)[1])  # the short form of 5.2, as the gateway rendered it
    assert short == {"operation": "factor_exposure_changes", "more_facts_not_shown": 0,
                     "facts": [{"ref": "F1", "statement": STATEMENTS[0]}, {"ref": "F2", "statement": STATEMENTS[1]}]}
    assert '"sig"' not in json.dumps(sent) and envelope["body"]["envelope_id"] not in json.dumps(sent)
    # The audit's prompt is the exact body the server got (section 9). It holds the sampling
    # values (floating-point numbers), which an audit payload's json may not: it goes as text.
    prompt = gw.audit.of_type("model.call.opened")[0]["payloads"][0]
    assert prompt["kind"] == "prompt" and "json" not in prompt
    assert json.loads(prompt["text"]) == sent


def test_a_llama_answer_with_timings_is_audited_unchanged_as_text(make_gateway):
    """llama.cpp adds `timings` (floating-point numbers) to every answer: the response payload
    keeps it unchanged, as the JSON text (an audit payload's json holds no float)."""
    answer = chat("Momentum moved most [F1].")
    answer["timings"] = {"prompt_n": 321, "prompt_ms": 812.5, "prompt_per_second": 395.07, "predicted_ms": 1204.25}
    gw = llama_gateway(make_gateway, FakeLlama(answer))
    token, claims, _ = slice_run(gw)
    assert gw.step(token, claims).status_code == 200
    closed = gw.audit.of_type("model.call.closed")[-1]
    assert closed["outcome"] == "ok" and json.loads(closed["payloads"][0]["text"]) == answer


def test_the_route_record_and_preview_name_the_model_file(make_gateway):
    gw = llama_gateway(make_gateway, FakeLlama())
    token, claims = gw.session()
    opened = gw.open(token, claims).json()
    assert (opened["route"], opened["backend"], opened["model"], opened["location"], opened["plan_mode"]) == (
        "local", "llama", "Qwen3-4B-Q4_K_M", "in_cell", "guided")
    run_opened = gw.audit.of_type("run.opened")[0]["fields"]
    assert run_opened["backend"] == "llama" and run_opened["model"] == "Qwen3-4B-Q4_K_M"


# ------------------------------------------------------------------ case 20 and the errors of 7.2


def test_case_20_local_model_stopped(make_gateway):
    """The contract's case as written: no server at LOCAL_LLM_URL. Nothing goes elsewhere."""
    hosted = Recorder()
    gw = make_gateway(LOCAL_ROUTE="llama", LOCAL_LLM_URL="http://127.0.0.1:9", backends={"hosted": hosted})
    token, claims = gw.session()
    assert gw.open(token, claims).status_code == 201
    # something looked up, so the step calls the model (a run that looked nothing up is refused
    # no_approved_query without a model call, 6.3, branch 39)
    envelope = gw.tokens.envelope(claims, statements=[])
    gw.hand_back(token, claims, [{"request_id": None, "envelope": envelope, "error_code": None}])
    response = gw.step(token, claims)
    assert response.status_code == 503 and error_code(response) == "local_llm_unavailable"
    answer = gw.answer(token, claims).json()
    assert answer["status"] == "failed" and answer["failure_code"] == "local_llm_unavailable"
    closed = gw.audit.of_type("model.call.closed")[-1]
    assert closed["outcome"] == "error" and closed["reason_code"] == "local_llm_unavailable"
    assert hosted.calls == []


@pytest.mark.parametrize("failure,status,code", [
    (httpx.ConnectError("refused"), 503, "local_llm_unavailable"),
    (httpx.ReadTimeout("slow"), 503, "local_llm_unavailable"),
    (httpx.RemoteProtocolError("cut"), 503, "local_llm_unavailable"),
    (503, 503, "local_llm_unavailable"),  # the server is still loading the model
    (500, 502, "local_model_error"),
    (400, 502, "local_model_error"),
    ({"not": "the chat shape"}, 502, "local_model_error"),
    ({"choices": []}, 502, "local_model_error"),
])
def test_the_errors_of_7_2_end_the_run_and_go_nowhere_else(make_gateway, failure, status, code):
    hosted = Recorder()
    gw = llama_gateway(make_gateway, FakeLlama(failure), hosted=hosted)
    token, claims, _ = slice_run(gw)
    response = gw.step(token, claims)
    assert response.status_code == status and error_code(response) == code
    answer = gw.answer(token, claims).json()
    assert answer["status"] == "failed" and answer["failure_code"] == code and answer["answer"]["text"] is None
    assert hosted.calls == []
    assert gw.step(token, claims).status_code == 409  # the run has ended


def test_a_connection_refused_while_the_server_starts_is_tried_again(make_gateway):
    fake = FakeLlama(httpx.ConnectError("not yet"), 503, chat("Momentum [F1]."))
    gw = llama_gateway(make_gateway, fake, backend_kw={"connect_retry_seconds": 5})
    token, claims, _ = slice_run(gw)
    assert gw.step(token, claims).json()["kind"] == "final"
    assert len(fake.requests) == 3


def test_an_answered_request_is_never_sent_twice(make_gateway):
    fake = FakeLlama(500, chat("never"))
    gw = llama_gateway(make_gateway, fake, backend_kw={"connect_retry_seconds": 5})
    token, claims, _ = slice_run(gw)
    assert error_code(gw.step(token, claims)) == "local_model_error"
    assert len(fake.requests) == 1


# ------------------------------------------------------------------ 6.3 on the llama route: unusable output


def test_a_cut_off_answer_is_asked_again_once_then_the_run_fails(make_gateway):
    fake = FakeLlama(chat("The exposure of", finish="length"))
    gw = llama_gateway(make_gateway, fake)
    token, claims, _ = slice_run(gw)
    response = gw.step(token, claims)
    assert response.status_code == 502 and error_code(response) == "model_output_invalid"
    assert len(fake.requests) == 2
    second = fake.requests[1]["messages"]
    assert second[-2]["role"] == "assistant" and second[-2]["content"] == "The exposure of"
    assert second[-1]["role"] == "user" and "could not be used" in second[-1]["content"]


def test_an_empty_answer_is_asked_again_and_a_good_second_answer_is_recorded(make_gateway):
    fake = FakeLlama(chat(""), chat("Momentum moved most [F1]."))
    gw = llama_gateway(make_gateway, fake)
    token, claims, _ = slice_run(gw)
    step = gw.step(token, claims).json()
    assert step["kind"] == "final" and step["step_no"] == 1 and step["citation_count"] == 1
    assert len(fake.requests) == 2


def test_the_repair_attempt_gets_only_what_is_left_of_the_steps_time(make_gateway):
    fake = FakeLlama(chat("cut", finish="length"), chat("Momentum [F1]."))
    gw = llama_gateway(make_gateway, fake, backend_kw={"timeout_seconds": 300})
    token, claims, _ = slice_run(gw)
    assert gw.step(token, claims).json()["kind"] == "final"
    first, second = fake.timeouts[0]["read"], fake.timeouts[1]["read"]
    assert 299 <= first <= 300 and second <= first
    assert fake.timeouts[0]["connect"] == llama.CONNECT_SECONDS


def test_a_step_out_of_time_is_local_llm_unavailable(make_gateway):
    fake = FakeLlama(chat("cut", finish="length"))
    gw = llama_gateway(make_gateway, fake, backend_kw={"timeout_seconds": 0.5})
    token, claims, _ = slice_run(gw)
    response = gw.step(token, claims)
    assert response.status_code == 503 and error_code(response) == "local_llm_unavailable"
    assert fake.requests == []  # less than a second left: nothing is sent


# ------------------------------------------------------------------ LLC-06, the gateway's part: thinking off


def test_llc_06_a_thought_never_reaches_the_answer_of_record(make_gateway, capsys):
    fake = FakeLlama(chat("<think>\nOkay, the user wants MARKERTHOUGHT.\n</think>\n\nMomentum moved most [F1].",
                          reasoning="Okay, the user said MARKERTHOUGHT."))
    gw = llama_gateway(make_gateway, fake)
    token, claims, _ = slice_run(gw)
    gw.step(token, claims)
    answer = gw.answer(token, claims).json()["answer"]
    assert answer["text"] == "Momentum moved most [1]."
    raw = gw.audit.of_type("model.call.closed")[-1]["payloads"][0]["json"]
    assert "MARKERTHOUGHT" in json.dumps(raw)  # the response as received stays in the audit payload
    logs = capsys.readouterr()
    assert "local_model_thought_removed" in logs.out + logs.err and "MARKERTHOUGHT" not in logs.out + logs.err


@pytest.mark.parametrize("text,cleaned", [
    ("Momentum [F1].", "Momentum [F1]."),
    ("<think></think>\n\nMomentum [F1].", "Momentum [F1]."),
    ("<think>\nlet me see\n</think>Momentum [F1].", "Momentum [F1]."),
    ("Okay, thinking here.</think>\n\nMomentum [F1].", "Momentum [F1]."),
    ("<think>never closed", ""),
    ("Momentum and Size [F1, F2].", "Momentum and Size [F1] [F2]."),
    ("Three [F1,F2; F3] and [F4, 5].", "Three [F1] [F2] [F3] and [F4] [F5]."),
    ("  Momentum [F1].  ", "Momentum [F1]."),
])
def test_clean_text(text, cleaned):
    assert clean_text(text) == cleaned


def test_has_thought():
    assert has_thought(chat("x", reasoning="hmm")) and has_thought(chat("<think>a</think>x"))
    assert not has_thought(chat("x")) and not has_thought(chat("x", reasoning="")) and not has_thought({})


# ------------------------------------------------------------------ model mode on the llama route


def test_model_mode_tool_call_round_trip_through_the_chat_shape(make_gateway):
    question = "Which factor exposures moved most this week in portfolio PRT-EU-M001?"
    call = {"id": "call_abc", "type": "function",
            "function": {"name": "factor_exposure_changes", "arguments": '{"portfolio": "PRT-EU-M001"}'}}
    fake = FakeLlama(chat(None, tool_calls=[call]), chat("Momentum moved most [F1]."))
    gw = llama_gateway(make_gateway, fake, LOCAL_PLAN_MODE="model")
    token, claims = gw.session(question=question)
    assert gw.open(token, claims, question=question).status_code == 201
    step = gw.step(token, claims).json()
    assert step["kind"] == "tool_requests"
    assert step["tool_requests"] == [{"request_id": "call_abc", "operation": "factor_exposure_changes",
                                      "parameters": {"portfolio": "PRT-EU-M001"}}]
    first = fake.requests[0]
    assert first["tool_choice"] == "auto"
    names = {tool["function"]["name"] for tool in first["tools"]}
    assert "factor_exposure_changes" in names and all(tool["type"] == "function" for tool in first["tools"])
    envelope = gw.tokens.envelope(claims, statements=STATEMENTS[:1])
    assert gw.hand_back(token, claims, [item(envelope, "call_abc")]).status_code == 200
    final = gw.step(token, claims).json()
    assert final["kind"] == "final" and final["step_no"] == 2
    messages = fake.requests[1]["messages"]
    assert [m["role"] for m in messages] == ["system", "user", "assistant", "tool"]
    assert messages[2]["tool_calls"][0]["id"] == "call_abc" and messages[2]["content"] is None
    assert json.loads(messages[2]["tool_calls"][0]["function"]["arguments"]) == {"portfolio": "PRT-EU-M001"}
    assert messages[3]["tool_call_id"] == "call_abc" and STATEMENTS[0] in messages[3]["content"]


def test_model_mode_arguments_that_are_not_json_are_repaired_once(make_gateway):
    question = "Which factor exposures moved most this week in portfolio PRT-EU-M001?"
    bad = {"id": "call_1", "type": "function", "function": {"name": "factor_exposure_changes", "arguments": "{oops"}}
    fake = FakeLlama(chat(None, tool_calls=[bad]))
    gw = llama_gateway(make_gateway, fake, LOCAL_PLAN_MODE="model")
    token, claims = gw.session(question=question)
    gw.open(token, claims, question=question)
    assert error_code(gw.step(token, claims)) == "model_output_invalid"
    repair = fake.requests[1]["messages"]
    assert repair[-1] == {"role": "tool", "tool_call_id": "call_1", "content": repair[-1]["content"]}
    assert "could not be used" in repair[-1]["content"]


# ------------------------------------------------------------------ the translation, as pure functions


def test_chat_messages_of_a_history_turn_and_text_blocks():
    request = {"system": "S", "messages": [
        {"role": "user", "content": [{"type": "text", "text": "Q1"}, {"type": "text", "text": "{\"facts\":[]}"}]},
        {"role": "assistant", "content": [{"type": "text", "text": "A1"}]},
        {"role": "user", "content": [{"type": "text", "text": "Q2"}]},
    ]}
    assert chat_messages(request) == [
        {"role": "system", "content": "S"},
        {"role": "user", "content": "Q1\n\n{\"facts\":[]}"},
        {"role": "assistant", "content": "A1"},
        {"role": "user", "content": "Q2"},
    ]


def test_chat_request_of_model_mode_offers_the_tools_in_the_chat_shape():
    request = {"system": "S", "messages": [{"role": "user", "content": [{"type": "text", "text": "Q"}]}],
               "tools": [{"name": "op", "description": "D", "inputSchema": {"type": "object", "properties": {}}}]}
    body = chat_request(request, max_tokens=99)
    assert body["tools"] == [{"type": "function", "function": {"name": "op", "description": "D",
                                                               "parameters": {"type": "object", "properties": {}}}}]
    assert body["max_tokens"] == 99 and body["chat_template_kwargs"] == {"enable_thinking": False}
    assert body["temperature"] == llama.SAMPLING["temperature"] and body["seed"] == llama.SAMPLING["seed"]


def test_read_answer_kinds():
    final = read_answer(chat("A [F1]."), step_no=1)
    assert (final.kind, final.stop_reason, final.text, final.model) == ("final", "end_turn", "A [F1].", "Qwen3-4B-Q4_K_M")
    cut = read_answer(chat("A", finish="length"), step_no=1)
    assert (cut.kind, cut.stop_reason, cut.text) == ("cut_off", "max_tokens", None)
    no_id = {"type": "function", "function": {"name": "op", "arguments": {"a": "b"}}}
    tools = read_answer(chat("", tool_calls=[no_id]), step_no=3)
    assert tools.kind == "tool_requests" and tools.tool_calls == [{"id": "toolu_local_03_01", "name": "op",
                                                                   "input": {"a": "b"}}]
    assert tools.blocks == [{"type": "tool_use", "id": "toolu_local_03_01", "name": "op", "input": {"a": "b"}}]
    empty = read_answer(chat(None), step_no=1)
    assert empty.kind == "final" and empty.text is None


# ------------------------------------------------------------------ 6.7 /readyz


@pytest.mark.parametrize("health,ready", [(200, True), (503, False)])
def test_readyz_local_route_follows_the_servers_health(make_gateway, health, ready):
    gw = llama_gateway(make_gateway, FakeLlama(health=health))
    assert gw.client.get("/readyz").json()["checks"]["local_route"] is ready


def test_main_builds_the_llama_backend_with_the_settings(make_gateway):
    gw = make_gateway(LOCAL_ROUTE="llama", LOCAL_MAX_TOKENS="300", LOCAL_TIMEOUT_SECONDS="120")
    backend = gw.rt.backends["local"]
    assert isinstance(backend, LlamaBackend)
    assert (backend.base_url, backend.max_tokens, backend.timeout_seconds) == (LLAMA_URL, 300, 120.0)
    assert isinstance(make_gateway(LOCAL_ROUTE="stub").rt.backends["local"], llama.StubBackend)


# ------------------------------------------------------------------ the real model (L3/L4)


@IN_THE_STACK
def test_llm_32_the_slice_question_with_the_real_local_model():
    response = httpx.get(LLAMA_URL + "/health", timeout=5)
    assert response.status_code == 200
