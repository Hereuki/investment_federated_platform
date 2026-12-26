"""Agents: the test questions fit the contracts and the demo world.

docs/contracts/generated-layout.md, section 4.5, the compiler rules
unknown_operation, unknown_scope, question_rule and value_form of section 8,
and the question table of docs/contracts/demo-world.md, section 8.
"""

import pytest

import agentlib
import semlib
from agentlib import AGENTS

semlib.require_folder("agents")

WORLD = agentlib.demo_world()


def _specs(agent):
    return {operation: agentlib.template_spec(agent, operation) for operation in agentlib.template_names(agent)}


def _queries(agent):
    """The .rq texts: look-ups only (a traversal or an algorithm has no SPARQL form)."""
    return {operation: agentlib.template_text(agent, operation)
            for owner, operation in agentlib.sparql_templates() if owner == agent}


def _name(question):
    """The id of an entry with its cells, so that two entries of one id read apart."""
    return "-".join([question["id"], *question.get("cells", [])])


def _entries():
    return [
        pytest.param(agent, question, id=_name(question))
        for agent in AGENTS
        for question in agentlib.questions(agent)["questions"]
    ]


def _found(binding):
    """The entries of questions.yaml with the id and the cells of one binding entry."""
    cells = list(binding.get("cells") or agentlib.CELLS)
    return [
        question
        for question in agentlib.questions(binding["agent"])["questions"]
        if question["id"] == binding["id"] and agentlib.question_cells(question) == cells
    ]


@pytest.mark.parametrize("agent", AGENTS)
def test_agent_has_at_least_five_questions(agent):
    document = agentlib.questions(agent)
    assert document["agent"] == agent
    assert len(document["questions"]) >= 5, f"agents/{agent}/questions.yaml has fewer than five questions"
    with_answers = [q for q in document["questions"] if q["expect"]["facts"] or q["expect"].get("fact_count") is not None]
    assert len(with_answers) >= 5, f"agents/{agent}/questions.yaml: fewer than five questions state an expected answer"


@pytest.mark.parametrize("agent", AGENTS)
def test_question_ids_are_unique_in_each_cell(agent):
    """One id may stand twice only for two cells; no id carries a cell suffix (section 4.5)."""
    findings = agentlib.check_question_ids(agentlib.questions(agent))
    assert not findings, f"agents/{agent}/questions.yaml:\n{agentlib.report(findings)}"


@pytest.mark.parametrize(("agent", "question"), _entries())
def test_question_names_what_exists(agent, question):
    """Operation, wall scopes, cells, parameters and columns exist; the counts fit; values have their written form."""
    findings = agentlib.check_question(agent, question, agentlib.contract(agent), _specs(agent), _queries(agent))
    assert not findings, f"agents/{agent}/questions.yaml:\n{agentlib.report(findings)}"


@pytest.mark.parametrize("binding", [pytest.param(entry, id=_name(entry)) for entry in WORLD["questions"]])
def test_question_of_the_demo_world_is_there(binding):
    """Every question of demo-world.md, section 8: operation, parameters, scopes, cells and expected facts."""
    name, agent = binding["id"], binding["agent"]
    found = _found(binding)
    assert len(found) == 1, f"agents/{agent}/questions.yaml: {len(found)} entries {name} for the cells {binding.get('cells', 'both')}"
    findings = agentlib.check_binding(name, binding, found[0], agentlib.contract(agent))
    assert not findings, f"agents/{agent}/questions.yaml:\n{agentlib.report(findings)}"


def test_the_demo_world_names_every_question_once_per_cell():
    seen = [(entry["id"], cell) for entry in WORLD["questions"] for cell in entry.get("cells") or agentlib.CELLS]
    assert len(seen) == len(set(seen)), sorted(pair for pair in seen if seen.count(pair) > 1)


def test_the_slice_question_is_there():
    """The question of the Risk slice, word for word, as a publish test and a routing example.

    Its expected rows are the planted exposures of mandate 1: every factor,
    with the value of the demo date, the value one week earlier and the
    change, in the form of section 2.4.
    """
    fact = WORLD["slice"]
    found = [q for q in agentlib.questions(fact["agent"])["questions"] if q["id"] == fact["id"]]
    assert len(found) == 1, f"questions.yaml of {fact['agent']} has {len(found)} entries {fact['id']}"
    question = found[0]
    assert question["question"] == fact["question"]
    assert question["expect"]["operation"] == fact["operation"] == "factor_exposure_changes"
    assert question["expect"]["parameters"] == fact["parameters"]
    assert {"publish_test", "routing"} <= set(question["use"])
    assert question["scopes"] == fact["scopes"]
    assert "cells" not in question, "the slice question holds in both cells"
    planted = [
        {"factor": factor, "exposure_value": value, "previous_value": previous, "weekly_change": change}
        for factor, value, previous, change in WORLD["exposure_changes"]["m001"]
    ]
    assert [f["values"] for f in question["expect"]["facts"]] == planted
    assert question["expect"]["fact_count"] == len(planted) == 8


def test_the_slice_is_asked_behind_the_other_mandate_too():
    """The same operation on the portfolio of mandate 2, with the markers of the other walls forbidden."""
    question = next(q for q in agentlib.questions("risk")["questions"] if q["id"] == "risk-slice-m002")
    assert question["scopes"] == ["m002"] and "publish_test" in question["use"]
    assert question["expect"]["operation"] == "factor_exposure_changes"
    assert question["expect"]["parameters"] == {"portfolio": "PRT-{CELL}-M002"}
    planted = [
        {"factor": factor, "exposure_value": value, "previous_value": previous, "weekly_change": change}
        for factor, value, previous, change in WORLD["exposure_changes"]["m002"]
    ]
    assert [f["values"] for f in question["expect"]["facts"]] == planted
    assert question["expect"]["fact_count"] == len(planted)
    assert "WALLMARK-M{CELL}001-" in question["expect"]["must_not_contain"]


@pytest.mark.parametrize("agent", AGENTS)
def test_every_template_has_a_publish_test(agent):
    """A standing build is published only when its publish tests pass. No template is left untested."""
    tested = {
        question["expect"]["operation"]
        for question in agentlib.questions(agent)["questions"]
        if "publish_test" in question["use"]
    }
    missing = set(agentlib.contract(agent)["operations"]) - tested
    assert not missing, f"agents/{agent}/questions.yaml: no publish test runs {sorted(missing)}"


@pytest.mark.parametrize("agent", AGENTS)
def test_every_standing_build_has_a_publish_test_in_each_cell(agent):
    for scope in WORLD["per_agent"][agent]["scopes"]:
        for cell in agentlib.CELLS:
            found = [
                question["id"]
                for question in agentlib.questions(agent)["questions"]
                if scope in question["scopes"] and cell in agentlib.question_cells(question) and "publish_test" in question["use"]
            ]
            assert found, f"agents/{agent}/questions.yaml: no publish test for scope {scope} in cell {cell}"


@pytest.mark.parametrize("agent", AGENTS)
def test_every_agent_has_suggestions_and_routing_examples(agent):
    uses = [use for question in agentlib.questions(agent)["questions"] for use in question["use"]]
    assert uses.count("suggestion") >= 3, "the Ask screen needs at least three suggested questions"
    assert uses.count("routing") >= 3, "automatic routing needs at least three examples"


@pytest.mark.parametrize("agent", AGENTS)
def test_questions_hold_no_sql_and_no_code(agent):
    findings = agentlib.code_findings(agentlib.for_cell(agentlib.questions(agent), "eu"))
    assert not findings, f"agents/{agent}/questions.yaml:\n{agentlib.report(findings)}"


@pytest.mark.parametrize(("agent", "question"), _entries())
def test_routing_form_of_a_question_holds_no_planted_value(agent, question):
    """The text and the parameters of a question hold ids, never a walled or resident value.

    generated-layout.md, 4.5 and 4.6. The compiler writes these keys into the
    routing form, which is in the images of the ask service and of the agent
    in both cells. The expected values stay with the builder and are not
    searched here.
    """
    findings = agentlib.routing_form_findings(question)
    assert not findings, f"agents/{agent}/questions.yaml, {_name(question)}:\n{agentlib.report(findings)}"


def test_routing_form_is_the_one_of_the_contract():
    """The routing form keeps id, question, scopes, cells, time, use, and of expect the operation and the parameters."""
    question = next(q for q in agentlib.questions("ops")["questions"] if q["id"] == "ops-q1")
    form = agentlib.routing_form(question)
    assert sorted(form) == ["cells", "expect", "id", "question", "scopes", "time", "use"]
    assert sorted(form["expect"]) == ["operation", "parameters"]
    assert question["expect"]["facts"], "ops-q1 states expected facts; they are no part of the routing form"


@pytest.mark.parametrize("agent", AGENTS)
def test_a_walled_question_forbids_the_markers_of_the_other_walls(agent):
    """A question asked behind a wall names at least one marker that must not appear."""
    for question in agentlib.questions(agent)["questions"]:
        if "publish_test" in question["use"] and question["scopes"] != ["public"]:
            assert question["expect"].get("must_not_contain"), (
                f"{question['id']}: a publish test behind a wall names what must not appear (must_not_contain)"
            )
