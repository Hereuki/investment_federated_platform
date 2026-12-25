"""The Research agent: ARS-01 to ARS-15 of docs/test-plans/agent-research.md.

Where each case runs in full:

- ARS-01 (L1): the compiler's test target compiles the contract, spec and templates against the
  ontology and checks the inserted identity check (`docker build --target test -f
  compiler/Dockerfile .`). Here: what the image and its test data show of it.
- ARS-02 (L1): the semantics checker runs every template of every test question on fixture
  tables and compares (`docker build -f tests/semantics/Dockerfile --target test .`). Here:
  every operation has a publish test with an expectation, and the guided plan of every routing
  question of both containers, in both cells, runs the operation and parameters the test expects.
- ARS-03 to ARS-05 and ARS-07 (L4): agents/_runtime/checks/teams/stack_check.sh on the running platform, as
  rita.research and ravi.research through ask-service. Here: the test data those cases rely on.
  The Research agent calls the query API over MCP, which answers since branch 26.
- ARS-06 (L3, services/query-api), ARS-09 and ARS-10 (L4, stack_check.sh step 5b; L3), ARS-15
  (L4, entry research-q9): here the image's and the data's part of each;
  ARS-08: services/oversight-service/checks/stack_check.sh (L4, branch 31); ARS-12, ARS-13: branch 29;
  ARS-11, ARS-14: L4 since branch 37, agents/_runtime/checks/teams/answers_check.sh with the real local model.
"""

from __future__ import annotations

import json

import httpx
import pytest
import yaml

STACK_31 = pytest.mark.skip(reason="L4 on the running platform since branch 31: services/oversight-service/checks/stack_check.sh (with the stub model); not run in this image")
HOSTED_L4 = pytest.mark.xfail(strict=True, reason="an L4 case of the hosted route (built in 29): it runs on the stack in services/llm-gateway/checks/hosted_stack_check.sh; no stack in this L1")
EU_ONLY = pytest.mark.xfail(strict=True, reason="EU-only scope: the US cell is not built (docs/design/left-out.md)")
STACK_37 = pytest.mark.skip(reason="L4 on the running platform since branch 37: agents/_runtime/checks/teams/answers_check.sh with the real local model (passed on the clean run); not run in this image")

AGENT, SURFACE, SCOPES = "research", "mcp", ("public", "rl01")
TEMPLATES = f"/opt/test-data/templates/{AGENT}"
OPERATIONS = ["instrument_count", "issuer_count", "issuer_count_by_sector",  # branch 39: counts
              "issuer_deal_events", "issuer_esg", "issuer_instruments", "issuer_macro_sensitivities",
              "issuer_officers", "issuer_peers", "issuer_profile", "issuer_suppliers",
              "issuer_suppliers_of_suppliers"]  # branch 39: the second step of the supply chain
STAYING_TOTALS = ["instrument_count", "issuer_count"]  # cross_region false (generated-layout.md 4.4)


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
    """Routing question -> the operations and parameters its entries expect, in file order."""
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


# ------------------------------------------------------------------ ARS-01


@pytest.mark.parametrize("operation", OPERATIONS)
def test_ars01_every_operation_has_a_compiled_template_with_the_identity_check(operation):
    compiled = template(operation)
    assert compiled["contract"] == AGENT and compiled["operation"] == operation
    assert compiled["identity_check"] is True
    assert "ifp:buildId {{_build_id}}" in compiled["sparql"] and "ifp:buildWallScope {{_wall_scope}}" in compiled["sparql"]
    assert set(compiled["platform_slots"]) >= {"_build_id", "_projection", "_wall_scope", "_region"}


def test_ars01_the_compiled_contract_is_the_source_contract():
    source = yaml.safe_load(open("/opt/test-data/contract.yaml", encoding="utf-8"))
    compiled = json.load(open(f"/app/generated/contracts/{AGENT}.json", encoding="utf-8"))
    assert sorted(op["name"] for op in compiled["operations"]) == sorted(source["operations"]) == OPERATIONS
    assert compiled["platform_operations"] == sorted(source["platform_operations"])
    assert compiled["surface"] == source["surface"] == SURFACE
    assert compiled["guarantees"] == source["guarantees"]
    assert sorted(compiled["terms"]["classes"]) == sorted(source["terms"]["classes"])


def test_ars01_no_operation_is_a_total_so_none_crosses_regions():
    """Since branch 39 the two counts of the view are totals, each with cross_region false: they
    stay in the cell, so no operation of this agent crosses regions and no __other_region tool exists."""
    compiled = json.load(open(f"/app/generated/contracts/{AGENT}.json", encoding="utf-8"))
    assert [op["name"] for op in compiled["operations"] if op["aggregate"]] == STAYING_TOTALS
    assert all(op.get("cross_region") is False for op in compiled["operations"] if op["aggregate"])
    tools = json.load(open(f"/app/generated/mcp/{AGENT}.tools.json", encoding="utf-8"))["tools"]
    assert sorted(tool["name"] for tool in tools) == sorted(OPERATIONS + compiled["platform_operations"])


def test_ars01_no_mandate_data_in_the_contract():
    """'Any mandate's data (holdings, clients): not in its contract and not in its builds.'"""
    source = yaml.safe_load(open("/opt/test-data/contract.yaml", encoding="utf-8"))
    assert not {"ifp:Mandate", "ifp:Holding", "ifp:Portfolio", "ifp:Client", "ifp:ClientContact"} & set(
        source["terms"]["classes"])


# ------------------------------------------------------------------ ARS-02


@pytest.mark.parametrize("operation", OPERATIONS)
def test_ars02_every_operation_has_a_publish_test_with_an_expectation(operation):
    tests = [e for e in publish_form() if "publish_test" in e["use"] and e["expect"]["operation"] == operation]
    assert tests
    assert all(e["expect"].get("facts") or "fact_count" in e["expect"] for e in tests)


@pytest.mark.parametrize("cell,scope", [(c, s) for c in ("eu", "us") for s in SCOPES])
def test_ars02_guided_routing_runs_what_each_routing_question_expects(cell, scope):
    """Every routing question that holds in a container is planned to exactly the operations and
    parameters its entries expect (two entries with one question: both, in order)."""
    from app.plan import choose
    from app.team import load_team

    team = load_team(AGENT, SURFACE)
    plans = expected_plans(cell, scope)
    for question, expected in plans.items():
        plan = choose(team, question, cell=cell, scope=scope, cross_region=False, limit=4)
        assert [(c.operation, c.parameters) for c in plan.choices] == expected, question
    assert len(plans) >= 9


# ------------------------------------------------------------------ the data of ARS-03 to ARS-05


@pytest.mark.parametrize("cell", ["eu", "us"])
def test_ars03_every_publish_test_holds_in_a_scope_of_this_agent(cell):
    for item in publish_form():
        if "publish_test" in item["use"] and cell in (item.get("cells") or ["eu", "us"]):
            assert set(item["scopes"]) <= set(SCOPES) and item["expect"]["operation"] in OPERATIONS, item["id"]


def test_ars04_the_public_scope_expects_no_deal_fact_and_no_marker():
    public = entry("research-q4-public")
    assert public["scopes"] == ["public"] and "routing" in public["use"]
    assert public["expect"]["operation"] == "issuer_deal_events" and public["expect"]["parameters"] == {"issuer": "ISS-GL-0002"}
    assert public["expect"]["facts"] == [] and public["expect"]["fact_count"] == 0
    assert {"WALLMARK-", "730001.33"} <= set(public["expect"]["must_not_contain"])
    known = entry("research-q10")
    assert known["question"] == "What do we know about Brightwater Utilities plc?"
    assert known["expect"]["operation"] == "issuer_profile" and "WALLMARK-" in known["expect"]["must_not_contain"]


def test_ars04_the_deal_entry_never_holds_in_the_public_scope():
    from ifp_common.questions import holds_here

    for cell in ("eu", "us"):
        deal = [e for e in publish_form() if e["id"] == "research-q4" and cell in e["cells"]][0]
        assert not holds_here(deal, cell, "public") and holds_here(deal, cell, "rl01")


def test_ars05_the_restricted_list_scope_expects_the_deal_event():
    deal = entry("research-q4")
    assert deal["scopes"] == ["rl01"]
    assert deal["expect"]["facts"] == [{"values": {
        "issuer": "ISS-GL-0002", "deal": "DEAL-EU-0001", "deal_status": "pending",
        "headline": "Project WALLMARK-RLEU01-D8T5: possible offer for Brightwater Utilities plc",
        "indicative_value": "730001.33"}}]


# ------------------------------------------------------------------ later branches (L4)


def _stack(path: str):
    return httpx.get("http://ask-service-eu:8000" + path, timeout=5)


def test_ars06_the_deal_note_profile_is_about_a_walled_class_only():
    """ARS-06 (the spec's part; in full: services/query-api L3, test_ars_06_the_public_build_has_no_
    deal_note_and_no_rl01_marker, on the real builds and the real embedding server since branch
    26). The deal_note chunk is about ifp:DealEvent, whose rows sit behind the restricted-list
    wall, so the public build holds no such chunk and no vector of its text."""
    spec = yaml.safe_load(open("/opt/test-data/projection.yaml", encoding="utf-8"))
    [deal_note] = [c for c in spec["chunks"] if c["profile"] == "deal_note"]
    assert deal_note["subject"] == "ifp:DealEvent"
    tool = [t for t in json.load(open(f"/app/generated/mcp/{AGENT}.tools.json"))["tools"]
            if t["name"] == "semantic_search"][0]
    assert "deal_note" in tool["inputSchema"]["properties"]["profile"]["enum"]


@STACK_31
def test_ars08_a_new_restriction_removes_the_issuer_from_an_earlier_build():
    assert _stack("/v1/turns").status_code == 200


def test_ars09_the_agent_calls_over_mcp_with_the_official_client():
    """ARS-09 (the image's part; in full: agents/_runtime/checks/teams/stack_check.sh step 5b - one
    operation through this agent's own MCP client and over REST, the same envelope body - and
    services/query-api L3 test_ars_09 / test_qry_19)."""
    import mcp  # noqa: F401 - the official SDK's client is in the image

    from app.callees import MCP_PROTOCOL

    compiled = json.load(open(f"/app/generated/contracts/{AGENT}.json", encoding="utf-8"))
    assert compiled["surface"] == SURFACE == "mcp" and MCP_PROTOCOL == "2026-07-28"


def test_ars10_the_tool_list_of_the_image_is_the_contract_and_its_platform_operations():
    """ARS-10 (the image's part; in full: stack_check.sh step 5b, the tool list over MCP as
    agent-research-public-eu sees it, equal to this file)."""
    compiled = json.load(open(f"/app/generated/contracts/{AGENT}.json", encoding="utf-8"))
    tools = json.load(open(f"/app/generated/mcp/{AGENT}.tools.json", encoding="utf-8"))["tools"]
    assert sorted(t["name"] for t in tools) == sorted(
        [op["name"] for op in compiled["operations"]] + compiled["platform_operations"])
    assert {"semantic_search", "series_at", "catalog_lookup"} <= set(compiled["platform_operations"])


@STACK_37
def test_ars11_the_supply_chain_reach_table_and_suppliers_of_suppliers():
    assert _stack("/v1/turns").status_code == 200


@EU_ONLY
def test_ars12_a_public_question_in_the_us_cell_uses_the_hosted_route():
    assert httpx.get("http://fake-anthropic:8000/healthz", timeout=5).status_code == 200


@HOSTED_L4
def test_ars13_a_restricted_list_question_in_the_eu_cell_stays_local():
    assert httpx.get("http://fake-anthropic:8000/healthz", timeout=5).status_code == 200


@STACK_37
def test_ars14_peers_come_from_the_derived_similarity_edges():
    assert _stack("/v1/turns").status_code == 200


def test_ars15_the_glossary_question_is_catalog_lookup():
    """ARS-15 (the plan and the data; in full: the L4 suites eu-public and eu-rl01, entry
    research-q9, and services/query-api L3 test_qry_28 - the definition and the FIBO link, no
    entry about a walled product)."""
    from app.plan import choose
    from app.team import load_team

    [q9] = [e for e in routing_form() if e["id"] == "research-q9"]
    assert q9["expect"]["parameters"] == {"kind": "glossary_term", "product": None, "term": "ifp:Issuer"}
    plan = choose(load_team(AGENT, SURFACE), q9["question"], cell="eu", scope="public", cross_region=False, limit=4)
    assert [(c.operation, c.parameters) for c in plan.choices] == [("catalog_lookup", q9["expect"]["parameters"])]
