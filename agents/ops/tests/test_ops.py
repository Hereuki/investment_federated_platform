"""The Ops agent: AOP-01 to AOP-12 of docs/test-plans/agent-ops.md.

Where each case runs in full:

- AOP-01 (L1): the compiler's test target (`docker build --target test -f compiler/Dockerfile .`).
  Here: what the image and its test data show of it.
- AOP-02 (L1): the semantics checker (`docker build -f tests/semantics/Dockerfile --target test .`).
  Here: every operation has a publish test with an expectation, and the guided plan of every
  routing question of the container, in both cells, runs what the test expects.
- AOP-03 to AOP-07 (L4): agents/_runtime/checks/teams/stack_check.sh on the running platform, as olga.ops
  through ask-service. The Ops agent calls the query API over MCP, which answers 501 until branch
  26; `catalog_lookup` (AOP-04, ops-q3) too. The stack check marks exactly that refusal as
  expected to fail and passes on its own once branch 26 is merged. "Which builds are live?"
  (AOP-06) has no operation in the contract or among the platform operations: see the README.
- AOP-04, AOP-06 (no operation answers them yet: README), AOP-08, AOP-09, AOP-12: branch 26
  (catalog_lookup, the MCP tool list);
  AOP-10: branch 29; AOP-11: branch 36.
"""

from __future__ import annotations

import json

import httpx
import pytest
import yaml

UNTIL_26 = pytest.mark.xfail(strict=True, reason="expected to fail until 26 feat/access-query-api-mcp-and-platform-ops")
HOSTED_L4 = pytest.mark.xfail(strict=True, reason="an L4 case of the hosted route (built in 29): it runs on the stack in services/llm-gateway/checks/hosted_stack_check.sh; no stack in this L1")
UNTIL_36 = pytest.mark.xfail(strict=True, reason="expected to fail until 36 feat/proof-browser-tests")

AGENT, SURFACE, SCOPES = "ops", "mcp", ("public",)
TEMPLATES = f"/opt/test-data/templates/{AGENT}"
OPERATIONS = ["fund_holdings", "fund_profile", "fund_regulation", "funds_by_domicile"]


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


def expected_plans(cell: str, scope: str) -> dict[str, list[tuple[str, dict]]]:
    from ifp_common.questions import fill_cell, holds_here

    from app.plan import normalise

    out: dict[str, list[tuple[str, dict]]] = {}
    for item in routing_form():
        if "routing" not in item["use"] or not holds_here(item, cell, scope):
            continue
        item = fill_cell(item, cell)
        out.setdefault(normalise(item["question"]), []).append(
            (item["expect"]["operation"], item["expect"]["parameters"]))
    return out


# ------------------------------------------------------------------ AOP-01


@pytest.mark.parametrize("operation", OPERATIONS)
def test_aop01_every_operation_has_a_compiled_template_with_the_identity_check(operation):
    compiled = template(operation)
    assert compiled["contract"] == AGENT and compiled["operation"] == operation
    assert compiled["identity_check"] is True
    assert "ifp:buildId {{_build_id}}" in compiled["sparql"] and "ifp:buildWallScope {{_wall_scope}}" in compiled["sparql"]
    assert set(compiled["platform_slots"]) >= {"_build_id", "_projection", "_wall_scope", "_region"}


def test_aop01_the_compiled_contract_is_the_source_contract():
    source = yaml.safe_load(open("/opt/test-data/contract.yaml", encoding="utf-8"))
    compiled = json.load(open(f"/app/generated/contracts/{AGENT}.json", encoding="utf-8"))
    assert sorted(op["name"] for op in compiled["operations"]) == sorted(source["operations"]) == OPERATIONS
    assert compiled["platform_operations"] == sorted(source["platform_operations"])
    assert compiled["surface"] == source["surface"] == SURFACE
    assert compiled["guarantees"] == source["guarantees"]
    assert [op["name"] for op in compiled["operations"] if op["aggregate"]] == []
    assert "catalog_lookup" in compiled["platform_operations"]
    tools = json.load(open(f"/app/generated/mcp/{AGENT}.tools.json", encoding="utf-8"))["tools"]
    assert sorted(tool["name"] for tool in tools) == sorted(OPERATIONS + compiled["platform_operations"])


def test_aop01_no_walled_class_in_the_contract():
    """'Any walled fact': the contract names no class that only exists behind a wall."""
    source = yaml.safe_load(open("/opt/test-data/contract.yaml", encoding="utf-8"))
    assert not {"ifp:Mandate", "ifp:Client", "ifp:ClientContact", "ifp:DealEvent", "ifp:MandateRestriction"} & set(
        source["terms"]["classes"])


# ------------------------------------------------------------------ AOP-02


@pytest.mark.parametrize("operation", OPERATIONS)
def test_aop02_every_operation_has_a_publish_test_with_an_expectation(operation):
    tests = [e for e in publish_form() if "publish_test" in e["use"] and e["expect"]["operation"] == operation]
    assert tests
    assert all(e["expect"].get("facts") or "fact_count" in e["expect"] for e in tests)


@pytest.mark.parametrize("cell", ["eu", "us"])
def test_aop02_guided_routing_runs_what_each_routing_question_expects(cell):
    from app.plan import choose
    from app.team import load_team

    team = load_team(AGENT, SURFACE)
    plans = expected_plans(cell, "public")
    for question, expected in plans.items():
        plan = choose(team, question, cell=cell, scope="public", cross_region=False, limit=4)
        assert [(c.operation, c.parameters) for c in plan.choices] == expected, question
    assert len(plans) >= 6


def test_aop05_a_question_about_a_restricted_list_chooses_no_operation():
    """'Is there a data product for restricted list RL-EU-01?': no operation of the contract is
    chosen (nothing is called that could confirm or deny); the answer says nothing was found."""
    from app.plan import choose
    from app.team import load_team

    plan = choose(load_team(AGENT, SURFACE), "Is there a data product for restricted list RL-EU-01?", cell="eu",
                  scope="public", cross_region=False, limit=4)
    assert plan.choices == [] and plan.lookups == []


# ------------------------------------------------------------------ the data of AOP-03 to AOP-07


def test_aop03_every_publish_test_holds_in_the_public_scope():
    assert all(item["scopes"] == ["public"] for item in publish_form())


def test_aop07_domicile_and_regime_of_a_fund_are_two_operations_of_one_question():
    profile, regime = entry("ops-q6"), entry("ops-q6b")
    assert profile["question"] == regime["question"] == "Where is fund FND-EU-0001 domiciled and which regime applies?"
    assert profile["expect"]["facts"][0]["values"]["jurisdiction"] == "JUR-LU"
    assert regime["expect"]["facts"][0]["values"]["regulation"] == "REG-EU-02"


# ------------------------------------------------------------------ later branches (L4)


def _stack(path: str):
    return httpx.get("http://ask-service-eu:8000" + path, timeout=5)


@UNTIL_26
def test_aop04_which_data_products_are_stale():
    """No operation answers it yet: catalog_lookup has `freshness` for one named product only
    (api/query-api.md 6.5); a kind that lists stale products is to be decided (README)."""
    assert _stack("/v1/turns").status_code == 200


@UNTIL_26
def test_aop06_which_builds_are_live_lists_only_no_wall_builds():
    """No operation answers it yet: no platform operation lists builds (README, contract gaps)."""
    assert _stack("/v1/turns").status_code == 200


@UNTIL_26
def test_aop08_lineage_names_only_inputs_behind_no_wall():
    assert _stack("/v1/turns").status_code == 200


@UNTIL_26
def test_aop09_the_mcp_tool_list_is_the_contract():
    assert httpx.post("http://query-api-eu:8000/mcp/ops", timeout=5).status_code == 200


@HOSTED_L4
def test_aop10_a_public_build_of_global_rows_may_use_the_hosted_route():
    assert httpx.get("http://fake-anthropic:8000/healthz", timeout=5).status_code == 200


@UNTIL_36
def test_aop11_a_risk_question_with_agent_automatic():
    assert _stack("/v1/turns").status_code == 200


@UNTIL_26
def test_aop12_a_quality_score_below_the_guarantee():
    assert _stack("/v1/turns").status_code == 200
