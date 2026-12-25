"""The routing rule through the real policy engine (api/llm-gateway.md, 5.3 and 6.1).

Test plan: LLM-10 to LLM-17; contract cases 5, 6, 7, 19.

The gateway under test is the EU cell's. The US cell runs the same image with
CELL_SYNTHETIC_DEMO=true; LLM-13 and LLM-14 are run here by giving the EU gateway that
setting, which exercises the same code and the same rule (the rule reads the setting, not
the cell name). A run of the real US cell is deferred (README, "Not yet").
"""

from __future__ import annotations

import pytest

from app.backends import Backend, ModelOutput
from conftest import error_code

PUBLIC = {"scope": "eu-public", "agent": "research", "question": "What is the profile of issuer ISS-GL-0001?"}
GLOBAL_BUILD = {"build_id": "b_" + "2" * 32, "synthetic": True, "resident": False}
RESIDENT_BUILD = {"build_id": "b_" + "3" * 32, "synthetic": True, "resident": True}
REAL_DATA_BUILD = {"build_id": "b_" + "4" * 32, "synthetic": False, "resident": True}


class Recorder(Backend):
    """A hosted backend that records what reaches it (it stands for llm-egress here)."""

    name = "anthropic"

    def __init__(self, ask_tool: tuple[str, dict] | None = None):
        self.calls: list[dict] = []
        self.ask_tool = ask_tool

    async def call(self, run, request):
        self.calls.append(request)
        if self.ask_tool and not run.rounds:
            name, params = self.ask_tool
            block = {"type": "tool_use", "id": "toolu_h1", "name": name, "input": params}
            return ModelOutput("tool_requests", "tool_use", "claude-opus-5-5", [block],
                               tool_calls=[{"id": "toolu_h1", "name": name, "input": params}])
        return ModelOutput("final", "end_turn", "claude-opus-5-5", [{"type": "text", "text": "Done."}], text="Done.")


def open_run(gw, *, build, accept=("local", "hosted"), **session):
    token, claims = gw.session(**session)
    question = session.get("question", "Which factor exposures moved most this week in mandate M-EU-001?")
    return token, claims, gw.open(token, claims, question=question, build=build, accept=accept)


# ------------------------------------------------------------------ case 5: the routing table


@pytest.mark.parametrize("case,key,demo,session,build,route", [
    ("public scope with key", "k", "false", PUBLIC, GLOBAL_BUILD, "hosted"),
    ("public scope without key", None, "false", PUBLIC, GLOBAL_BUILD, "local"),
    ("walled EU with key", "k", "false", {}, RESIDENT_BUILD, "local"),
    ("walled, synthetic demo cell, with key", "k", "true", {}, RESIDENT_BUILD, "hosted"),
    ("resident data in a public scope", "k", "false", PUBLIC, RESIDENT_BUILD, "local"),
])
def test_case_5_routing_table(make_gateway, case, key, demo, session, build, route):
    changes = {"CELL_SYNTHETIC_DEMO": demo}
    if key:
        changes["ANTHROPIC_API_KEY"] = key
    gw = make_gateway(backends={"hosted": Recorder()}, **changes)
    _, _, response = open_run(gw, build=build, **session)
    assert response.status_code == 201, response.json()
    assert response.json()["route"] == route, case


# ------------------------------------------------------------------ LLM-10 to LLM-14


def test_llm_10_mandate_session_in_the_eu_cell_with_hosted_on_goes_local_only(make_gateway):
    hosted = Recorder()
    gw = make_gateway(ANTHROPIC_API_KEY="k", backends={"hosted": hosted})
    token, claims, response = open_run(gw, build=RESIDENT_BUILD)
    body = response.json()
    assert (body["route"], body["permitted"], body["rule"]) == ("local", ["local"], "walled-or-resident")
    # Even data stamped GLOBAL does not open the hosted route for a walled session in the EU cell.
    token2, claims2, response2 = open_run(gw, build=GLOBAL_BUILD)
    assert response2.json()["permitted"] == ["local"]
    gw.hand_back(token, claims, [{"request_id": None, "envelope": gw.tokens.envelope(claims), "error_code": None}])
    assert gw.step(token, claims).json()["kind"] == "final"
    assert hosted.calls == []  # the hosted route was not contacted
    assert gw.audit.of_type("model.call.opened")[0]["fields"]["route"] == "local"


def test_llm_11_no_wall_and_global_rows_only_permits_hosted(make_gateway):
    gw = make_gateway(ANTHROPIC_API_KEY="k", backends={"hosted": Recorder()})
    _, _, response = open_run(gw, build=GLOBAL_BUILD, **PUBLIC)
    body = response.json()
    assert body["permitted"] == ["local", "hosted"] and body["route"] == "hosted" and body["rule"] == "public-global"
    assert (body["backend"], body["model"], body["location"], body["plan_mode"]) == \
        ("anthropic", "claude-opus-5-5", "outside", "model")


def test_llm_12_no_wall_but_resident_rows_is_local_only(make_gateway):
    gw = make_gateway(ANTHROPIC_API_KEY="k", backends={"hosted": Recorder()})
    _, _, response = open_run(gw, build=RESIDENT_BUILD, **PUBLIC)
    assert response.json()["permitted"] == ["local"] and response.json()["route"] == "local"
    # A resident envelope in the history counts as much as the build stamp.
    token, claims = gw.session(**{k: v for k, v in PUBLIC.items()})
    turn_claims = dict(claims, sid="ses_" + "1" * 32, run="run_" + "1" * 32)
    history = [{"seq": 1, "question": "Earlier?", "answer": "Earlier.",
                "envelopes": [gw.tokens.envelope(turn_claims, resident=True)]}]
    response = gw.open(token, claims, question=PUBLIC["question"], build=GLOBAL_BUILD, history=history)
    assert response.json()["permitted"] == ["local"]


def test_llm_13_allowance_on_walled_session_synthetic_stamps_permit_hosted(make_gateway):
    gw = make_gateway(ANTHROPIC_API_KEY="k", CELL_SYNTHETIC_DEMO="true", backends={"hosted": Recorder()})
    _, _, response = open_run(gw, build=RESIDENT_BUILD)
    body = response.json()
    assert body["permitted"] == ["local", "hosted"] and body["rule"] == "walled-or-resident-synthetic-demo"
    assert gw.audit.of_type("run.opened")[0]["fields"]["cell_synthetic_demo"] is True


def test_llm_14_allowance_on_but_stamp_not_synthetic_is_local_only(make_gateway):
    hosted = Recorder(ask_tool=("catalog_lookup", {"kind": "quality"}))
    gw = make_gateway(ANTHROPIC_API_KEY="k", CELL_SYNTHETIC_DEMO="true", backends={"hosted": hosted})
    _, _, response = open_run(gw, build=REAL_DATA_BUILD)
    assert response.json()["permitted"] == ["local"]  # the cell setting alone is not enough
    # Stamp absent: an envelope without "synthetic: true" withdraws the hosted route at the next step.
    token, claims, response = open_run(gw, build=RESIDENT_BUILD)
    assert response.json()["route"] == "hosted"
    request_id = gw.step(token, claims).json()["tool_requests"][0]["request_id"]
    envelope = gw.tokens.envelope(claims, operation="catalog_lookup", synthetic=False)
    assert gw.hand_back(token, claims, [{"request_id": request_id, "envelope": envelope, "error_code": None}]) \
        .status_code == 200
    calls = len(hosted.calls)
    refused = gw.step(token, claims)
    assert refused.status_code == 403 and error_code(refused) == "no_model_permitted"
    assert len(hosted.calls) == calls


def test_case_7_resident_real_data_arrives_in_a_hosted_run_in_the_eu_cell(make_gateway):
    hosted = Recorder(ask_tool=("catalog_lookup", {"kind": "quality"}))
    gw = make_gateway(ANTHROPIC_API_KEY="k", backends={"hosted": hosted})
    token, claims, response = open_run(gw, build=GLOBAL_BUILD, **PUBLIC)
    assert response.json()["route"] == "hosted"
    request_id = gw.step(token, claims).json()["tool_requests"][0]["request_id"]
    envelope = gw.tokens.envelope(claims, operation="catalog_lookup", resident=True, synthetic=False)
    gw.hand_back(token, claims, [{"request_id": request_id, "envelope": envelope, "error_code": None}])
    calls = len(hosted.calls)
    response = gw.step(token, claims)
    assert response.status_code == 403 and error_code(response) == "no_model_permitted"
    assert len(hosted.calls) == calls  # nothing reached the hosted route after it
    answer = gw.answer(token, claims).json()
    assert answer["status"] == "refused" and answer["refusal"] is None
    closed = gw.audit.of_type("run.closed")[0]
    assert closed["outcome"] == "refused" and closed["reason_code"] == "no_model_permitted"
    assert error_code(gw.step(token, claims)) == "run_closed"  # never moved to the local route


def test_a_catalog_envelope_changes_neither_stamp(make_gateway):
    hosted = Recorder(ask_tool=("catalog_lookup", {"kind": "quality"}))
    gw = make_gateway(ANTHROPIC_API_KEY="k", backends={"hosted": hosted})
    token, claims, response = open_run(gw, build=GLOBAL_BUILD, **PUBLIC)
    request_id = gw.step(token, claims).json()["tool_requests"][0]["request_id"]
    catalog = gw.tokens.envelope(claims, operation="catalog_lookup", kind="catalog", build=None)
    gw.hand_back(token, claims, [{"request_id": request_id, "envelope": catalog, "error_code": None}])
    assert gw.step(token, claims).json()["kind"] == "final"
    assert len(hosted.calls) == 2
    second = gw.audit.of_type("model.call.opened")[1]["fields"]
    assert (second["data_resident"], second["data_synthetic"], second["route"]) == (False, True, "hosted")


# ------------------------------------------------------------------ LLM-15, LLM-16, cases 6 and 19


def test_llm_15_walled_session_with_the_local_route_unavailable(make_gateway):
    hosted = Recorder()
    gw = make_gateway(ANTHROPIC_API_KEY="k", local_available=False, backends={"hosted": hosted})
    token, claims, response = open_run(gw, build=RESIDENT_BUILD)
    assert response.status_code == 403 and error_code(response) == "no_model_permitted"
    assert response.json()["error"]["message"] == "No model is permitted for this data in this region."
    assert hosted.calls == [] and not gw.audit.of_type("model.call.opened") and claims["run"] not in gw.rt.runs
    refused = gw.audit.of_type("call.refused")[-1]
    assert refused["reason_code"] == "no_model_permitted" and refused["fields"]["would_route"] is None


def test_llm_16_no_key_the_hosted_route_is_not_configured_and_local_is_used(make_gateway):
    hosted = Recorder()
    gw = make_gateway(backends={"hosted": hosted})
    preview = gw.preview("eu-public", GLOBAL_BUILD).json()
    assert preview["hosted_configured"] is False and preview["route"] == "local"
    assert preview["permitted"] == ["local", "hosted"]  # the rule would allow it; it is not configured
    token, claims, response = open_run(gw, build=GLOBAL_BUILD, **PUBLIC)
    assert response.json()["route"] == "local"
    gw.hand_back(token, claims, [{"request_id": None, "envelope": gw.tokens.envelope(claims), "error_code": None}])
    gw.step(token, claims)
    assert hosted.calls == []
    # Hosted alone accepted: refused before any model sees the question.
    _, claims2, refused = open_run(gw, build=GLOBAL_BUILD, accept=("hosted",), **PUBLIC)
    assert error_code(refused) == "model_route_not_accepted"
    assert gw.audit.of_type("call.refused")[-1]["fields"]["would_route"] == "local"


def test_case_19_no_key_preview_and_open_for_a_public_scope(gw):
    preview = gw.preview("eu-public", GLOBAL_BUILD).json()
    assert (preview["route"], preview["hosted_configured"], preview["backend"], preview["model"]) == \
        ("local", False, "stub", "stub")
    _, _, response = open_run(gw, build=GLOBAL_BUILD, **PUBLIC)
    assert response.json()["route"] == "local"


def test_case_6_local_accepted_only_but_the_route_would_be_hosted(make_gateway):
    hosted = Recorder()
    gw = make_gateway(ANTHROPIC_API_KEY="k", backends={"hosted": hosted})
    _, claims, response = open_run(gw, build=GLOBAL_BUILD, accept=("local",), **PUBLIC)
    assert response.status_code == 409 and error_code(response) == "model_route_not_accepted"
    assert "hosted" not in response.text  # the route that would have been used is not in the error body
    assert hosted.calls == [] and claims["run"] not in gw.rt.runs
    refused = gw.audit.of_type("call.refused")[-1]
    assert refused["fields"]["would_route"] == "hosted" and refused["ids"]["run_id"] == claims["run"]


# ------------------------------------------------------------------ LLM-17: the route preview


def test_llm_17_route_preview_names_the_route_and_where_it_runs_and_calls_no_model(make_gateway):
    hosted = Recorder()
    gw = make_gateway(ANTHROPIC_API_KEY="k", backends={"hosted": hosted})
    walled = gw.preview("eu-m001", RESIDENT_BUILD)
    assert walled.status_code == 200
    assert walled.json() == {"route": "local", "backend": "stub", "model": "stub", "location": "in_cell",
                             "plan_mode": "guided", "permitted": ["local"], "rule": "walled-or-resident",
                             "hosted_configured": True, "refusal_code": None}
    public = gw.preview("eu-public", GLOBAL_BUILD).json()
    assert (public["route"], public["location"], public["model"], public["rule"]) == \
        ("hosted", "outside", "claude-opus-5-5", "public-global")
    no_build = gw.preview("eu-public", None).json()  # read as resident and not synthetic
    assert no_build["route"] == "local" and no_build["permitted"] == ["local"]
    assert hosted.calls == [] and gw.audit.events == []  # no model, no audit event


def test_route_preview_with_the_llama_route(make_gateway):
    gw = make_gateway(LOCAL_ROUTE="llama")
    body = gw.preview("eu-m001", RESIDENT_BUILD).json()
    assert (body["backend"], body["model"]) == ("llama", "Qwen3-4B-Q4_K_M")


def test_route_preview_with_no_permitted_route(make_gateway):
    gw = make_gateway(local_available=False)
    body = gw.preview("eu-m001", RESIDENT_BUILD).json()
    assert body["route"] is None and body["refusal_code"] == "no_model_permitted" and body["permitted"] == ["local"]


@pytest.mark.parametrize("scope", ["eu-nowhere", "us-m001", "eu-m001,eu-m002", ""])
def test_route_preview_of_an_unknown_scope(gw, scope):
    assert error_code(gw.preview(scope)) == "validation_failed"


def test_route_preview_is_for_ask_service_only(gw):
    assert error_code(gw.preview("eu-public", identity="portal")) == "caller_not_allowed"
    assert error_code(gw.preview("eu-public", identity="agent-research-public")) == "caller_not_allowed"


def test_route_preview_and_open_without_opa(make_gateway):
    gw = make_gateway(opa="http://127.0.0.1:9")
    assert error_code(gw.preview("eu-public")) == "policy_unavailable"
    _, _, response = open_run(gw, build=RESIDENT_BUILD)
    assert response.status_code == 503 and error_code(response) == "policy_unavailable"


def test_the_input_to_opa_has_exactly_the_contract_fields(make_gateway, real_opa):
    """The rules refuse any other field (input_invalid): a decision must come back as a route."""
    gw = make_gateway()
    from app.routing import model_input

    document = model_input(cell="eu", region="EU", sid=None, wall_scope="eu-public", walls=[], all_walls=False,
                           resident=False, synthetic=True, cell_synthetic_demo=False, hosted=False)
    assert set(document) == {"cell", "region", "caller", "session", "data", "cell_synthetic_demo", "available"}
    assert set(document["session"]) == {"sid", "wall_scope", "walls", "all_walls"}
    assert gw.preview("eu-public", GLOBAL_BUILD).json()["rule"] == "public-global"


# ------------------------------------------------------------------ case 29: the health check of the local model (branch 39)


class Flaky(Backend):
    """A local backend whose health check answers what `answers` says, one per check: True (200),
    False (503 while loading, or no answer) or an exception (the check itself breaks)."""

    name = "llama"

    def __init__(self, answers):
        self.answers = list(answers)
        self.checks = 0

    async def ready(self) -> bool:
        self.checks += 1
        answer = self.answers.pop(0) if self.answers else True
        if isinstance(answer, BaseException):
            raise answer
        return answer

    async def call(self, run, request):
        return ModelOutput("final", "stop", "Qwen3-4B-Q4_K_M", [{"type": "text", "text": "Done."}], text="Done.")


def test_case_29_a_down_local_model_is_not_available_and_comes_back_by_itself(make_gateway):
    """api/llm-gateway.md 5.3 and case 29: 503 (loading), then no answer, then 200: available.local
    false, false, true; the preview has no route while it is down and the local route again after;
    an open meanwhile is 403 no_model_permitted. One log line per change."""
    import asyncio

    from app.api import check_local

    local = Flaky([False, OSError("connection refused"), True])
    gw = make_gateway(LOCAL_ROUTE="llama", backends={"local": local})
    seen = []
    for _ in range(3):
        seen.append(asyncio.run(check_local(gw.rt)))
        body = gw.preview("eu-m001", RESIDENT_BUILD).json()
        assert (body["route"], body["refusal_code"]) == (("local", None) if seen[-1] else (None, "no_model_permitted"))
        if len(seen) == 1:
            _, claims, response = open_run(gw, build=RESIDENT_BUILD)
            assert response.status_code == 403 and error_code(response) == "no_model_permitted"
            assert claims["run"] not in gw.rt.runs
    assert seen == [False, False, True] and local.checks == 3
    _, _, response = open_run(gw, build=RESIDENT_BUILD)
    assert response.status_code == 201 and response.json()["route"] == "local"


def test_case_29_a_run_open_when_the_local_model_goes_down_ends_refused_at_its_next_step(make_gateway):
    """Routing is asked again at every step (6.3): the model down between open and step gives 403
    no_model_permitted at the step and the run ends refused; nothing reaches the model."""
    import asyncio

    from app.api import check_local

    local = Flaky([True, False])
    gw = make_gateway(LOCAL_ROUTE="llama", backends={"local": local})
    assert asyncio.run(check_local(gw.rt)) is True
    token, claims, response = open_run(gw, build=RESIDENT_BUILD)
    assert response.status_code == 201
    assert asyncio.run(check_local(gw.rt)) is False
    gw.hand_back(token, claims, [{"request_id": None, "envelope": gw.tokens.envelope(claims), "error_code": None}])
    step = gw.step(token, claims)
    assert step.status_code == 403 and error_code(step) == "no_model_permitted"
    assert gw.rt.runs[claims["run"]].status == "refused"
    assert not gw.audit.of_type("model.call.opened")


def test_case_29_the_watch_asks_at_the_start_and_then_every_interval(make_gateway):
    import asyncio

    from app.api import local_watch

    local = Flaky([False, False, True])
    gw = make_gateway(LOCAL_ROUTE="llama", LOCAL_HEALTH_INTERVAL_SECONDS="7", backends={"local": local})
    pauses = []

    async def sleep(seconds):
        pauses.append(seconds)
        if len(pauses) == 3:
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(local_watch(gw.rt, sleep=sleep))
    assert local.checks == 3 and pauses == [7, 7, 7] and gw.rt.local_available is True


def test_case_29_the_stub_is_always_available_and_never_asked(make_gateway):
    import asyncio

    from app.api import check_local, local_watch

    local = Flaky([False])
    gw = make_gateway(backends={"local": local}, local_available=False)  # LOCAL_ROUTE=stub
    asyncio.run(local_watch(gw.rt))
    assert gw.rt.local_available is True and local.checks == 0
    assert asyncio.run(check_local(gw.rt)) is True and local.checks == 0


def test_case_29_one_log_line_per_change(make_gateway, capsys):
    import asyncio

    from app.api import check_local

    gw = make_gateway(LOCAL_ROUTE="llama", backends={"local": Flaky([False, False, True, True])})
    for _ in range(4):
        asyncio.run(check_local(gw.rt))
    out = capsys.readouterr()
    text = out.out + out.err
    assert text.count('"local_route_unavailable"') == 1 and text.count('"local_route_available"') == 1
