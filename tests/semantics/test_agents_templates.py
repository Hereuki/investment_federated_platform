"""Agents: every query template fits its description.

docs/contracts/generated-layout.md, section 4.4. The rules of the query text itself (the closed
allow-list, term_outside_contract, parameter_mismatch, subject_class, column_type, missing_scale,
aggregate_rule of section 8, the order of the rows) are checked on the .cypher files by
test_agents_cypher.py (cypherlib.lint) and by the compiler's own checker.
"""

import pytest

import agentlib
import cypherlib
import semlib
from agentlib import AGENTS

semlib.require_folder("agents")

TEMPLATES = agentlib.all_templates()
IDS = [f"{agent}/{operation}" for agent, operation in TEMPLATES]
# The look-ups (kind graph); traversal and algorithm templates are the compiler's to check.
LOOKUPS = [(agent, operation) for agent, operation in TEMPLATES
           if agentlib.template_kind(agent, operation) not in agentlib.NEO4J_ONLY_KINDS]
LOOKUP_IDS = [f"{agent}/{operation}" for agent, operation in LOOKUPS]


@pytest.mark.parametrize(("agent", "operation"), TEMPLATES, ids=IDS)
def test_template_description_holds_no_sql_and_no_code(agent, operation):
    findings = agentlib.code_findings(agentlib.template_spec(agent, operation))
    assert not findings, f"agents/{agent}/templates/{operation}.yaml:\n{agentlib.report(findings)}"


@pytest.mark.parametrize(("agent", "operation"), LOOKUPS, ids=LOOKUP_IDS)
def test_template_shows_the_entity_it_was_asked_about(agent, operation):
    """Every entity parameter comes back as an entity column of the same name.

    The query API removes a fact when its subject or an entity value is a
    restricted entity (demo-world.md, case P5). A template that hides the
    entity it was asked about would slip past that rule. The contract asks
    for an entity column or the subject (parameter_mismatch); the templates
    of this repository all use a column with the name of the parameter.
    """
    spec = agentlib.template_spec(agent, operation)
    columns = {column["name"]: column["type"] for column in spec["result"]["columns"]}
    for parameter in spec["parameters"]:
        if parameter["type"] == "entity":
            assert columns.get(parameter["name"]) == "entity", (
                f"the parameter {parameter['name']} is not returned as an entity column of the same name"
            )


@pytest.mark.parametrize(("agent", "operation"), LOOKUPS, ids=LOOKUP_IDS)
def test_every_decimal_column_has_its_scale(agent, operation):
    """A decimal is written with the fixed scale of the property it is returned from (section 2.4)."""
    spec = agentlib.template_spec(agent, operation)
    scales = agentlib.column_scales(agent, operation)
    for column in spec["result"]["columns"]:
        if column["type"] == "decimal":
            assert scales.get(column["var"]) is not None or column.get("scale") is not None, (
                f"column {column['name']} has no scale")


@pytest.mark.parametrize("agent", AGENTS)
def test_every_operation_of_the_contract_is_a_template(agent):
    assert sorted(agentlib.contract(agent)["operations"]) == agentlib.template_names(agent)


def test_operation_names_of_the_demo_world_exist_with_exactly_that_name():
    """docs/contracts/demo-world.md names these operations; other services call them by name."""
    for agent, facts in agentlib.demo_world()["per_agent"].items():
        missing = set(facts["operations"]) - set(agentlib.template_names(agent))
        assert not missing, f"agents/{agent}/templates/ lacks {sorted(missing)}"


def test_the_one_aggregate_is_the_cross_region_total():
    """holding_totals is the only total that may cross regions (demo-world.md, section 8).

    It is the text of generated-layout.md, 4.4: no parameter, no entity, a
    subject with a label only, no provenance_of, no sub-query.
    """
    aggregates = [
        f"{agent}/{operation}" for agent, operation in TEMPLATES if agentlib.template_spec(agent, operation)["aggregate"]
        and agentlib.template_spec(agent, operation).get("cross_region") is not False
    ]
    assert aggregates == ["risk/holding_totals"]
    # Branch 39: the counts of a view are totals that stay in their cell (generated-layout.md 4.4).
    staying = sorted(f"{agent}/{operation}" for agent, operation in TEMPLATES
                     if agentlib.template_spec(agent, operation).get("cross_region") is False)
    assert staying == ["ops/fund_count", "ops/instrument_count", "research/instrument_count", "research/issuer_count"]
    assert all(agentlib.template_spec(*name.split("/"))["aggregate"] is True for name in staying)
    spec = agentlib.template_spec("risk", "holding_totals")
    assert spec["parameters"] == []
    assert spec["result"]["subject"] == {"label": "Weight band {weight_band}"}
    assert "provenance_of" not in spec["result"]
    assert spec["result"]["columns"] == [
        {"name": "weight_band", "var": "weight_band", "type": "enum", "values": ["large", "other"]},
        {"name": "holding_count", "var": "holding_count", "type": "integer"},
        {"name": "group_size", "var": "group_size", "type": "integer"},
    ]
    cypher = cypherlib.strip(cypherlib.cypher_text("risk", "holding_totals"))
    returns = next(body for clause, body in cypherlib.clauses(cypher) if clause == "RETURN")
    assert [name for _, name in cypherlib.return_items(returns)] == ["weight_band", "holding_count", "group_size"]
    assert "CALL" not in cypher.upper()


def test_the_slice_template_gives_the_change_of_every_exposure():
    """factor_exposure_changes: one parameter, the exposure as subject, the value, the value before and the change."""
    spec = agentlib.template_spec("risk", "factor_exposure_changes")
    assert [(p["name"], p["type"], p["class"]) for p in spec["parameters"]] == [("portfolio", "entity", "ifp:Portfolio")]
    assert spec["result"]["subject"]["class"] == "ifp:FactorExposure"
    assert spec["result"]["provenance_of"] == "exposure"
    assert [(column["name"], column["type"]) for column in spec["result"]["columns"]] == [
        ("portfolio", "entity"),
        ("factor", "entity"),
        ("factor_name", "string"),
        ("exposure_value", "decimal"),
        ("previous_value", "decimal"),
        ("weekly_change", "decimal"),
    ]
    text = cypherlib.cypher_text("risk", "factor_exposure_changes")
    assert text.strip().splitlines()[-1] == "ORDER BY abs(weekly_change) DESC, factor"
    # The template reads the change like any other value and computes nothing.
    assert "exposure.weeklyChange AS weekly_change" in text and "exposure.previousExposureValue AS previous_value" in text
    assert "count(" not in text and "sum(" not in text


def test_the_engagement_template_returns_the_topic_and_an_enum_status():
    spec = agentlib.template_spec("client", "stewardship_engagements")
    columns = {column["name"]: column for column in spec["result"]["columns"]}
    assert columns["topic"]["type"] == "entity" and columns["topic_name"]["type"] == "string"
    assert columns["engagement_status"] == {
        "name": "engagement_status",
        "var": "engagement_status",
        "type": "enum",
        "values": ["open", "closed"],
    }
    assert columns["engagement_status"]["values"] == spec["parameters"][0]["values"]
