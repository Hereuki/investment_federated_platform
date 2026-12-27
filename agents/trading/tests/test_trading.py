"""The Trading agent: ATR-01 to ATR-13 of docs/test-plans/agent-trading.md.

Where each case runs in full:

- ATR-01 (L1): the compiler's test target (`docker build --target test -f compiler/Dockerfile .`).
  Here: what the image and its test data show of it.
- ATR-02 (L2): the parity suite (`sh tests/parity/l2/l2.sh trading`); the semantics checker
  checks the `.yaml` and the Cypher rules.
  Here: every operation has a publish test with an expectation, and the guided plan of every
  routing question of the container, in both cells, runs what the test expects.
- ATR-03 and ATR-11 (L4): agents/_runtime/checks/teams/stack_check.sh on the running platform, as tom.trader
  (M-EU-001) through ask-service. `series_at` (trading-q2b) answers since branch 26;
  `latest_value` (trading-q3) since branch 30 (both merged in integration/phase-d).
- ATR-04 to ATR-08 (L4): built in branches 26 and 30 (ticks, live-db, latest_value, series_at);
  they run on the platform in services/tick-ingest/checks/stack_check.sh (steps 3 to 7), not in
  this image build, so the placeholders below stay marked "L4 only" (integration). ATR-13 is the
  build's tick slice (projection-builder, L2), not part of branch 30's acceptance.
- ATR-12: branch 29; ATR-09, ATR-10: L4 since branch 37, agents/_runtime/checks/teams/answers_check.sh (no demo trader of the EU cell lacks M-EU-001 or
  holds M-EU-002 only).
"""

from __future__ import annotations

import json

import httpx
import pytest
import yaml

ON_STACK = pytest.mark.xfail(strict=True, reason="L4 only (integration): built in branches 26 and 30; runs on the "
                             "platform in services/tick-ingest/checks/stack_check.sh, not in this image build")
BUILDER_L2 = pytest.mark.xfail(strict=True, reason="the build's tick slice: projection-builder's L2, not in this image "
                               "build (not part of branch 30's acceptance)")
HOSTED_L4 = pytest.mark.xfail(strict=True, reason="an L4 case of the hosted route (built in 29): it runs on the stack in services/llm-gateway/checks/hosted_stack_check.sh; no stack in this L1")
STACK_37 = pytest.mark.skip(reason="L4 on the running platform since branch 37: agents/_runtime/checks/teams/answers_check.sh (routing and contexts, either route; left to branch 36 and not built there); not run in this image")

AGENT, SURFACE, SCOPES = "trading", "rest", ("m001",)
TEMPLATES = f"/opt/test-data/templates/{AGENT}"
OPERATIONS = ["instrument_issuer", "instrument_listing", "portfolio_position", "portfolio_positions"]


def publish_form() -> list[dict]:
    return json.load(open(f"/opt/test-data/{AGENT}.tests.json", encoding="utf-8"))["questions"]


def entry(identifier: str, cell: str = "eu") -> dict:
    from ifp_common.questions import fill_cell

    found = [e for e in publish_form() if e["id"] == identifier and cell in (e.get("cells") or ["eu", "us"])]
    assert len(found) == 1, identifier
    return fill_cell(found[0], cell)


def template(operation: str) -> dict:
    return json.load(open(f"{TEMPLATES}/{operation}.json", encoding="utf-8"))


def routing_form() -> list[dict]:
    """The routing form in the image: every routing entry, platform operations included (the
    test form holds the publish tests only)."""
    return json.load(open(f"/app/generated/questions/{AGENT}.json", encoding="utf-8"))["questions"]


def expected_plans(cell: str, scope: str, time_mode: str = "latest") -> dict[str, list[tuple[str, dict]]]:
    """Routing question -> what its entries expect for a run of this time mode: the entries
    written for that mode, or all of them when none is (plan.same_time, branch 39)."""
    from ifp_common.questions import fill_cell, holds_here

    from app.plan import normalise

    found: dict[str, list[dict]] = {}
    for item in routing_form():
        if "routing" not in item["use"] or not holds_here(item, cell, scope):
            continue
        item = fill_cell(item, cell)
        found.setdefault(normalise(item["question"]), []).append(item)
    out: dict[str, list[tuple[str, dict]]] = {}
    for question, items in found.items():
        matching = [i for i in items if i.get("time", "latest") == time_mode] or items
        out[question] = [(i["expect"]["operation"], i["expect"]["parameters"]) for i in matching]
    return out


# ------------------------------------------------------------------ ATR-01


@pytest.mark.parametrize("operation", OPERATIONS)
def test_atr01_every_operation_has_a_compiled_template_with_the_identity_check(operation):
    compiled = template(operation)
    assert compiled["contract"] == AGENT and compiled["operation"] == operation
    assert compiled["identity_check"] is True
    assert compiled["engines"] == ["neo4j"] and "sparql" not in compiled
    assert compiled["cypher"].startswith("MATCH (_b:Build {buildId: $_build_id, projection: $_projection, "
                                         "wallScope: $_wall_scope, region: $_region})")
    assert set(compiled["platform_slots"]) >= {"_build_id", "_projection", "_wall_scope", "_region"}


def test_atr01_the_compiled_contract_is_the_source_contract():
    source = yaml.safe_load(open("/opt/test-data/contract.yaml", encoding="utf-8"))
    compiled = json.load(open(f"/app/generated/contracts/{AGENT}.json", encoding="utf-8"))
    assert sorted(op["name"] for op in compiled["operations"]) == sorted(source["operations"]) == OPERATIONS
    assert compiled["platform_operations"] == sorted(source["platform_operations"])
    assert compiled["surface"] == source["surface"] == SURFACE
    assert compiled["guarantees"] == source["guarantees"]
    assert [op["name"] for op in compiled["operations"] if op["aggregate"]] == []
    assert "latest_value" in compiled["platform_operations"] and "series_at" in compiled["platform_operations"]
    tools = json.load(open(f"/app/generated/mcp/{AGENT}.tools.json", encoding="utf-8"))["tools"]
    assert sorted(tool["name"] for tool in tools) == sorted(OPERATIONS + compiled["platform_operations"])


def test_atr01_a_build_of_this_agent_holds_no_mandate_objective():
    source = yaml.safe_load(open("/opt/test-data/contract.yaml", encoding="utf-8"))
    assert source["terms"]["properties"] == {"ifp:Mandate": ["ifp:name"]}


# ------------------------------------------------------------------ ATR-02


@pytest.mark.parametrize("operation", OPERATIONS)
def test_atr02_every_operation_has_a_publish_test_with_an_expectation(operation):
    tests = [e for e in publish_form() if "publish_test" in e["use"] and e["expect"]["operation"] == operation]
    assert tests
    assert all(e["expect"].get("facts") or "fact_count" in e["expect"] for e in tests)


@pytest.mark.parametrize("cell", ["eu", "us"])
def test_atr02_guided_routing_runs_what_each_routing_question_expects(cell):
    from app.plan import choose
    from app.team import load_team

    team = load_team(AGENT, SURFACE)
    plans = expected_plans(cell, "m001")
    for question, expected in plans.items():
        plan = choose(team, question, cell=cell, scope="m001", cross_region=False, limit=4)
        assert [(c.operation, c.parameters) for c in plan.choices] == expected, question
    assert len(plans) >= 6


@pytest.mark.parametrize("cell", ["eu", "us"])
def test_atr05_the_latest_price_question_in_a_view_for_an_earlier_date_reads_the_close(cell):
    """ATR-05, the plan (branch 39, trading-q3-fixed, generated-layout.md 4.5): with a fixed time
    pair the latest-price question is planned to series_at (the closing price of that date), with
    the latest time pair to latest_value as before."""
    from app.plan import choose
    from app.team import load_team

    team = load_team(AGENT, SURFACE)
    question = "What is the latest price of Northwind Energy SE?"
    fixed = choose(team, question, cell=cell, scope="m001", cross_region=False, limit=4, time_mode="fixed")
    latest = choose(team, question, cell=cell, scope="m001", cross_region=False, limit=4, time_mode="latest")
    assert [(c.operation, c.parameters) for c in fixed.choices] == [
        ("series_at", {"series": "EOD-INS-GL-0001", "limit": 1})]
    assert [(c.operation, c.parameters) for c in latest.choices] == [
        ("latest_value", {"series": "TICK-INS-GL-0001"})]
    from app.plan import normalise

    assert expected_plans(cell, "m001", "fixed")[normalise(question)] == [
        ("series_at", {"series": "EOD-INS-GL-0001", "limit": 1})]


def test_atr02_no_routing_question_holds_in_another_scope():
    """One standing build and container: {M-<R>-001}."""
    assert all(item["scopes"] == ["m001"] for item in publish_form())


# ------------------------------------------------------------------ the data of ATR-03 and ATR-11


def test_atr03_the_position_question_expects_the_planted_holding():
    position = entry("trading-q1")
    assert position["expect"]["facts"] == [{"values": {"portfolio": "PRT-EU-M001", "instrument": "INS-GL-0001",
                                                       "quantity": "457", "weight_pct": "3.1"}}]
    assert entry("trading-q1-other")["expect"]["facts"] == []


def test_atr11_the_venue_comes_from_reference_data():
    listing = entry("trading-q2")
    assert listing["expect"]["facts"][0]["values"]["venue"] == "VEN-XSTA"


# ------------------------------------------------------------------ later branches (L4)


def _stack(path: str):
    return httpx.get("http://ask-service-eu:8000" + path, timeout=5)


@ON_STACK
def test_atr04_the_latest_price_is_labelled_live_and_the_position_comes_from_the_build():
    assert _stack("/v1/turns").status_code == 200


@ON_STACK
def test_atr05_an_earlier_time_pair_refuses_latest_value():
    assert _stack("/v1/turns").status_code == 200


@ON_STACK
def test_atr06_the_walled_mark_series_only_in_its_scope():
    assert httpx.get("http://live-db-eu:5432", timeout=5).status_code == 200


@ON_STACK
def test_atr07_a_stopped_feed_is_never_a_silent_stale_price():
    assert _stack("/v1/turns").status_code == 200


@ON_STACK
def test_atr08_series_at_for_a_week_equals_the_tick_history_at_the_cut_off():
    assert _stack("/v1/turns").status_code == 200


@STACK_37
def test_atr09_a_trader_not_entitled_to_the_mandate_is_not_offered_the_context():
    assert _stack("/v1/contexts").status_code == 200


@STACK_37
def test_atr10_a_trader_with_the_other_mandate_only_has_no_view():
    assert _stack("/v1/contexts").status_code == 200


@HOSTED_L4
def test_atr12_a_walled_question_in_the_eu_cell_stays_local():
    assert httpx.get("http://fake-anthropic:8000/healthz", timeout=5).status_code == 200


@BUILDER_L2
def test_atr13_the_tick_slice_holds_only_contract_instruments_before_the_cut_off():
    assert _stack("/v1/turns").status_code == 200
