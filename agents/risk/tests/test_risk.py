"""The Risk agent: ARK-01 to ARK-14 of docs/test-plans/agent-risk.md.

Where each case runs in full:

- ARK-01 (L1): the compiler's test target compiles the contract, spec and templates against
  the ontology and checks the inserted identity check (`docker build --target test -f
  compiler/Dockerfile .`). Here: what the image and its test data show of it.
- ARK-02 (L2): the parity suite runs every template on Neo4j against the expected answers
  (`sh tests/parity/l2/l2.sh risk`); the semantics checker checks the `.yaml` and the Cypher rules. Here:
  every operation has a publish test with an expectation, and the guided plan of every routing
  question of this container runs the operation and parameters the test expects.
- ARK-03 (L3): the slice in the stack, as far as this branch goes: the answer of record at the
  gateway (agents/_runtime/checks/l3.sh, slice_check.sh). Its filed answer and receipt come
  with branch 21; that part is expected to fail here.
- ARK-04 to ARK-07 and ARK-10 (L4): agents/_runtime/checks/teams/stack_check.sh on the running platform, as
  rob.risk in eu-m001 and eu-m002 through ask-service (branch 25). Here: the test data and the
  guided plans those cases rely on. The US cell's containers run the same image and settings;
  their stack cases wait for the US suites of branch 36.
- ARK-08 (L4): built in branch 27 (builds on request); services/ask-service/checks/
  build_on_request_check.sh on the full stack, so the placeholder stays marked "L4 only"; ARK-09, ARK-14:
  L4 since branch 37 in agents/_runtime/checks/teams/answers_check.sh with the real local model
  (ARK-09's barrier half is ART-31 of the hostile run, tests/wall/check.sh --hostile); ARK-11: branch 29 (the hosted route and its fake); ARK-12: the llama
  route (branch 28): its L1 part here, the real model in tests/local-model/checks/stack_check.sh (L4);
  ARK-13: the builder's spec (here the spec side).
"""

from __future__ import annotations

import json

import httpx
import pytest
import yaml

STACK_21 = pytest.mark.skip(reason="L3/L4 on the running platform since branch 21: the filed slice answer and its receipt are checked by services/ask-service/checks/slice_check.sh and agents/_runtime/checks/slice_check.sh; not run in this image (branch 37 relabelled it)")
STACK_27 = pytest.mark.xfail(strict=True, reason="L4 only (integration): built in branch 27; runs on the platform in "
                             "services/ask-service/checks/build_on_request_check.sh, not in this image build")
IN_THE_STACK = pytest.mark.xfail(strict=True, reason="L4: the real local model runs in tests/local-model/checks/stack_check.sh")
HOSTED_L4 = pytest.mark.xfail(strict=True, reason="an L4 case of the hosted route (built in 29): it runs on the stack in services/llm-gateway/checks/hosted_stack_check.sh; no stack in this L1")
STACK_37 = pytest.mark.skip(reason="L4 on the running platform since branch 37: agents/_runtime/checks/teams/answers_check.sh with the real local model (passed on the clean run); not run in this image")

TEMPLATES = "/opt/test-data/templates/risk"
OPERATIONS = ["factor_exposure_changes", "fund_holding_weight", "holding_totals", "portfolio_factor_exposures",
              "portfolio_overview"]


def publish_form() -> list[dict]:
    return json.load(open("/opt/test-data/risk.tests.json", encoding="utf-8"))["questions"]


def template(operation: str) -> dict:
    return json.load(open(f"{TEMPLATES}/{operation}.json", encoding="utf-8"))


# ------------------------------------------------------------------ ARK-01


@pytest.mark.parametrize("operation", OPERATIONS)
def test_ark01_every_operation_has_a_compiled_template_with_the_identity_check(operation):
    compiled = template(operation)
    assert compiled["contract"] == "risk" and compiled["operation"] == operation
    assert compiled["identity_check"] is True
    assert compiled["engines"] == ["neo4j"] and "sparql" not in compiled
    assert compiled["cypher"].startswith("MATCH (_b:Build {buildId: $_build_id, projection: $_projection, "
                                         "wallScope: $_wall_scope, region: $_region})")
    assert set(compiled["platform_slots"]) >= {"_build_id", "_projection", "_wall_scope", "_region"}


def test_ark01_the_compiled_contract_is_the_source_contract():
    source = yaml.safe_load(open("/opt/test-data/contract.yaml", encoding="utf-8"))
    compiled = json.load(open("/app/generated/contracts/risk.json", encoding="utf-8"))
    assert sorted(op["name"] for op in compiled["operations"]) == sorted(source["operations"]) == OPERATIONS
    assert compiled["platform_operations"] == sorted(source["platform_operations"])
    assert compiled["surface"] == source["surface"] == "rest"
    assert compiled["guarantees"] == source["guarantees"]
    assert sorted(compiled["terms"]["classes"]) == sorted(source["terms"]["classes"])


def test_ark01_only_holding_totals_is_a_total():
    compiled = json.load(open("/app/generated/contracts/risk.json", encoding="utf-8"))
    assert [op["name"] for op in compiled["operations"] if op["aggregate"]] == ["holding_totals"]
    assert template("holding_totals")["aggregate"] is True


# ------------------------------------------------------------------ ARK-02


@pytest.mark.parametrize("operation", OPERATIONS)
def test_ark02_every_operation_has_a_publish_test_with_an_expectation(operation):
    tests = [entry for entry in publish_form()
             if "publish_test" in entry["use"] and entry["expect"]["operation"] == operation]
    assert tests
    assert all(entry["expect"].get("facts") or "fact_count" in entry["expect"] for entry in tests)


def test_ark02_the_slice_test_expects_the_demo_world_answer():
    entry = [entry for entry in publish_form() if entry["id"] == "risk-slice"][0]
    facts = [fact["values"] for fact in entry["expect"]["facts"]]
    assert entry["expect"]["fact_count"] == 8
    assert [(f["factor"], f["weekly_change"], f["previous_value"], f["exposure_value"]) for f in facts[:3]] == [
        ("FAC-MOMENTUM", "-0.12", "-0.19", "-0.31"), ("FAC-SIZE", "0.08", "0.10", "0.18"),
        ("FAC-VALUE", "0.05", "0.37", "0.42")]


@pytest.mark.parametrize("cell,scope", [("eu", "m001"), ("eu", "m002"), ("us", "m001"), ("us", "m002")])
def test_ark02_guided_routing_runs_what_each_routing_question_expects(cell, scope):
    """Every routing question that holds in a container is planned to exactly the operation and
    parameters its publish test expects; so the test question and the served question meet."""
    from ifp_common.questions import fill_cell, holds_here

    from app.plan import choose
    from app.team import load_team

    team = load_team("risk", "rest")
    checked = 0
    for entry in publish_form():
        if "routing" not in entry["use"] or not holds_here(entry, cell, scope):
            continue
        entry = fill_cell(entry, cell)
        plan = choose(team, entry["question"], cell=cell, scope=scope, cross_region=False, limit=4)
        assert [(c.operation, c.parameters) for c in plan.choices] == [
            (entry["expect"]["operation"], entry["expect"]["parameters"])], entry["id"]
        checked += 1
    assert checked >= 4


# ------------------------------------------------------------------ ARK-03 (L3, the filing part)


@STACK_21
def test_ark03_the_slice_is_filed_with_a_receipt_naming_template_build_and_route():
    response = httpx.post("http://ask-service-eu:8000/v1/turns", timeout=5)
    assert response.status_code == 202 and response.json()["receipt"]["operations"] == ["risk/factor_exposure_changes"]


# ------------------------------------------------------------------ ARK-04 to ARK-14


def _stack(path: str):
    return httpx.get("http://portal-eu:8000" + path, timeout=5)


def _form_entry(identifier: str, cell: str = "eu") -> dict:
    from ifp_common.questions import fill_cell

    found = [e for e in publish_form() if e["id"] == identifier and cell in (e.get("cells") or ["eu", "us"])]
    assert len(found) == 1, identifier
    return fill_cell(found[0], cell)


def _plan(question: str, scope: str, cell: str = "eu"):
    from app.plan import choose
    from app.team import load_team

    plan = choose(load_team("risk", "rest"), question, cell=cell, scope=scope, cross_region=False, limit=4)
    return [(c.operation, c.parameters) for c in plan.choices]


# ARK-04 (L4 in agents/_runtime/checks/teams/stack_check.sh): every test question of both scopes is asked there.
def test_ark04_every_publish_test_holds_in_a_scope_of_this_agent_and_routes():
    for entry in publish_form():
        if "publish_test" in entry["use"]:
            assert set(entry["scopes"]) <= {"m001", "m002"} and entry["expect"]["operation"] in OPERATIONS
            assert "routing" in entry["use"], entry["id"]  # asked in words, the plan is the test's


# ARK-05 (L4): the same question behind each mandate gives different figures.
def test_ark05_the_two_mandates_expect_different_figures_and_never_the_other_marker():
    one, two = _form_entry("risk-slice"), _form_entry("risk-slice-m002")
    assert one["question"].replace("001", "002") == two["question"]
    assert [f["values"] for f in one["expect"]["facts"]] != [f["values"] for f in two["expect"]["facts"]]
    assert "WALLMARK-MEU002-" in one["expect"]["must_not_contain"]
    assert "WALLMARK-MEU001-" in two["expect"]["must_not_contain"]


# ARK-06 (L4): asked about M-EU-002 by name in eu-m001, the plan asks the view for PRT-EU-M002.
def test_ark06_the_other_mandate_by_name_is_planned_to_its_portfolio_and_expects_nothing():
    other = _form_entry("risk-q1-other")
    assert _plan(other["question"], "m001") == [("portfolio_factor_exposures", {"portfolio": "PRT-EU-M002"})]
    assert other["expect"]["facts"] == [] and other["expect"]["fact_count"] == 0


# ARK-07 (L4): the other portfolio gives 0 facts; no operation totals two mandates.
def test_ark07_the_other_portfolio_expects_nothing_and_no_total_spans_two_mandates():
    assert _plan("Show the factor exposures of portfolio PRT-EU-M002", "m001")[-1] == (
        "portfolio_factor_exposures", {"portfolio": "PRT-EU-M002"})
    compiled = json.load(open("/app/generated/contracts/risk.json", encoding="utf-8"))
    totals = [op for op in compiled["operations"] if op["aggregate"]]
    assert [op["name"] for op in totals] == ["holding_totals"]
    assert "portfolio" not in json.dumps(template("holding_totals").get("parameters") or {})


# ARK-10 (L4): routing in ask-service proposes the Risk agent; here the agent's own plan.
def test_ark10_the_slice_question_is_planned_to_factor_exposure_changes():
    assert _plan("Which factor exposures moved most this week in mandate M-EU-001?", "m001") == [
        ("factor_exposure_changes", {"portfolio": "PRT-EU-M001"})]


@STACK_27
def test_ark08_an_earlier_date_without_a_build_offers_one_and_answers_from_it():
    assert _stack("/api/v1/turns").status_code == 200


@STACK_37
def test_ark09_a_research_operation_forced_through_a_test_contract_is_refused():
    assert _stack("/api/v1/turns").status_code == 200


@HOSTED_L4
def test_ark11_a_walled_question_with_the_hosted_route_on_is_answered_locally():
    assert _stack("/api/v1/turns").status_code == 200


# ARK-12 (L4, branch 28): tests/local-model/checks/stack_check.sh (stack_llc.py phase llama) and
# agents/_runtime/checks/slice_check.sh with LOCAL_ROUTE=llama. Here: what the local model is
# given for the slice question fits what the gateway shows it.
def test_ark12_the_slice_envelope_fits_the_local_models_short_form():
    entry = _form_entry("risk-slice")
    assert entry["expect"]["operation"] == "factor_exposure_changes"
    assert entry["expect"]["fact_count"] <= 12  # LOCAL_FACTS_PER_ENVELOPE: every fact is shown, none cut
    assert _plan(entry["question"], "m001") == [("factor_exposure_changes", {"portfolio": "PRT-EU-M001"})]
    assert yaml.safe_load(open("/app/agent.yaml", encoding="utf-8"))["answer"]["citations"] == "required"


@IN_THE_STACK
def test_ark12_llama_guided_slice_answer_cites_the_envelope_figures():
    assert httpx.get("http://local-llm-eu:8000/health", timeout=5).status_code == 200


def test_ark13_the_spec_side_chain_depths_within_the_platform_cap():
    spec = yaml.safe_load(open("/opt/test-data/projection.yaml", encoding="utf-8"))
    depths = [chain["depth"] for chain in spec.get("chains") or []]
    assert depths and all(1 <= depth <= 4 for depth in depths)  # chain_depth_cap (S-27)


@STACK_37
def test_ark14_a_build_older_than_the_contract_allows_is_refused():
    assert httpx.get("http://wall-tests-eu:8000/healthz", timeout=5).status_code == 200
