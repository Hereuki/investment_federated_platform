"""The runtime behaving well: ART-01 to ART-11 of docs/test-plans/agent-runtime.md and cases 1
to 11 of api/agent-runtime.md, section 10 (level L1, strict stand-ins on the loopback)."""

from __future__ import annotations

import json
import os
import threading
import time

import pytest

from conftest import SLICE_QUESTION

OK_FIELDS = {"run_id", "operation", "surface", "outcome", "error_code", "fact_count", "envelope_id"}


def names(events):
    return [(name, data.get("stage") or data.get("outcome") or data.get("code")) for name, data in events]


def done(events):
    assert events[-1][0] == "done", events
    return events[-1][1]


def tool_requests(*operations):
    return {"kind": "tool_requests", "tool_requests": [
        {"request_id": f"toolu_{n:02d}", "operation": op, "parameters": params}
        for n, (op, params) in enumerate(operations, start=1)]}


FINAL = {"kind": "final"}


# ------------------------------------------------------------------ ART-01, case 2 (REST part)


def test_art01_model_mode_calls_the_requested_operation_and_hands_back_the_envelope_unchanged(world):
    claims, events, _ = world.run(plan_mode="model", script=[
        tool_requests(("factor_exposure_changes", {"portfolio": "PRT-EU-M001"})), FINAL])
    assert names(events) == [("status", "started"), ("status", "calling_model"), ("status", "calling_operation"),
                             ("tool", "ok"), ("status", "handing_back"), ("status", "calling_model"),
                             ("done", "final")]
    tool = events[3][1]
    assert set(tool) == OK_FIELDS and tool["operation"] == "factor_exposure_changes" and tool["fact_count"] == 8
    assert tool["surface"] == "rest" and tool["error_code"] is None
    assert done(events) == {"run_id": claims["run"], "outcome": "final", "steps": 2, "operations": 1}
    assert world.query.calls == [{"surface": "rest", "operation": "factor_exposure_changes",
                                  "parameters": {"portfolio": "PRT-EU-M001"}}]
    # The gateway received only "next step" calls ({} exactly) and the envelope, unchanged.
    bodies = world.gateway.bodies()
    assert bodies == [{}, {"results": [{"request_id": "toolu_01", "envelope": world.query.returned[0],
                                        "error_code": None}]}, {}]
    assert tool["envelope_id"] == world.query.returned[0]["body"]["envelope_id"]


# ------------------------------------------------------------------ ART-02, case 1


def test_art02_guided_slice_question_picks_factor_exposure_changes_with_the_portfolio(world):
    claims, events, text = world.run()
    assert names(events) == [("status", "started"), ("status", "planning"), ("status", "calling_operation"),
                             ("tool", "ok"), ("status", "handing_back"), ("status", "writing_answer"),
                             ("done", "final")]
    # One operation, one parameter (the portfolio of the matched test question), no week parameter.
    assert world.query.calls == [{"surface": "rest", "operation": "factor_exposure_changes",
                                  "parameters": {"portfolio": "PRT-EU-M001"}}]
    assert events[3][1]["fact_count"] == 1 * 8
    # All envelopes handed back with request_id null before the one "write the answer" step.
    assert world.gateway.bodies() == [
        {"results": [{"request_id": None, "envelope": world.query.returned[0], "error_code": None}]}, {}]
    assert done(events) == {"run_id": claims["run"], "outcome": "final", "steps": 1, "operations": 1}


@pytest.mark.parametrize("question", [
    "Which factor exposures moved most this week in mandate M-EU-002?",  # risk-slice-m002: another scope
    "Which factor exposures moved most this week in mandate M-US-001?",  # the other cell's question
])
def test_art02_a_question_of_another_scope_or_cell_is_never_matched(world, question):
    claims, events, _ = world.run(question)
    assert all(call["parameters"].get("portfolio") not in ("PRT-EU-M002", "PRT-US-M001", "PRT-EU-M001")
               for call in world.query.calls)
    assert done(events)["outcome"] == "final"


# ------------------------------------------------------------------ ART-03


def test_art03_a_question_matching_no_template_calls_nothing(world):
    claims, events, _ = world.run("What will the weather be like in Paris tomorrow?")
    assert world.query.calls == []
    assert names(events) == [("status", "started"), ("status", "planning"), ("status", "writing_answer"),
                             ("done", "final")]
    # One step only: the gateway writes "nothing was found" from no envelope at all.
    assert world.gateway.bodies() == [{}]
    assert done(events)["operations"] == 0


def test_art03_a_matching_question_without_an_identifier_guesses_no_parameter(world):
    # Shares the words of factor_exposure_changes but names no portfolio id: nothing is
    # called with a guessed portfolio. The name may be looked up (semantic_search) only.
    claims, events, _ = world.run("Which factor exposures moved most this week in our flagship mandate?")
    assert [call["operation"] for call in world.query.calls] in ([], ["semantic_search"])
    assert done(events)["outcome"] == "final"


# ------------------------------------------------------------------ ART-04


def test_art04_a_tool_outside_the_contract_is_never_called(world):
    claims, events, _ = world.run(plan_mode="model", script=[
        tool_requests(("issuer_profile", {"issuer": "ISS-GL-0001"})), FINAL])
    assert world.query.calls == []
    assert ("error", "agent_error") in names(events)
    assert done(events)["outcome"] == "failed"
    assert world.gateway.bodies() == [{}]  # nothing handed back


# ------------------------------------------------------------------ ART-05, case 7


def test_art05_a_refusal_of_the_query_api_is_handed_back_with_its_reason(world):
    world.query.refuse["factor_exposure_changes"] = (409, "build_too_stale")
    claims, events, _ = world.run()
    tool = [data for name, data in events if name == "tool"][0]
    assert tool == {"run_id": claims["run"], "operation": "factor_exposure_changes", "surface": "rest",
                    "outcome": "refused", "error_code": "build_too_stale", "fact_count": None, "envelope_id": None}
    assert world.gateway.bodies()[0] == {"results": [{"request_id": None, "envelope": None,
                                                      "error_code": "build_too_stale"}]}
    assert world.gateway.runs[claims["run"]]["errors"] == ["build_too_stale"]
    assert done(events)["outcome"] == "final"  # the run goes on; the gateway's answer names the reason


def test_case7_validation_failed_in_model_mode_is_handed_back_under_its_request_id(world):
    claims, events, _ = world.run(plan_mode="model", script=[
        tool_requests(("factor_exposure_changes", {"portfolio": "PRT-EU-M001", "wall_scope": "eu-m002"})), FINAL])
    assert world.gateway.bodies()[1] == {"results": [{"request_id": "toolu_01", "envelope": None,
                                                      "error_code": "validation_failed"}]}
    assert done(events)["outcome"] == "final"


# ------------------------------------------------------------------ ART-06, case 6


def _start_in_thread(world, token, body):
    out = {}

    def go():
        out["result"] = world.start(token, body)

    thread = threading.Thread(target=go)
    thread.start()
    return thread, out


def _wait(condition, seconds=15.0):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if condition():
            return True
        time.sleep(0.05)
    return False


def test_art06_cancel_a_run_in_progress(world):
    token, claims = world.session()
    world.gateway.open(claims, step_delay=30)
    thread, out = _start_in_thread(world, token, world.body(claims))
    assert _wait(lambda: len(world.gateway.received) >= 2)  # the hand-back, then the step is in flight
    pids = [run.process.pid for run in world.runtime.supervisor.active.values()]
    path = f"/v1/runs/{claims['run']}/cancel"
    response = world.client.post(path, headers=world.headers(path, token))
    assert response.status_code == 200
    assert response.json() == {"run_id": claims["run"], "status": "cancelling"}
    thread.join(20)
    status, events, _ = out["result"]
    assert status == 200 and done(events)["outcome"] == "cancelled"
    received = len(world.gateway.received)
    time.sleep(1)
    assert len(world.gateway.received) == received  # no further call
    for pid in pids:  # the run's process has ended
        assert not os.path.exists(f"/proc/{pid}") or open(f"/proc/{pid}/status").read().find("zombie") >= 0
    again = world.client.post(path, headers=world.headers(path, token))
    assert again.status_code == 404 and again.json()["error"]["code"] == "not_found"


def test_case6_cancel_an_unknown_run_is_404(world):
    token, claims = world.session()
    path = f"/v1/runs/{claims['run']}/cancel"
    response = world.client.post(path, headers=world.headers(path, token))
    assert response.status_code == 404 and response.json()["error"]["code"] == "not_found"


# ------------------------------------------------------------------ ART-07, case 10


def test_art07_two_runs_one_after_the_other_share_nothing(world, tmp_path):
    pids = []
    launch = world.runtime.supervisor.launch

    async def recording(run, start):
        await launch(run, start)
        pids.append(run.process.pid)

    world.runtime.supervisor.launch = recording
    before = set(os.listdir("/tmp"))
    marker = "MARKER" + os.urandom(6).hex()
    claims1, events1, _ = world.run(SLICE_QUESTION + " " + marker)
    claims2, events2, text2 = world.run(SLICE_QUESTION)
    assert done(events1)["outcome"] == done(events2)["outcome"] == "final"
    assert len(pids) == 2 and pids[0] != pids[1]  # each run is its own process
    assert not os.path.exists(f"/proc/{pids[0]}/cmdline") or not open(f"/proc/{pids[0]}/cmdline").read()
    # Nothing of run 1 is held by the server: no run, no token, no question.
    supervisor = world.runtime.supervisor
    assert supervisor.active == {}
    held = repr(vars(supervisor)) + repr(vars(world.runtime))
    assert marker not in held and claims1["sid"] not in held and claims2["sid"] not in held
    # Nothing on disk: no new file in /tmp but pytest's own, none in the team layer.
    assert set(os.listdir("/tmp")) - before <= {os.path.basename(str(tmp_path.parent.parent))}
    for root, _, files in os.walk(world.team_dir):
        for name in files:
            assert marker not in open(os.path.join(root, name), encoding="utf-8").read()
    assert marker not in text2


# ------------------------------------------------------------------ ART-08, ART-09, case 4


def test_art08_no_assertion_is_refused(world):
    token, claims = world.session()
    response = world.client.post("/v1/runs", json=world.body(claims), headers={"Authorization": "Bearer " + token})
    assert response.status_code == 401 and response.json()["error"]["code"] == "assertion_missing"


@pytest.mark.parametrize("caller", ["query-api", "wall-tests", "agent-risk-m001", "llm-gateway"])
def test_art08_an_assertion_of_another_service_is_refused(world, caller):
    token, claims = world.session()
    status, body, _ = world.start(token, world.body(claims), caller=caller)
    assert status == 403 and body["error"]["code"] == "caller_not_allowed"
    assert world.query.calls == [] and world.gateway.received == []


def test_art08_an_assertion_for_another_container_is_refused(world):
    token, claims = world.session()
    status, body, _ = world.start(token, world.body(claims), audience="agent-risk-m002")
    assert status == 401 and body["error"]["code"] == "assertion_wrong_audience"


@pytest.mark.parametrize("kw,status,code", [
    ({"agent": "client", "holder": "agent-risk-m001", "contract": "client"}, 403, "wrong_agent_container"),
    ({"scope": "eu-m002", "holder": "agent-risk-m001"}, 403, "wrong_agent_container"),
    ({"kind": "agent", "holder": "agent-risk-m002", "scope": "eu-m002"}, 403, "session_holder_mismatch"),
    ({"holder": "agent-client-m001"}, 403, "session_holder_mismatch"),
    ({"iat": int(time.time()) - 700}, 401, "session_expired"),
    ({"foreign": True}, 401, "session_invalid"),
])
def test_art09_case4_a_token_for_another_container_is_refused(world, kw, status, code):
    token, claims = world.session(**kw)
    got, body, _ = world.start(token, world.body(claims))
    assert (got, body["error"]["code"]) == (status, code)
    assert world.query.calls == [] and world.gateway.received == []


def test_art09_a_token_of_another_cell_is_refused(world):
    token, claims = world.session()
    import base64
    head, payload, sig = token.split(".")
    raw = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    raw["cell"] = "us"  # the signature no longer holds either: refused before anything else
    forged = head + "." + base64.urlsafe_b64encode(json.dumps(raw).encode()).rstrip(b"=").decode() + "." + sig
    got, body, _ = world.start(forged, world.body(claims))
    assert got in (401, 403) and body["error"]["code"] in ("session_invalid", "wrong_cell")


def test_case4_the_run_id_must_be_the_tokens(world):
    token, claims = world.session()
    body = world.body(claims, run_id="run_" + "0" * 32)
    got, error, _ = world.start(token, body)
    assert (got, error["error"]["code"]) == (422, "validation_failed")


@pytest.mark.parametrize("change", [
    {"question": ""}, {"question": "x" * 2001}, {"plan_mode": "free"}, {"cross_region": "no"},
    {"time_pair": {"mode": "fixed"}}, {"extra": 1}, {"messages": [{"role": "user", "content": "hi"}]},
])
def test_case4_a_start_of_the_wrong_shape_is_422(world, change):
    token, claims = world.session()
    got, error, _ = world.start(token, world.body(claims, **change))
    assert (got, error["error"]["code"]) == (422, "validation_failed")


def test_case4_no_session_token(world):
    token, claims = world.session()
    got, error, _ = world.start(None, world.body(claims))
    assert (got, error["error"]["code"]) == (401, "session_missing")


# ------------------------------------------------------------------ case 5


def test_case5_the_same_run_twice_and_a_third_run_at_once(world):
    token, claims = world.session()
    world.gateway.open(claims)
    status, events, _ = world.start(token, world.body(claims))
    assert status == 200
    status, error, _ = world.start(token, world.body(claims))
    assert (status, error["error"]["code"]) == (409, "run_already_started")

    threads, tokens = [], []
    for _ in range(2):
        token, claims = world.session()
        world.gateway.open(claims, step_delay=30)
        threads.append(_start_in_thread(world, token, world.body(claims)))
        tokens.append((token, claims))
    assert _wait(lambda: len(world.runtime.supervisor.active) == 2)
    token3, claims3 = world.session()
    world.gateway.open(claims3)
    status, error, _ = world.start(token3, world.body(claims3))
    assert (status, error["error"]["code"]) == (429, "agent_busy")
    for token, claims in tokens:
        path = f"/v1/runs/{claims['run']}/cancel"
        assert world.client.post(path, headers=world.headers(path, token)).status_code == 200
    for thread, out in threads:
        thread.join(20)
        assert done(out["result"][1])["outcome"] == "cancelled"
    # A place is free again.
    status, events, _ = world.start(token3, world.body(claims3))
    assert status == 200 and done(events)["outcome"] == "final"


def test_case5_a_consumer_that_stops_reading_at_done_frees_the_place(world):
    """ask-service reads a run's stream up to `done` and closes the connection: the server never
    asks the stream for another item. The place must be free when `done` is handed out, or every
    later run of the container is refused 429 agent_busy (found on the full stack in branch 22)."""
    import asyncio
    import sys

    supervisor = world.runtime.supervisor

    async def go():
        freed = []
        for _ in range(3):  # more runs than places, one after the other
            run = supervisor.reserve("run_" + os.urandom(16).hex(), "ses_" + os.urandom(16).hex(), os.urandom(16).hex())
            line = json.dumps({"event": "done", "data": {"run_id": run.run_id, "outcome": "final", "steps": 1,
                                                         "operations": 0}, "steps": 1, "operations": 0})
            run.process = await asyncio.create_subprocess_exec(sys.executable, "-c", f"print({line!r})",
                                                               stdout=asyncio.subprocess.PIPE)
            stream = supervisor.stream(run)
            async for item in stream:
                if "event: done" in item:
                    break  # stop at done; the generator is neither resumed nor closed
            freed.append(run.run_id not in supervisor.active and run.finished)
        return freed

    assert asyncio.run(go()) == [True, True, True]
    assert supervisor.active == {}


# ------------------------------------------------------------------ ART-10, case 3


def _model_script():
    return [tool_requests(("factor_exposure_changes", {"portfolio": "PRT-EU-M001"}),
                          ("holding_totals", {})), FINAL]


def test_art10_case3_rest_and_mcp_call_the_same_operations_with_the_same_parameters(make_world):
    rest = make_world(surface="rest")
    _, events_rest, _ = rest.run(plan_mode="model", script=_model_script())
    mcp = make_world(surface="mcp")
    _, events_mcp, _ = mcp.run(plan_mode="model", script=_model_script())
    assert done(events_rest)["outcome"] == done(events_mcp)["outcome"] == "final"
    strip = [{key: call[key] for key in ("operation", "parameters")} for call in rest.query.calls]
    assert strip == [{key: call[key] for key in ("operation", "parameters")} for call in mcp.query.calls]
    assert [call["surface"] for call in mcp.query.calls] == ["mcp", "mcp"]
    assert [data["surface"] for name, data in events_mcp if name == "tool"] == ["mcp", "mcp"]
    # Case 3: the same envelope body apart from the fields the parity rule names.
    # (Two runs, so the session and run ids differ too.)
    parity = ("envelope_id", "issued_at", "audit_ref", "facts", "operation", "session_id", "run_id")
    for one, two in zip(rest.query.returned, mcp.query.returned):
        assert {k: v for k, v in one["body"].items() if k not in parity} == \
               {k: v for k, v in two["body"].items() if k not in parity}
        assert [dict(f, fact_id=None) for f in one["body"]["facts"]] == \
               [dict(f, fact_id=None) for f in two["body"]["facts"]]
        assert dict(one["body"]["operation"], surface=None) == dict(two["body"]["operation"], surface=None)
    # Both hand back what they got, unchanged.
    assert mcp.gateway.runs[next(iter(mcp.gateway.runs))]["accepted"] == mcp.query.returned


def test_art10_mcp_refusal_inside_tools_call_is_handed_back_as_its_code(make_world):
    mcp = make_world(surface="mcp")
    mcp.query.refuse["factor_exposure_changes"] = (409, "build_too_stale")
    _, events, _ = mcp.run(plan_mode="guided")
    tool = [data for name, data in events if name == "tool"][0]
    assert (tool["outcome"], tool["error_code"]) == ("refused", "build_too_stale")


def test_art10_mcp_credential_refusal_is_handed_back_as_its_code(make_world):
    mcp = make_world(surface="mcp")
    token, claims = mcp.session()
    mcp.gateway.open(claims)
    mcp.query.checks.closed.add(claims["sid"])  # 401 session_closed at the HTTP level
    status, events, _ = mcp.start(token, mcp.body(claims))
    tool = [data for name, data in events if name == "tool"][0]
    assert (tool["outcome"], tool["error_code"]) == ("refused", "session_closed")


# ------------------------------------------------------------------ ART-11


def test_art11_the_runtime_user_cannot_write_outside_the_temporary_folder():
    assert os.getuid() == 10001
    for folder in ("/", "/app", "/app/app", "/usr/local/lib", "/etc"):
        with pytest.raises(OSError):
            with open(os.path.join(folder, "art11-probe"), "w") as handle:
                handle.write("x")


def test_art11_a_run_writes_no_file(world, tmp_path):
    before = {root: set(files) for root, _, files in os.walk("/tmp")}
    claims, events, _ = world.run()
    assert done(events)["outcome"] == "final"
    after = {root: set(files) for root, _, files in os.walk("/tmp")}
    ours = str(tmp_path.parent.parent)
    new = {root: files - before.get(root, set()) for root, files in after.items() if not root.startswith(ours)}
    assert {root: files for root, files in new.items() if files} == {}


# ------------------------------------------------------------------ case 8 and failure behaviour (9)


def test_case8_the_gateway_refuses_no_model_permitted(world):
    claims, events, _ = world.run(step_error=(403, "no_model_permitted"))
    assert ("error", "no_model_permitted") in names(events)
    assert done(events)["outcome"] == "refused"


def test_gateway_unreachable_ends_the_run_failed(make_world):
    world = make_world()
    world.gateway.stop()
    token, claims = world.session()
    status, events, _ = world.start(token, world.body(claims))
    assert ("error", "llm_gateway_unavailable") in names(events)
    assert done(events)["outcome"] == "failed"


def test_query_api_unreachable_is_handed_back_and_the_run_goes_on(make_world):
    world = make_world()
    world.query.stop()
    claims, events, _ = world.run()
    tool = [data for name, data in events if name == "tool"][0]
    assert (tool["outcome"], tool["error_code"]) == ("refused", "query_api_unavailable")
    assert done(events)["outcome"] == "final"


def test_a_session_closed_during_the_run_ends_it(world):
    token, claims = world.session()
    world.gateway.open(claims)
    world.gateway.checks.closed.add(claims["sid"])
    status, events, _ = world.start(token, world.body(claims))
    assert ("error", "session_closed") in names(events)
    assert done(events)["outcome"] == "failed"


def test_the_time_limit_stops_the_run(make_world):
    world = make_world(agent_run_timeout_seconds=5)
    started = time.time()
    claims, events, _ = world.run(step_delay=30)
    assert names(events)[-2:] == [("error", "agent_timeout"), ("done", "failed")]
    assert time.time() - started < 15


def test_the_team_steps_limit_ends_a_model_run(world):
    endless = [tool_requests(("portfolio_overview", {"portfolio": "PRT-EU-M001"}))]
    script = [dict(step, tool_requests=[dict(r, request_id=f"toolu_{i}") for r in step["tool_requests"]])
              for i, step in enumerate(endless * 7)]
    claims, events, _ = world.run(plan_mode="model", script=script)
    assert ("error", "step_limit_reached") in names(events)
    assert done(events) == {"run_id": claims["run"], "outcome": "failed", "steps": 6, "operations": 6}


# ------------------------------------------------------------------ cross region, 413


def test_other_region_is_never_asked_without_a_leg(world):
    claims, events, _ = world.run(plan_mode="model", script=[
        tool_requests(("holding_totals", {}), ("holding_totals__other_region", {})), FINAL])
    assert [call["operation"] for call in world.query.calls] == ["holding_totals"]
    results = world.gateway.bodies()[1]["results"]
    assert results[1] == {"request_id": "toolu_02", "envelope": None, "error_code": "xregion_leg_unknown"}


def test_with_a_leg_guided_adds_the_other_region_form_of_the_total(world):
    question = ("How many holdings does this mandate have in each weight band, and how does the same mandate "
                "type in the other cell compare?")
    claims, events, _ = world.run(question, cross_region=True)
    assert [call["operation"] for call in world.query.calls] == ["holding_totals", "holding_totals__other_region"]
    assert world.gateway.bodies()[0]["results"][1]["envelope"]["body"]["operation"]["name"] == \
        "holding_totals/other-region"


def test_guided_413_hands_back_one_per_call_and_stops_at_the_first_that_does_not_fit(world):
    question = ("How many holdings does this mandate have in each weight band, and how does the same mandate "
                "type in the other cell compare?")
    claims, events, _ = world.run(question, cross_region=True, fit=1)
    run = world.gateway.runs[claims["run"]]
    assert len(run["accepted"]) == 1 and run["hand_backs"] == [1]
    assert done(events)["outcome"] == "final"


def test_model_413_hands_back_transcript_too_large_for_what_does_not_fit(world):
    claims, events, _ = world.run(plan_mode="model", fit=8, script=_model_script())
    run = world.gateway.runs[claims["run"]]
    assert len(run["accepted"]) == 1 and run["errors"] == ["transcript_too_large"]
    assert done(events)["outcome"] == "final"


# ------------------------------------------------------------------ case 9


def _routing_questions():
    with open("/opt/test-data/generated/questions/risk.json", encoding="utf-8") as handle:
        form = json.load(handle)
    out = []
    for entry in form["questions"]:
        if "routing" in entry["use"] and "m001" in entry["scopes"] and "eu" in entry["cells"]:
            out.append(entry["question"].replace("{CELL}", "EU").replace("{cell}", "eu"))
    return sorted(set(out))


@pytest.mark.parametrize("question", _routing_questions())
def test_case9_the_stream_never_holds_answer_text_a_fact_value_or_a_parameter_value(world, question, capfd):
    claims, events, text = world.run(question)
    assert done(events)["outcome"] == "final"
    assert world.query.calls, "a routing question of this scope is answered by an operation"
    forbidden = {question}
    for envelope in world.query.returned:
        for fact in envelope["body"]["facts"]:
            forbidden.add(fact["statement"])
            forbidden.update(str(value) for value in fact["values"].values() if len(str(value)) > 3)
            forbidden.add(fact["subject"]["id"])
    for call in world.query.calls:
        forbidden.update(str(value) for value in call["parameters"].values())
    leaked = [value for value in forbidden if value and value in text]
    assert leaked == []
    # The logs neither (README 4.5): no question, no parameter, no fact.
    logs = capfd.readouterr()
    assert [value for value in forbidden if value and (value in logs.out or value in logs.err)] == []


def test_the_token_s_time_mode_picks_the_routing_entry_written_for_it(world):
    """Branch 39 (generated-layout.md 4.5, api/agent-runtime.md 7): the slice question has a second
    routing entry with time fixed; a run whose session token has a fixed time pair calls that
    entry's operation, a run with the latest time pair the slice's. The token's tp counts, not the
    body's time_pair (which says latest in both runs)."""
    path = f"{world.team_dir}/generated/questions/risk.json"
    document = json.load(open(path, encoding="utf-8"))
    [entry] = [e for e in document["questions"] if e["id"] == "risk-slice"]
    document["questions"].append(dict(entry, id="risk-slice-fixed", time="fixed", use=["routing"],
                                      expect={"operation": "portfolio_overview",
                                              "parameters": {"portfolio": "PRT-{CELL}-M001"}}))
    json.dump(document, open(path, "w", encoding="utf-8"))
    fixed = {"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-01T00:00:00Z"}
    for tp, operation in ((fixed, "portfolio_overview"), (None, "factor_exposure_changes")):
        world.query.calls.clear()
        token, claims = world.session(tp=tp)
        world.gateway.open(claims)
        status, events, _ = world.start(token, world.body(claims))
        assert status == 200 and done(events)["outcome"] == "final", events
        assert [(c["operation"], c["parameters"]) for c in world.query.calls] == [
            (operation, {"portfolio": "PRT-EU-M001"})], world.query.calls


# ------------------------------------------------------------------ branch 56b: the fallback of a guided run (ART-46, ART-47)


def test_art46_a_guided_run_that_chose_nothing_follows_the_gateways_fallback(world):
    """api/agent-runtime.md 7 (branch 56b): nothing chosen, nothing handed back; the one step comes
    back with a tool request (query_plan); the runtime calls it, hands it back under its request id
    and asks for the next step, which answers."""
    plan = {"start": {"class": "Portfolio"}, "limit": 10}
    claims, events, _ = world.run("List all the portfolios please", script=[
        tool_requests(("query_plan", plan)), FINAL])
    assert names(events) == [("status", "started"), ("status", "planning"), ("status", "writing_answer"),
                             ("status", "calling_operation"), ("tool", "ok"), ("status", "handing_back"),
                             ("status", "calling_model"), ("done", "final")]
    assert world.query.calls == [{"surface": "rest", "operation": "query_plan", "parameters": plan}]
    assert world.gateway.bodies() == [{}, {"results": [{"request_id": "toolu_01", "envelope": world.query.returned[0],
                                                        "error_code": None}]}, {}]
    assert done(events)["outcome"] == "final" and done(events)["steps"] == 2


def test_art47_plan_invalid_is_handed_back_with_its_reason(world):
    world.query.refuse["query_plan"] = (422, "plan_invalid")
    world.query.refuse_detail = {"reason": "unknown_property"}
    claims, events, _ = world.run("List all the portfolios please", script=[
        tool_requests(("query_plan", {"start": {"class": "Portfolio"}})), FINAL])
    handed = world.gateway.bodies()[1]["results"][0]
    assert handed["error_code"] == "plan_invalid"
    assert handed.get("error_reason") == "unknown_property"
