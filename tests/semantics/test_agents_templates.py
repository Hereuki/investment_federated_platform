"""Agents: every query template is safe, closed and fits its description.

docs/contracts/generated-layout.md, section 4.4, and the compiler rules
term_outside_contract, forbidden_sparql, parameter_mismatch and aggregate_rule
of section 8.
"""

import pytest
from rdflib import Graph

import agentlib
import semlib
from agentlib import AGENTS

semlib.require_folder("agents")

TEMPLATES = agentlib.all_templates()
IDS = [f"{agent}/{operation}" for agent, operation in TEMPLATES]

# Templates that need no ORDER BY, with the reason.
UNORDERED = {
    "risk/fund_holding_weight": "the example of the contract, kept as printed; a fund holds an instrument once",
}


@pytest.mark.parametrize(("agent", "operation"), TEMPLATES, ids=IDS)
def test_template_follows_every_rule(agent, operation):
    """SELECT or ASK only, no open path, no SERVICE, contract terms only, blanks = parameters, result fits."""
    findings = agentlib.check_template(
        operation, agentlib.template_text(agent, operation), agentlib.template_spec(agent, operation), agentlib.contract(agent)
    )
    assert not findings, f"agents/{agent}/templates/{operation}:\n{agentlib.report(findings)}"


@pytest.mark.parametrize(("agent", "operation"), TEMPLATES, ids=IDS)
def test_template_parses_and_runs_with_sample_values(agent, operation):
    """With a sample value in every blank the query parses, has no blank left and runs."""
    spec = agentlib.template_spec(agent, operation)
    filled = agentlib.fill(agentlib.template_text(agent, operation), spec, agentlib.sample_values(spec))
    query, findings = agentlib.parse(filled)
    assert not findings, agentlib.report(findings)
    left = [name for name in query.variables if name.startswith("_p_")]
    assert not left, f"blanks left after filling: {left}"
    rows = list(Graph().query(filled))
    assert rows == [], "an empty graph must give no row"


@pytest.mark.parametrize(("agent", "operation"), TEMPLATES, ids=IDS)
def test_template_description_holds_no_sql_and_no_code(agent, operation):
    findings = agentlib.code_findings(agentlib.template_spec(agent, operation))
    assert not findings, f"agents/{agent}/templates/{operation}.yaml:\n{agentlib.report(findings)}"


@pytest.mark.parametrize(("agent", "operation"), TEMPLATES, ids=IDS)
def test_template_orders_its_rows(agent, operation):
    """The local model sees the first facts only, and a test compares rows.

    So every template says in which order its rows come (ORDER BY).
    """
    if f"{agent}/{operation}" in UNORDERED:
        pytest.skip(UNORDERED[f"{agent}/{operation}"])
    query, _ = agentlib.parse(agentlib.template_text(agent, operation))
    assert "OrderClause" in query.names, "the template has no ORDER BY"


@pytest.mark.parametrize(("agent", "operation"), TEMPLATES, ids=IDS)
def test_template_shows_the_entity_it_was_asked_about(agent, operation):
    """Every entity parameter comes back as an entity column.

    The query API removes a fact when its subject or an entity value is a
    restricted entity (demo-world.md, case P5). A template that hides the
    entity it was asked about would slip past that rule.
    """
    spec = agentlib.template_spec(agent, operation)
    columns = {column["name"]: column["type"] for column in spec["result"]["columns"]}
    for parameter in spec["parameters"]:
        if parameter["type"] == "entity":
            assert columns.get(parameter["name"]) == "entity", (
                f"the parameter {parameter['name']} is not returned as an entity column of the same name"
            )


@pytest.mark.parametrize("agent", AGENTS)
def test_every_operation_of_the_contract_is_a_template(agent):
    assert sorted(agentlib.contract(agent)["operations"]) == agentlib.template_names(agent)


def test_operation_names_of_the_demo_world_exist_with_exactly_that_name():
    """docs/contracts/demo-world.md names these operations; other services call them by name."""
    for agent, facts in agentlib.demo_world()["per_agent"].items():
        missing = set(facts["operations"]) - set(agentlib.template_names(agent))
        assert not missing, f"agents/{agent}/templates/ lacks {sorted(missing)}"


def test_the_one_aggregate_is_the_cross_region_total():
    """holding_totals is the only total that may cross regions (demo-world.md, section 8)."""
    aggregates = [
        f"{agent}/{operation}" for agent, operation in TEMPLATES if agentlib.template_spec(agent, operation)["aggregate"]
    ]
    assert aggregates == ["risk/holding_totals"]
    spec = agentlib.template_spec("risk", "holding_totals")
    assert spec["parameters"] == []
    assert [column["name"] for column in spec["result"]["columns"]] == ["weight_band", "holding_count", "group_size"]


def test_the_slice_template_is_the_factor_exposures_of_one_portfolio():
    spec = agentlib.template_spec("risk", "portfolio_factor_exposures")
    assert [(p["name"], p["type"], p["class"]) for p in spec["parameters"]] == [("portfolio", "entity", "ifp:Portfolio")]
    assert spec["result"]["subject"]["class"] == "ifp:FactorExposure"
    assert {"factor", "exposure_value"} <= {column["name"] for column in spec["result"]["columns"]}
