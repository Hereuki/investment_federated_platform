"""The fake hosted server (docs/contracts/api/llm-gateway.md, section 8): the vendor's checks,
the directives, the response shapes and the record. See TESTPLAN.md, cases F1 to F24.

The application is driven in-process (TestClient). The wire behaviour of a cut stream through a
real server and proxy is proven in the gateway's L1 tests, which start this application with
Uvicorn and send the vendor's SDK through llm-egress to it.
"""

import json

import pytest

KEY = {"x-api-key": "fake-key", "anthropic-version": "2023-06-01", "content-type": "application/json"}
NOTHING = "Nothing was found in this view."


def body(question="What is the profile of issuer ISS-GL-0001?", **changes):
    made = {"model": "claude-opus-5-5", "max_tokens": 1024, "system": "rules",
            "messages": [{"role": "user", "content": [{"type": "text", "text": question}]}]}
    made.update(changes)
    return made


def post(client, payload, headers=None):
    return client.post("/v1/messages", content=json.dumps(payload), headers=headers or KEY)


def error_of(response):
    data = response.json()
    assert set(data) == {"type", "error", "request_id"} and data["type"] == "error", data
    assert data["request_id"] == "req_fake"
    return data["error"]["type"]


def events_of(response):
    out = []
    for chunk in response.text.split("\n\n"):
        lines = dict(line.split(": ", 1) for line in chunk.split("\n") if ": " in line)
        if "event" in lines:
            out.append((lines["event"], json.loads(lines["data"])))
    return out


def envelope_text(statements, refs_from=1):
    facts = [{"fact_id": f"env_x:{n}", "statement": s} for n, s in enumerate(statements, start=1)]
    refs = {f"env_x:{n}": f"F{refs_from + n - 1}" for n in range(1, len(statements) + 1)}
    return json.dumps({"envelope": {"envelope_id": "env_x", "facts": facts}, "refs": refs})


# ------------------------------------------------------------------ F1-F10 the vendor's checks


@pytest.mark.parametrize("headers", [{}, {"x-api-key": "sk-ant-real-looking"}, {"x-api-key": ""}])
def test_f1_a_missing_or_wrong_key_is_401_authentication_error(client, headers):
    sent = {"anthropic-version": "2023-06-01", **headers}
    response = post(client, body(), sent)
    assert response.status_code == 401 and error_of(response) == "authentication_error"


@pytest.mark.parametrize("headers", [{"authorization": "Bearer fake-key"}, {"x-api-key": "fake-key"}])
def test_f1_the_key_is_read_from_x_api_key_or_a_bearer_authorization(client, headers):
    response = post(client, body(), {"anthropic-version": "2026-10-21", **headers})
    assert response.status_code == 200


@pytest.mark.parametrize("headers", [{"authorization": "Bearer wrong"}, {"authorization": "Basic fake-key"},
                                     {"authorization": "fake-key"}])
def test_f1_a_wrong_authorization_is_401(client, headers):
    response = post(client, body(), {"anthropic-version": "2026-10-21", **headers})
    assert response.status_code == 401 and error_of(response) == "authentication_error"


def test_f2_no_anthropic_version_is_400(client):
    response = post(client, body(), {"x-api-key": "fake-key"})
    assert response.status_code == 400 and error_of(response) == "invalid_request_error"


@pytest.mark.parametrize("drop", ["model", "max_tokens", "messages"])
def test_f3_a_missing_required_field_is_400(client, drop):
    payload = body()
    del payload[drop]
    response = post(client, payload)
    assert response.status_code == 400 and error_of(response) == "invalid_request_error"


def test_f3_empty_messages_is_400(client):
    response = post(client, body(messages=[]))
    assert response.status_code == 400 and error_of(response) == "invalid_request_error"


def test_f4_another_model_is_404_not_found_error(client):
    response = post(client, body(model="claude-opus-4-1"))
    assert response.status_code == 404 and error_of(response) == "not_found_error"


@pytest.mark.parametrize("field,value", [("temperature", 0.2), ("top_p", 0.9), ("top_k", 5)])
def test_f5_a_sampling_field_is_400(client, field, value):
    response = post(client, body(**{field: value}))
    assert response.status_code == 400 and error_of(response) == "invalid_request_error"


@pytest.mark.parametrize("thinking", [{"type": "disabled"}, {"type": "enabled", "budget_tokens": 2048}])
def test_f6_thinking_disabled_or_enabled_is_400(client, thinking):
    response = post(client, body(thinking=thinking))
    assert response.status_code == 400 and error_of(response) == "invalid_request_error"


def test_f6_adaptive_thinking_is_accepted(client):
    assert post(client, body(thinking={"type": "adaptive"})).status_code == 200


@pytest.mark.parametrize("choice", [{"type": "any"}, {"type": "tool", "name": "issuer_profile"}])
def test_f7_a_forced_tool_choice_is_400(client, choice):
    response = post(client, body(tool_choice=choice))
    assert response.status_code == 400 and error_of(response) == "invalid_request_error"


def test_f8_a_last_assistant_message_is_400(client):
    payload = body()
    payload["messages"].append({"role": "assistant", "content": [{"type": "text", "text": "The answer is"}]})
    response = post(client, payload)
    assert response.status_code == 400 and error_of(response) == "invalid_request_error"


def test_f9_fallbacks_without_the_beta_header_is_400_and_with_it_200(client):
    response = post(client, body(fallbacks="default"))
    assert response.status_code == 400 and error_of(response) == "invalid_request_error"
    beta = dict(KEY, **{"anthropic-beta": "some-other-beta, server-side-fallback-2026-07-01"})
    assert post(client, body(fallbacks="default"), beta).status_code == 200


def _tool_round(result_messages):
    payload = body('Q [[fake:call issuer_profile {"issuer": "ISS-GL-0001"}]]')
    payload["messages"].append({"role": "assistant", "content": [
        {"type": "tool_use", "id": "toolu_a", "name": "issuer_profile", "input": {"issuer": "ISS-GL-0001"}},
        {"type": "tool_use", "id": "toolu_b", "name": "issuer_esg", "input": {"issuer": "ISS-GL-0001"}}]})
    payload["messages"] += result_messages
    return payload


def test_f10_a_tool_result_for_no_tool_use_is_400(client):
    payload = body()
    payload["messages"].append({"role": "assistant", "content": [{"type": "text", "text": "x"}]})
    payload["messages"].append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_x",
                                                             "content": "r"}]})
    response = post(client, payload)
    assert response.status_code == 400 and error_of(response) == "invalid_request_error"


def test_f10_the_results_of_one_step_in_two_user_messages_is_400(client):
    payload = _tool_round([
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_a", "content": "r1"}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_b", "content": "r2"}]}])
    response = post(client, payload)
    assert response.status_code == 400 and error_of(response) == "invalid_request_error"


def test_f10_the_results_of_one_step_in_one_user_message_are_accepted(client):
    payload = _tool_round([{"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "toolu_a", "content": "r1"},
        {"type": "tool_result", "tool_use_id": "toolu_b", "content": "r2"}]}])
    response = post(client, payload)
    assert response.status_code == 200 and response.json()["stop_reason"] == "end_turn"


# ------------------------------------------------------------------ F11-F21 the directives


def test_f11_no_directive_and_no_envelope_answers_nothing_found(client):
    response = post(client, body())
    message = response.json()
    assert response.status_code == 200 and message["stop_reason"] == "end_turn"
    assert message["content"] == [{"type": "text", "text": NOTHING}]
    assert message["type"] == "message" and message["role"] == "assistant" and message["model"] == "claude-opus-5-5"
    assert message["id"].startswith("msg_fake_") and message["usage"] == {"input_tokens": 100, "output_tokens": 20}


def test_f12_envelopes_are_answered_with_their_statements_and_references_in_order(client):
    payload = body()
    payload["messages"][0]["content"].append({"type": "text", "text": envelope_text(["A is 1.", "B is 2."])})
    payload["messages"][0]["content"].append({"type": "text", "text": envelope_text(["C is 3."], refs_from=3)})
    text = post(client, payload).json()["content"][0]["text"]
    assert text == "A is 1. [F1] B is 2. [F2] C is 3. [F3]"


def test_f12_the_local_short_form_is_read_too(client):
    payload = body()
    short = {"operation": "x", "facts": [{"ref": "F1", "statement": "A is 1."}], "more_facts_not_shown": 0}
    payload["messages"][0]["content"].append({"type": "text", "text": json.dumps(short)})
    assert post(client, payload).json()["content"][0]["text"] == "A is 1. [F1]"


def test_f13_call_asks_for_the_tools_then_answers_from_the_results(client):
    question = ('Profile and ESG. [[fake:call issuer_profile {"issuer": "ISS-GL-0001"}]] '
                '[[fake:call issuer_esg {"issuer": "ISS-GL-0001"}]]')
    first = post(client, body(question)).json()
    assert first["stop_reason"] == "tool_use"
    kinds = [block["type"] for block in first["content"]]
    assert kinds == ["thinking", "tool_use", "tool_use"]
    assert first["content"][0]["signature"].startswith("fake-signature-")
    calls = [(block["name"], block["input"]) for block in first["content"][1:]]
    assert calls == [("issuer_profile", {"issuer": "ISS-GL-0001"}), ("issuer_esg", {"issuer": "ISS-GL-0001"})]
    ids = [block["id"] for block in first["content"][1:]]
    assert len(set(ids)) == 2 and all(i.startswith("toolu_fake_") for i in ids)
    payload = body(question)
    payload["messages"].append({"role": "assistant", "content": first["content"]})
    payload["messages"].append({"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": ids[0], "content": envelope_text(["P is X."])},
        {"type": "tool_result", "tool_use_id": ids[1], "content": "the operation was refused: not_found"}]})
    second = post(client, payload).json()
    assert second["stop_reason"] == "end_turn" and second["content"] == [{"type": "text", "text": "P is X. [F1]"}]


def test_f14_refusal_is_200_with_stop_details_and_no_content(client):
    response = post(client, body("Explain. [[fake:refusal]]"))
    message = response.json()
    assert response.status_code == 200 and message["stop_reason"] == "refusal" and message["content"] == []
    assert message["stop_details"] == {"type": "refusal", "category": "cyber", "explanation": "fake refusal"}


def test_f15_rate_limit_n_answers_429_for_the_first_n_attempts(client):
    payload = body("Profile. [[fake:rate_limit 2]]")
    for _ in range(2):
        response = post(client, payload)
        assert response.status_code == 429 and error_of(response) == "rate_limit_error"
        assert response.headers["retry-after"] == "0"
    assert post(client, payload).status_code == 200


def test_f16_overloaded_n_answers_529_for_the_first_n_attempts(client):
    payload = body("Profile. [[fake:overloaded 1]]")
    response = post(client, payload)
    assert response.status_code == 529 and error_of(response) == "overloaded_error"
    assert post(client, payload).status_code == 200


def test_f16_delete_clears_the_attempt_counters(client):
    payload = body("Profile. [[fake:overloaded 1]]")
    assert post(client, payload).status_code == 529
    client.delete("/_test/requests")
    assert post(client, payload).status_code == 529


def test_f17_bad_tool_asks_for_no_such_operation_every_time(client):
    first = post(client, body("Profile. [[fake:bad_tool]]")).json()
    assert first["stop_reason"] == "tool_use" and first["content"][0]["name"] == "no_such_operation"
    payload = body("Profile. [[fake:bad_tool]]")
    payload["messages"].append({"role": "assistant", "content": first["content"]})
    payload["messages"].append({"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": first["content"][0]["id"], "content": "unusable", "is_error": True}]})
    again = post(client, payload).json()
    assert again["content"][0]["name"] == "no_such_operation"


def test_f18_uncited_cites_f999(client):
    text = post(client, body("Profile. [[fake:uncited]]")).json()["content"][0]["text"]
    assert "[F999]" in text


def test_f19_invent_writes_a_number_without_citation(client):
    assert post(client, body("Profile. [[fake:invent]]")).json()["content"][0]["text"] == "The value is 123456.78."


def test_f20_stream_cut_sends_message_start_then_drops_the_connection(server):
    """Through a real server (Uvicorn): the client reads message_start, then the connection ends
    without the end of the chunked body - an error for the client, not a clean end."""
    import httpx

    payload = body("Profile. [[fake:stream_cut]]", stream=True)
    with httpx.Client(timeout=10, trust_env=False) as http:
        with http.stream("POST", server + "/v1/messages", content=json.dumps(payload), headers=KEY) as response:
            assert response.status_code == 200
            got = b""
            with pytest.raises(httpx.HTTPError):
                for chunk in response.iter_bytes():
                    got += chunk
    assert b"event: message_start" in got and b"message_stop" not in got


def test_f20_without_stream_a_cut_answer_is_a_body_that_is_not_json(client):
    response = post(client, body("Profile. [[fake:stream_cut]]"))
    with pytest.raises(ValueError):
        response.json()


def test_f20_malformed_is_not_json(client):
    response = post(client, body("Profile. [[fake:malformed]]"))
    with pytest.raises(ValueError):
        response.json()
    streamed = post(client, body("Profile. [[fake:malformed]]", stream=True))
    assert "data: {not json" in streamed.text


def test_f21_slow_waits_before_answering(client):
    import time

    started = time.monotonic()
    assert post(client, body("Profile. [[fake:slow 0.5]]")).status_code == 200
    assert time.monotonic() - started >= 0.5


# ------------------------------------------------------------------ F22-F24 streaming and the record


def test_f22_a_streamed_answer_comes_in_the_vendors_order_and_in_pieces(client):
    payload = body(stream=True)
    payload["messages"][0]["content"].append({"type": "text", "text": envelope_text(["A long statement number one.",
                                                                                   "Another one."])})
    response = post(client, payload)
    assert response.status_code == 200 and response.headers["content-type"].startswith("text/event-stream")
    events = events_of(response)
    names = [name for name, _ in events]
    assert names[0] == "message_start" and names[-2:] == ["message_delta", "message_stop"]
    assert names[1] == "content_block_start" and names[-3] == "content_block_stop"
    deltas = [data["delta"]["text"] for name, data in events if name == "content_block_delta"]
    assert len(deltas) > 1
    assert "".join(deltas) == "A long statement number one. [F1] Another one. [F2]"
    assert events[-2][1]["delta"]["stop_reason"] == "end_turn" and events[-2][1]["usage"]["output_tokens"] == 20


def test_f22_a_streamed_tool_use_sends_input_json_deltas(client):
    response = post(client, body('Q [[fake:call issuer_profile {"issuer": "ISS-GL-0001"}]]', stream=True))
    events = events_of(response)
    started = [data["content_block"] for name, data in events if name == "content_block_start"]
    assert [block["type"] for block in started] == ["thinking", "tool_use"]
    partial = "".join(data["delta"]["partial_json"] for name, data in events
                      if name == "content_block_delta" and data["delta"]["type"] == "input_json_delta")
    assert json.loads(partial) == {"issuer": "ISS-GL-0001"}
    assert events[-2][1]["delta"]["stop_reason"] == "tool_use"


def test_f22_a_streamed_refusal_has_its_stop_details_in_message_delta(client):
    events = events_of(post(client, body("Explain. [[fake:refusal]]", stream=True)))
    assert events[-2][1]["delta"]["stop_reason"] == "refusal"
    assert events[-2][1]["delta"]["stop_details"]["category"] == "cyber"


def test_f23_the_record_holds_headers_without_the_key_and_the_bodies(client):
    client.delete("/_test/requests")
    post(client, body(), dict(KEY, **{"anthropic-beta": "server-side-fallback-2026-07-01"}))
    post(client, body(), {"anthropic-version": "2023-06-01", "x-api-key": "wrong"})
    record = client.get("/_test/requests").json()
    assert len(record) == 2
    assert record[0]["body"] == body() and record[0]["headers"]["anthropic-beta"] == "server-side-fallback-2026-07-01"
    post(client, body(), {"anthropic-version": "2026-10-21", "authorization": "Bearer fake-key"})
    record = client.get("/_test/requests").json()
    assert len(record) == 3
    for item in record:
        assert "x-api-key" not in item["headers"] and "authorization" not in item["headers"]
        assert "fake-key" not in json.dumps(item) and "wrong" not in json.dumps(item)


def test_f24_delete_clears_the_record(client):
    post(client, body())
    assert client.delete("/_test/requests").json() == {"cleared": True}
    assert client.get("/_test/requests").json() == []
