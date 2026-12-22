"""Agents: the test questions fit the contracts and the demo world.

docs/contracts/generated-layout.md, section 4.5, the compiler rules
unknown_operation and unknown_scope of section 8, and the question table of
docs/contracts/demo-world.md, section 8.
"""

import pytest

import agentlib
import sampleworld
import semlib
from agentlib import AGENTS

semlib.require_folder("agents")

WORLD = agentlib.demo_world()


def _specs(agent):
    return {operation: agentlib.template_spec(agent, operation) for operation in agentlib.template_names(agent)}


def _entries():
    return [(agent, question) for agent in AGENTS for question in agentlib.questions(agent)["questions"]]


@pytest.mark.parametrize("agent", AGENTS)
def test_agent_has_at_least_five_questions(agent):
    document = agentlib.questions(agent)
    assert document["agent"] == agent
    assert len(document["questions"]) >= 5, f"agents/{agent}/questions.yaml has fewer than five questions"
    with_answers = [q for q in document["questions"] if q["expect"]["facts"] or q["expect"].get("fact_count") is not None]
    assert len(with_answers) >= 5, f"agents/{agent}/questions.yaml: fewer than five questions state an expected answer"


@pytest.mark.parametrize("agent", AGENTS)
def test_question_ids_are_unique(agent):
    ids = [question["id"] for question in agentlib.questions(agent)["questions"]]
    assert len(ids) == len(set(ids)), f"an id is used twice: {sorted(i for i in ids if ids.count(i) > 1)}"


@pytest.mark.parametrize(("agent", "question"), _entries(), ids=lambda value: value["id"] if isinstance(value, dict) else value)
def test_question_names_what_exists(agent, question):
    """Operation, wall scopes, parameters and columns exist; the counts fit; a publish test expects something."""
    findings = agentlib.check_question(agent, question, agentlib.contract(agent), _specs(agent))
    assert not findings, f"agents/{agent}/questions.yaml:\n{agentlib.report(findings)}"


@pytest.mark.parametrize("name", sorted(WORLD["questions"]))
def test_question_of_the_demo_world_is_there(name):
    """Every question of demo-world.md, section 8: operation, parameters, scopes, cells and expected facts."""
    expected = WORLD["questions"][name]
    found = [q for q in agentlib.questions(expected["agent"])["questions"] if q["id"] == name]
    assert found, f"agents/{expected['agent']}/questions.yaml lacks {name}"
    findings = agentlib.check_binding(name, expected, found[0], agentlib.contract(expected["agent"]))
    assert not findings, f"agents/{expected['agent']}/questions.yaml:\n{agentlib.report(findings)}"


def test_the_slice_question_is_there():
    """The question of the Risk slice, word for word, as a publish test and a routing example."""
    fact = WORLD["slice"]
    found = [q for q in agentlib.questions(fact["agent"])["questions"] if q["id"] == fact["id"]]
    assert found, f"questions.yaml of {fact['agent']} lacks {fact['id']}"
    question = found[0]
    assert question["question"] == fact["question"]
    assert question["expect"]["operation"] == fact["operation"]
    assert question["expect"]["parameters"] == fact["parameters"]
    assert {"publish_test", "routing"} <= set(question["use"])
    assert question["scopes"] == ["m001"]
    assert question["expect"]["fact_count"] == len(question["expect"]["facts"]) == 8
    findings = agentlib.check_binding(fact["id"], fact, question, agentlib.contract(fact["agent"]))
    assert not findings, agentlib.report(findings)


# Templates without a publish test, with the reason. A publish test needs a
# planted value to expect; one that expects nothing passes on any build. Each
# of these is run on sample rows instead (fixtures/agents/sample_world.yaml,
# "probes") and has a routing example. Take a line out when the demo world
# plants a value for it.
NO_PUBLISH_TEST = {
    "research/issuer_macro_sensitivities": "the demo world plants no sensitivity of an issuer",
    "client/stewardship_engagements": "the demo world fixes the status of no engagement",
}


@pytest.mark.parametrize("agent", AGENTS)
def test_every_template_has_a_publish_test(agent):
    """A standing build is published only when its publish tests pass. No template is left untested."""
    tested = {
        question["expect"]["operation"]
        for question in agentlib.questions(agent)["questions"]
        if "publish_test" in question["use"]
    }
    excused = {name.split("/")[1] for name in NO_PUBLISH_TEST if name.split("/")[0] == agent}
    missing = set(agentlib.contract(agent)["operations"]) - tested - excused
    assert not missing, f"agents/{agent}/questions.yaml: no publish test runs {sorted(missing)}"
    assert not excused & tested, f"{sorted(excused & tested)} has a publish test now: take it out of NO_PUBLISH_TEST"


@pytest.mark.parametrize("name", sorted(NO_PUBLISH_TEST))
def test_template_without_a_publish_test_is_checked_another_way(name):
    """It exists, it has a routing example, and a probe runs it on sample rows."""
    agent, operation = name.split("/")
    assert operation in agentlib.contract(agent)["operations"], f"{name} is not a template"
    routed = [
        question["id"]
        for question in agentlib.questions(agent)["questions"]
        if question["expect"]["operation"] == operation and "routing" in question["use"]
    ]
    assert routed, f"{name}: no routing example"
    probes = [
        probe
        for probe in sampleworld.world()["probes"]
        if (probe["agent"], probe["operation"]) == (agent, operation) and probe["row_count"] > 0
    ]
    assert probes, f"{name}: no probe returns a row on the sample world"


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


@pytest.mark.parametrize("agent", AGENTS)
def test_a_walled_question_forbids_the_markers_of_the_other_walls(agent):
    """A question asked behind a wall names at least one marker that must not appear."""
    for question in agentlib.questions(agent)["questions"]:
        if "publish_test" in question["use"] and question["scopes"] != ["public"]:
            assert question["expect"].get("must_not_contain"), (
                f"{question['id']}: a publish test behind a wall names what must not appear (must_not_contain)"
            )
