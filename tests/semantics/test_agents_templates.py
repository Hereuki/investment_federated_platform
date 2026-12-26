"""Agents: every query template is safe, closed and fits its description.

docs/contracts/generated-layout.md, section 4.4, and the compiler rules
term_outside_contract, forbidden_sparql, parameter_mismatch, subject_class,
column_type, missing_scale and aggregate_rule of section 8.
"""

import pytest
from rdflib import Graph

import agentlib
import semlib
from agentlib import AGENTS

semlib.require_folder("agents")

TEMPLATES = agentlib.all_templates()
IDS = [f"{agent}/{operation}" for agent, operation in TEMPLATES]
# The checks that read or run the .rq: the look-ups only. Traversal and algorithm templates have
# no SPARQL form (layout 4.4, "Three kinds"); the compiler and test_agents_cypher.py check them.
SPARQL = agentlib.sparql_templates()
SPARQL_IDS = [f"{agent}/{operation}" for agent, operation in SPARQL]


@pytest.mark.parametrize(("agent", "operation"), SPARQL, ids=SPARQL_IDS)
def test_template_follows_every_rule(agent, operation):
    """SELECT or ASK only, no open path, no SERVICE, contract terms only, blanks = parameters, result fits."""
    findings = agentlib.check_template(
        operation, agentlib.template_text(agent, operation), agentlib.template_spec(agent, operation), agentlib.contract(agent)
    )
    assert not findings, f"agents/{agent}/templates/{operation}:\n{agentlib.report(findings)}"


@pytest.mark.parametrize(("agent", "operation"), SPARQL, ids=SPARQL_IDS)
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


@pytest.mark.parametrize(("agent", "operation"), SPARQL, ids=SPARQL_IDS)
def test_template_orders_its_rows(agent, operation):
    """Every SELECT template ends with an ORDER BY, so a cut at the limit is the same every time.

    The last key cannot be equal in two rows: it is the subject, or an entity
    column (for a total: a column of the group).
    """
    text = agentlib.template_text(agent, operation)
    spec = agentlib.template_spec(agent, operation)
    query, _ = agentlib.parse(text)
    assert query.ordered, "the template has no ORDER BY"
    last = text.strip().splitlines()[-1].split()[-1]
    assert last.startswith("?"), f"the ORDER BY ends with {last!r}, not with a variable"
    result = spec["result"]
    unique = {column["var"] for column in result["columns"] if column["type"] in ("entity", "enum")}
    unique.add(result["subject"].get("var"))
    assert last[1:] in unique, f"the last key of the ORDER BY, {last}, is not the subject or an entity column"


@pytest.mark.parametrize(("agent", "operation"), SPARQL, ids=SPARQL_IDS)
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


@pytest.mark.parametrize(("agent", "operation"), SPARQL, ids=SPARQL_IDS)
def test_every_decimal_column_has_its_scale(agent, operation):
    """A decimal is written with the fixed scale of the property it is bound to (section 2.4)."""
    spec = agentlib.template_spec(agent, operation)
    query, _ = agentlib.parse(agentlib.template_text(agent, operation))
    for column in spec["result"]["columns"]:
        if column["type"] == "decimal":
            assert agentlib.column_scale(query, column) is not None, f"column {column['name']} has no scale"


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
    query, _ = agentlib.parse(agentlib.template_text("risk", "holding_totals"))
    assert query.selected == ("weight_band", "holding_count", "group_size")
    assert query.subqueries == 0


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
    text = agentlib.template_text("risk", "factor_exposure_changes")
    assert text.strip().splitlines()[-1] == "ORDER BY DESC(ABS(?weekly_change)) ?factor"
    query, _ = agentlib.parse(text)
    # The template reads the change like any other value and computes nothing.
    assert semlib.IFP.weeklyChange in query.addresses and semlib.IFP.previousExposureValue in query.addresses
    assert not query.outer_total and query.subqueries == 0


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
