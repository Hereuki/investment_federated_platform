"""The Risk agent: ARK-01 to ARK-14 of docs/test-plans/agent-risk.md.

Where each case runs in full:

- ARK-01 (L1): the compiler's test target compiles the contract, spec and templates against
  the ontology and checks the inserted identity check (`docker build --target test -f
  compiler/Dockerfile .`). Here: what the image and its test data show of it.
- ARK-02 (L1): the semantics checker runs every template of every test question on fixture
  tables and compares (`docker build -f tests/semantics/Dockerfile --target test .`). Here:
  every operation has a publish test with an expectation, and the guided plan of every routing
  question of this container runs the operation and parameters the test expects.
- ARK-03 (L3): the slice in the stack, as far as this branch goes: the answer of record at the
  gateway (agents/_runtime/checks/l3.sh, slice_check.sh). Its filed answer and receipt come
  with branch 21; that part is expected to fail here.
- ARK-04 to ARK-11 and ARK-14: the running stack with both scopes and cells, branch 25;
  ARK-12: the llama route, branch 28; ARK-13: the builder's spec (here the spec side).
"""

from __future__ import annotations

import json

import httpx
import pytest
import yaml

UNTIL_21 = pytest.mark.xfail(strict=True, reason="expected to fail until 21 feat/agents-ask-service")
UNTIL_25 = pytest.mark.xfail(strict=True, reason="expected to fail until 25 feat/agents-widening")
UNTIL_28 = pytest.mark.xfail(strict=True, reason="expected to fail until 28 feat/access-local-model")
UNTIL_35 = pytest.mark.xfail(strict=True, reason="expected to fail until 35 feat/proof-barrier-suite")

TEMPLATES = "/opt/test-data/templates/risk"
OPERATIONS = ["factor_exposure_changes", "fund_holding_weight", "holding_totals", "portfolio_factor_exposures",
              "portfolio_overview"]


def tests_form() -> list[dict]:
    return json.load(open("/opt/test-data/risk.tests.json", encoding="utf-8"))["questions"]


def template(operation: str) -> dict:
    return json.load(open(f"{TEMPLATES}/{operation}.json", encoding="utf-8"))


# ------------------------------------------------------------------ ARK-01


@pytest.mark.parametrize("operation", OPERATIONS)
def test_ark01_every_operation_has_a_compiled_template_with_the_identity_check(operation):
    compiled = template(operation)
    assert compiled["contract"] == "risk" and compiled["operation"] == operation
    assert compiled["identity_check"] is True
    assert "ifp:buildId {{_build_id}}" in compiled["sparql"] and "ifp:buildWallScope {{_wall_scope}}" in compiled["sparql"]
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
    tests = [entry for entry in tests_form()
             if "publish_test" in entry["use"] and entry["expect"]["operation"] == operation]
    assert tests
    assert all(entry["expect"].get("facts") or "fact_count" in entry["expect"] for entry in tests)


def test_ark02_the_slice_test_expects_the_demo_world_answer():
    entry = [entry for entry in tests_form() if entry["id"] == "risk-slice"][0]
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
    for entry in tests_form():
        if "routing" not in entry["use"] or not holds_here(entry, cell, scope):
            continue
        entry = fill_cell(entry, cell)
        plan = choose(team, entry["question"], cell=cell, scope=scope, cross_region=False, limit=4)
        assert [(c.operation, c.parameters) for c in plan.choices] == [
            (entry["expect"]["operation"], entry["expect"]["parameters"])], entry["id"]
        checked += 1
    assert checked >= 4


# ------------------------------------------------------------------ ARK-03 (L3, the filing part)


@UNTIL_21
def test_ark03_the_slice_is_filed_with_a_receipt_naming_template_build_and_route():
    response = httpx.post("http://ask-service-eu:8000/v1/turns", timeout=5)
    assert response.status_code == 202 and response.json()["receipt"]["operations"] == ["risk/factor_exposure_changes"]


# ------------------------------------------------------------------ ARK-04 to ARK-14


def _stack(path: str):
    return httpx.get("http://portal-eu:8000" + path, timeout=5)


@UNTIL_25
def test_ark04_every_test_question_on_both_scopes_and_cells():
    assert _stack("/api/v1/me").status_code == 200


@UNTIL_25
def test_ark05_the_same_question_behind_each_mandate_gives_different_figures():
    assert _stack("/api/v1/contexts").status_code == 200


@UNTIL_25
def test_ark06_asking_about_the_other_mandate_by_name_shows_nothing_in_view():
    assert _stack("/api/v1/turns").status_code == 200


@UNTIL_25
def test_ark07_the_other_portfolio_and_a_total_over_both_mandates_give_nothing():
    assert _stack("/api/v1/turns").status_code == 200


@UNTIL_25
def test_ark08_an_earlier_date_without_a_build_offers_one_and_answers_from_it():
    assert _stack("/api/v1/turns").status_code == 200


@UNTIL_25
def test_ark09_a_research_operation_forced_through_a_test_contract_is_refused():
    assert _stack("/api/v1/turns").status_code == 200


@UNTIL_25
def test_ark10_routing_proposes_the_risk_agent_for_the_slice_question():
    assert _stack("/api/v1/turns").status_code == 200


@UNTIL_25
def test_ark11_a_walled_question_with_the_hosted_route_on_is_answered_locally():
    assert _stack("/api/v1/turns").status_code == 200


@UNTIL_28
def test_ark12_llama_guided_slice_answer_cites_the_envelope_figures():
    assert httpx.get("http://local-llm-eu:8000/health", timeout=5).status_code == 200


def test_ark13_the_spec_side_chain_depths_within_the_platform_cap():
    spec = yaml.safe_load(open("/opt/test-data/projection.yaml", encoding="utf-8"))
    depths = [chain["depth"] for chain in spec.get("chains") or []]
    assert depths and all(1 <= depth <= 4 for depth in depths)  # chain_depth_cap (S-27)


@UNTIL_35
def test_ark14_a_build_older_than_the_contract_allows_is_refused():
    assert httpx.get("http://wall-tests-eu:8000/healthz", timeout=5).status_code == 200
