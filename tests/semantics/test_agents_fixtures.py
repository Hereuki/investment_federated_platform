"""Agents: the checks find every mistake they are meant to find.

fixtures/agents/bad_cases.yaml holds source files with one mistake each. A
check that passes one of them is broken. Each case must be found, with the
right code, and with no other code. A case marked "good" is the right twin
of the case before it: the check must let it pass, so the mistake and
nothing else is what the check sees.

The fixture files themselves are checked against a schema
(schemas/agents_fixtures.yaml).
"""

import jsonschema
import pytest

import agentlib
import sampleworld
import semlib
from agentlib import FIXTURES, HERE

semlib.require_folder("agents")

FIXTURE_SCHEMAS = semlib.load_yaml(HERE / "schemas" / "agents_fixtures.yaml")
CASES = agentlib.load(FIXTURES / "bad_cases.yaml")
SCHEMAS = agentlib.schemas("agents.yaml")
ROW_CAP = agentlib.demo_world()["build_row_cap"]


def _params(group):
    return [pytest.param(case, id=case["case"].replace(" ", "_")) for case in CASES[group]["cases"]]


# --- The fixture files --------------------------------------------------------


@pytest.mark.parametrize("name", sorted(FIXTURE_SCHEMAS))
def test_fixture_file_has_the_right_form(name):
    schema = FIXTURE_SCHEMAS[name]
    jsonschema.Draft202012Validator.check_schema(schema)
    document = agentlib.load(HERE / name)
    errors = sorted(jsonschema.Draft202012Validator(schema).iter_errors(document), key=lambda e: [str(p) for p in e.path])
    assert not errors, "\n".join(f"{name}: {'/'.join(map(str, e.path))}: {e.message}" for e in errors)
    if not name.endswith("bad_cases.yaml"):  # that file holds numbers as mistakes
        assert not agentlib.float_paths(document), f"{name}: write a decimal number as text: {agentlib.float_paths(document)}"


def test_every_yaml_fixture_has_a_schema():
    found = {path.relative_to(HERE).as_posix() for path in FIXTURES.rglob("*.yaml")}
    assert found == set(FIXTURE_SCHEMAS), sorted(found ^ set(FIXTURE_SCHEMAS))


@pytest.mark.parametrize("name", ["agents.yaml", "systems.yaml"])
def test_schemas_of_the_source_files_are_valid_schemas(name):
    for key, schema in agentlib.schemas(name).items():
        jsonschema.Draft202012Validator.check_schema(schema)
        assert schema.get("additionalProperties") is False, f"{name}: {key} must refuse keys it does not know"


def test_the_sample_world_follows_the_ontology():
    """Building every sample graph raises on a property or a link the ontology does not have."""
    for agent in agentlib.AGENTS:
        for cell in agentlib.CELLS:
            for scope in agentlib.demo_world()["per_agent"][agent]["scopes"]:
                assert len(sampleworld.build_graph(agent, cell, scope)) > 0


def test_a_key_written_twice_is_refused():
    with pytest.raises(Exception, match="written twice"):
        agentlib.load_text("operations: [a]\noperations: [b]\n")


# --- Templates ------------------------------------------------------------------


def _template_case(group, case):
    base = CASES[group]["base"]
    agent, operation = base["agent"], base["operation"]
    text = agentlib.template_text(agent, operation)
    if "replace" in case:
        old, new = case["replace"]
        assert old in text, f"the case replaces a text the good template does not have: {old!r}"
        text = text.replace(old, new)
    if "rq" in case:
        text = case["rq"]
    spec = agentlib.patched(agentlib.template_spec(agent, operation), case.get("set"), case.get("drop"))
    return agentlib.check_template(operation, text, spec, agentlib.contract(agent))


@pytest.mark.parametrize("group", ["templates", "aggregates", "narrowed", "links"])
def test_the_good_template_of_the_cases_passes(group):
    assert not _template_case(group, {})


def test_every_good_case_expects_nothing():
    """A case marked good expects no finding, and no other case expects none."""
    groups = [CASES[name]["cases"] for name in CASES if isinstance(CASES[name], dict)]
    for case in [case for cases in groups for case in cases]:
        assert bool(case.get("good")) == (case["expect"] == []), case["case"]


@pytest.mark.parametrize("case", _params("templates"))
def test_bad_template_is_refused(case):
    findings = _template_case("templates", case)
    assert agentlib.codes(findings) == set(case["expect"]), agentlib.report(findings)


@pytest.mark.parametrize("case", _params("aggregates"))
def test_bad_aggregate_is_refused(case):
    findings = _template_case("aggregates", case)
    assert agentlib.codes(findings) == set(case["expect"]), agentlib.report(findings)


@pytest.mark.parametrize("case", _params("links"))
def test_bad_link_pattern_is_refused(case):
    findings = _template_case("links", case)
    assert agentlib.codes(findings) == set(case["expect"]), agentlib.report(findings)


@pytest.mark.parametrize("case", _params("narrowed"))
def test_a_property_the_contract_leaves_out_is_refused(case):
    """terms.properties narrows a class: a template reads only what the contract has for it (section 4.2)."""
    findings = _template_case("narrowed", case)
    assert agentlib.codes(findings) == set(case["expect"]), agentlib.report(findings)


# --- Projections, contracts, questions ------------------------------------------------


@pytest.mark.parametrize("case", _params("projections"))
def test_bad_projection_is_refused(case):
    agent = CASES["projections"]["base"]["agent"]
    spec = agentlib.patched(agentlib.projection(agent), case.get("set"), case.get("drop"))
    findings = agentlib.check_projection(spec, ROW_CAP)
    assert agentlib.codes(findings) == set(case["expect"]), agentlib.report(findings)


def _operations_found(agent):
    found = {}
    for path in (agentlib.agent_dir(agent) / "templates").iterdir():
        found.setdefault(path.stem, set()).add(path.suffix)
    return found


@pytest.mark.parametrize("case", _params("contracts"))
def test_bad_contract_is_refused(case):
    agent = CASES["contracts"]["base"]["agent"]
    document = agentlib.patched(agentlib.contract(agent), case.get("set"), case.get("drop"))
    findings = agentlib.check_contract(agent, document, _operations_found(agent))
    assert agentlib.codes(findings) == set(case["expect"]), agentlib.report(findings)


def test_a_contract_term_missing_from_the_projection_is_found():
    spec = agentlib.patched(agentlib.projection("risk"), drop=["nodes.9", "edges.8"])
    findings = agentlib.check_projection_serves("risk", spec, agentlib.contract("risk"))
    assert agentlib.codes(findings) == {"term_outside_projection", "demo_world"}, agentlib.report(findings)


@pytest.mark.parametrize("case", _params("serves"))
def test_a_projection_that_leaves_its_contract_is_refused(case):
    """A projection lists no term outside its contract, and a chunk reads no property a build does not copy."""
    agent = CASES["serves"]["base"]["agent"]
    assert not agentlib.check_projection_serves(agent, agentlib.projection(agent), agentlib.contract(agent))
    spec = agentlib.patched(agentlib.projection(agent), case.get("set"), case.get("drop"))
    assert not agentlib.check_projection(spec, ROW_CAP), "the case must be wrong for check_projection_serves only"
    findings = agentlib.check_projection_serves(agent, spec, agentlib.contract(agent))
    assert agentlib.codes(findings) == set(case["expect"]), agentlib.report(findings)


def _question_case(group, case):
    base = CASES[group]["base"]
    agent = base["agent"]
    good = next(q for q in agentlib.questions(agent)["questions"] if q["id"] == base["id"])
    specs = {name: agentlib.template_spec(agent, name) for name in agentlib.template_names(agent)}
    queries = {name: agentlib.template_text(agent, name) for name in agentlib.template_names(agent)}
    assert not agentlib.check_question(agent, good, agentlib.contract(agent), specs, queries)
    question = agentlib.patched(good, case.get("set"), case.get("drop"))
    return agentlib.check_question(agent, question, agentlib.contract(agent), specs, queries)


@pytest.mark.parametrize("case", _params("questions"))
def test_bad_question_is_refused(case):
    findings = _question_case("questions", case)
    assert agentlib.codes(findings) == set(case["expect"]), agentlib.report(findings)


@pytest.mark.parametrize("case", _params("total_questions"))
def test_bad_question_on_a_total_is_refused(case):
    findings = _question_case("total_questions", case)
    assert agentlib.codes(findings) == set(case["expect"]), agentlib.report(findings)


@pytest.mark.parametrize("case", [pytest.param(c, id=c["case"].replace(" ", "_")) for c in CASES["question_ids"]])
def test_an_id_twice_in_one_cell_is_refused(case):
    """One id may stand in two entries only when their cells do not overlap (section 4.5)."""
    findings = agentlib.check_question_ids({"questions": case["entries"]})
    assert agentlib.codes(findings) == set(case["expect"]), agentlib.report(findings)


@pytest.mark.parametrize("case", _params("binding"))
def test_question_that_says_less_than_the_demo_world_is_refused(case):
    """The expected facts of demo-world.md, section 8, cannot be taken out of a questions.yaml."""
    base = CASES["binding"]["base"]
    agent, name = base["agent"], base["id"]
    binding = next(entry for entry in agentlib.demo_world()["questions"] if entry["id"] == name)
    good = next(q for q in agentlib.questions(agent)["questions"] if q["id"] == name)
    assert not agentlib.check_binding(name, binding, good, agentlib.contract(agent))
    question = agentlib.patched(good, case.get("set"), case.get("drop"))
    findings = agentlib.check_binding(name, binding, question, agentlib.contract(agent))
    assert agentlib.codes(findings) == set(case["expect"]), agentlib.report(findings)


def test_every_question_of_the_demo_world_states_what_it_expects():
    """The fixture itself: each binding question names facts or a count."""
    for binding in agentlib.demo_world()["questions"]:
        assert binding["facts"] or "fact_count" in binding, f"demo_world.yaml: {binding['id']} expects nothing"


@pytest.mark.parametrize("case", _params("routing"))
def test_planted_value_in_the_routing_form_of_a_question_is_found(case):
    """A resident or walled value in a question text or a parameter is found; among the expected values it is not."""
    base = CASES["routing"]["base"]
    good = next(
        q
        for q in agentlib.questions(base["agent"])["questions"]
        if q["id"] == base["id"] and agentlib.question_cells(q) == base["cells"]
    )
    assert not agentlib.routing_form_findings(good)
    question = agentlib.patched(good, case.get("set"), case.get("drop"))
    findings = agentlib.routing_form_findings(question)
    assert agentlib.codes(findings) == set(case["expect"]), agentlib.report(findings)


@pytest.mark.parametrize("case", [pytest.param(c, id=c["text"][:40].replace(" ", "_")) for c in CASES["planted"]])
def test_planted_value_in_a_text_is_found(case):
    """Walled markers, names and numbers are found; a number inside a longer one is not."""
    findings = agentlib.planted_findings(case["text"], whole_markers_only=case.get("page", False))
    assert bool(findings) == case["found"], agentlib.report(findings) or "nothing found"
    assert agentlib.codes(findings) <= {"planted_value"}


# --- The form of a file -------------------------------------------------------------------


@pytest.mark.parametrize("case", [pytest.param(c, id=c["case"].replace(" ", "_")) for c in CASES["schemas"]])
def test_file_with_the_wrong_form_is_refused(case):
    good = agentlib.load(agentlib.AGENTS_DIR / case["file"])
    assert not agentlib.schema_findings(good, SCHEMAS[case["schema"]])
    findings = agentlib.schema_findings(agentlib.patched(good, case.get("set"), case.get("drop")), SCHEMAS[case["schema"]])
    assert findings, f"the schema {case['schema']} lets this through: {case['case']}"


@pytest.mark.parametrize("case", [pytest.param(c, id=c["text"][:30].replace(" ", "_")) for c in CASES["texts"]])
def test_sql_and_code_in_a_text_are_found(case):
    findings = agentlib.code_findings({"text": case["text"]})
    assert agentlib.codes(findings) == set(case["expect"]), agentlib.report(findings)


def test_a_refused_parameter_value_never_reaches_the_query():
    """The encoders of section 4.4: a value that is not an id cannot become part of the query."""
    spec = agentlib.template_spec("risk", "portfolio_factor_exposures")
    for value in ["PRT-EU-M001> ?p ?o } #", "a b", "", "x" * 65, 7, None]:
        with pytest.raises(ValueError):
            agentlib.fill(agentlib.template_text("risk", "portfolio_factor_exposures"), spec, {"portfolio": value})
    enum = agentlib.template_spec("client", "stewardship_engagements")
    with pytest.raises(ValueError):
        agentlib.fill(agentlib.template_text("client", "stewardship_engagements"), enum, {"status": 'open" || true || "'})
