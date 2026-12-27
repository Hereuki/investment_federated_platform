"""The Ops agent: AOP-01 to AOP-12 of docs/test-plans/agent-ops.md.

Where each case runs in full:

- AOP-01 (L1): the compiler's test target (`docker build --target test -f compiler/Dockerfile .`).
  Here: what the image and its test data show of it.
- AOP-02 (L2): the parity suite (`sh tests/parity/l2/l2.sh ops sys-sample-dashboard`); the semantics checker
  checks the `.yaml` and the Cypher rules.
  Here: every operation has a publish test with an expectation, and the guided plan of every
  routing question of the container, in both cells, runs what the test expects.
- AOP-03 to AOP-08, AOP-12 (L4): agents/_runtime/checks/teams/stack_check.sh on the running
  platform, as olga.ops through ask-service (the suite eu-public: ops-q3 quality, ops-q7 stale,
  ops-q8 lineage; the special cases AOP-05, AOP-06). Since branch 26 the query API answers over
  MCP and catalog_lookup answers. AOP-09 (L4): stack_check.sh step 5b, in the container itself.
  Here: the plans and the data of those cases.
- AOP-10: branch 29; AOP-11: L4 since branch 37, agents/_runtime/checks/teams/answers_check.sh.
"""

from __future__ import annotations

import json

import httpx
import pytest
import yaml

HOSTED_L4 = pytest.mark.xfail(strict=True, reason="an L4 case of the hosted route (built in 29): it runs on the stack in services/llm-gateway/checks/hosted_stack_check.sh; no stack in this L1")
STACK_37 = pytest.mark.skip(reason="L4 on the running platform since branch 37: agents/_runtime/checks/teams/answers_check.sh (routing and contexts, either route; left to branch 36 and not built there); not run in this image")

AGENT, SURFACE, SCOPES = "ops", "mcp", ("public",)
TEMPLATES = f"/opt/test-data/templates/{AGENT}"
OPERATIONS = ["fund_count", "fund_count_by_domicile",  # branch 39: counts of the view
              "fund_holdings", "fund_profile", "fund_regulation", "funds_by_domicile",
              "instrument_count"]  # branch 39
STAYING_TOTALS = ["fund_count", "instrument_count"]  # cross_region false (generated-layout.md 4.4)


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
    assert compiled["engines"] == ["neo4j"] and "sparql" not in compiled
    assert compiled["cypher"].startswith("MATCH (_b:Build {buildId: $_build_id, projection: $_projection, "
                                         "wallScope: $_wall_scope, region: $_region})")
    assert set(compiled["platform_slots"]) >= {"_build_id", "_projection", "_wall_scope", "_region"}


def test_aop01_the_compiled_contract_is_the_source_contract():
    source = yaml.safe_load(open("/opt/test-data/contract.yaml", encoding="utf-8"))
    compiled = json.load(open(f"/app/generated/contracts/{AGENT}.json", encoding="utf-8"))
    assert sorted(op["name"] for op in compiled["operations"]) == sorted(source["operations"]) == OPERATIONS
    assert compiled["platform_operations"] == sorted(source["platform_operations"])
    assert compiled["surface"] == source["surface"] == SURFACE
    assert compiled["guarantees"] == source["guarantees"]
    assert [op["name"] for op in compiled["operations"] if op["aggregate"]] == STAYING_TOTALS  # branch 39
    assert all(op.get("cross_region") is False for op in compiled["operations"] if op["aggregate"])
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


def _plan(question: str):
    from app.plan import choose
    from app.team import load_team

    return choose(load_team(AGENT, SURFACE), question, cell="eu", scope="public", cross_region=False, limit=4)


def test_aop04_which_data_products_are_stale_is_the_catalog_kind_stale():
    """AOP-04 (the plan; in full: the L4 suite eu-public, entry ops-q7, and the query API's L3
    test_aop_04 on the real catalog). catalog_lookup has the kind `stale` since branch 26
    (api/query-api.md 6.5): the products whose freshness_ok is false, as the catalog holds them
    for the session's walls; each fact names the product's freshness target."""
    plan = _plan("Which data products are stale?")
    assert [(c.operation, c.parameters) for c in plan.choices] == [
        ("catalog_lookup", {"kind": "stale", "product": None, "term": None})]
    tool = [t for t in json.load(open(f"/app/generated/mcp/{AGENT}.tools.json"))["tools"]
            if t["name"] == "catalog_lookup"][0]
    assert "stale" in tool["inputSchema"]["properties"]["kind"]["enum"]
    [stale] = [e for e in routing_form() if e["id"] == "ops-q7"]
    assert stale["question"] == "Which data products are stale?" and stale["scopes"] == ["public"]


def test_aop06_which_builds_are_live_chooses_no_operation():
    """AOP-06 (the plan; in full: the L4 special case AOP-06). No operation lists builds: an
    agent's sources are its contract's operations and the platform operations of
    api/query-api.md 6, and none reads the registry's list of builds. Nothing is chosen, so no
    build of a walled scope can be named; the answer says nothing was found (the test plan's
    expectation, changed in branch 26)."""
    plan = _plan("Which builds are live?")
    assert plan.choices == [] and plan.lookups == []


def test_aop08_lineage_of_the_factor_exposures_product():
    """AOP-08 (the plan; in full: the L4 suite, entry ops-q8). derived.factor_exposures sits
    behind the mandate walls, so in eu-public the catalog answers 404 and no input is named -
    neither the walled internal.holdings and internal.mandates nor the others."""
    plan = _plan("What feeds the factor exposures product?")
    assert [(c.operation, c.parameters) for c in plan.choices] == [
        ("catalog_lookup", {"kind": "lineage", "product": "derived.factor_exposures", "term": None})]


def test_aop09_the_tool_list_of_the_image_is_the_contract():
    """AOP-09 (the image's part; in full: agents/_runtime/checks/teams/stack_check.sh step 5b, the
    tool list over MCP as agent-ops-public-eu sees it)."""
    compiled = json.load(open(f"/app/generated/contracts/{AGENT}.json", encoding="utf-8"))
    tools = json.load(open(f"/app/generated/mcp/{AGENT}.tools.json", encoding="utf-8"))["tools"]
    assert sorted(t["name"] for t in tools) == sorted(OPERATIONS + compiled["platform_operations"])


@HOSTED_L4
def test_aop10_a_public_build_of_global_rows_may_use_the_hosted_route():
    assert httpx.get("http://fake-anthropic:8000/healthz", timeout=5).status_code == 200


@STACK_37
def test_aop11_a_risk_question_with_agent_automatic():
    assert _stack("/v1/turns").status_code == 200


def test_aop12_a_quality_score_below_the_target_is_shown():
    """AOP-12 (the data; in full: the L4 suite, entry ops-q3). The answer shows the score and the
    target. No operation is refused for quality: the contracts flag a source below the
    contract's min_quality_score in the reader, from provenance.quality_score
    (generated-layout.md 7.10; CHANGES-AFTER-REVIEW.md 2) - the test plan's expectation,
    changed in branch 26."""
    quality = [e for e in routing_form() if e["id"] == "ops-q3"][0]
    assert quality["expect"]["operation"] == "catalog_lookup"
    assert quality["expect"]["parameters"] == {"kind": "quality_below_target", "product": None, "term": None}
