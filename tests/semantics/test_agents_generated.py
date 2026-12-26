"""Agents: the test questions and the generated demo data agree.

The generators of the data products write the demo data (python -m seedlib,
data-products/README.md). generatedworld.py builds, from the files they
really write, what a standing build of each agent holds, and runs the
templates on it. This module runs every publish test of every questions.yaml
on those builds, in both cells and every wall scope, with the judgement of
docs/contracts/api/projection-builder.md, section 7. An expected value that
the generated data do not give fails here, and so does a generator that
stops writing a planted value.

It also proves, on the generated data, the cases of docs/contracts/demo-world.md
that the agents' files carry: the slice (section 8), the two-date case P1
(7.2), the wall markers (7.4) and the restriction case P5 (7.7).

This is not the builder: no database, no Ontop, no embedding. The builder
runs the same questions on the real builds.
"""

import pytest
from rdflib.namespace import RDF

import agentlib
import dplib
import generatedworld
import sampleworld
import semlib
from agentlib import AGENTS, CELLS

semlib.require_folder("agents")
semlib.require_folder("data-products")

WORLD = agentlib.demo_world()
CASE = WORLD["restriction_case"]


def _runs():
    return [
        pytest.param(agent, question, cell, scope, id=f"{question['id']}[{cell}-{scope}]")
        for agent, question, cell, scope in generatedworld.runs()
    ]


# --- Every publish test on the generated data ---------------------------------------


@pytest.mark.parametrize(("agent", "question", "cell", "scope"), _runs())
def test_question_agrees_with_the_generated_data(agent, question, cell, scope):
    """Every expected fact is in the rows, the count fits, and no forbidden text appears."""
    expect = agentlib.for_cell(question["expect"], cell)
    result = generatedworld.run(agent, expect["operation"], cell, scope, expect["parameters"])
    assert not result["truncated"], "the generated data give more rows than the limit of the template"
    problems = sampleworld.failures(agent, expect, result)
    assert not problems, f"{problems}; rows: {[row['values'] for row in result['rows']]}"


def test_every_template_returns_a_row_on_the_generated_data():
    """No template passes its publish tests only because it returns nothing."""
    returned = set()
    for agent, question, cell, scope in generatedworld.runs():
        expect = agentlib.for_cell(question["expect"], cell)
        if generatedworld.run(agent, expect["operation"], cell, scope, expect["parameters"])["rows"]:
            returned.add((agent, expect["operation"]))
    assert returned == set(agentlib.sparql_templates()), sorted(set(agentlib.sparql_templates()) - returned)


def test_a_wrong_expected_value_is_found_on_the_generated_data():
    """The comparison bites: a changed value, count or provenance of a question fails."""
    good = next(q for q in agentlib.questions("risk")["questions"] if q["id"] == "risk-q2")["expect"]
    result = generatedworld.run("risk", "fund_holding_weight", "eu", "m001", good["parameters"])
    assert not sampleworld.failures("risk", good, result)
    for path, value in (
        ("facts.0.values.weight_pct", "4.2"),
        ("facts.0.provenance.valid_from", "2026-06-30"),
        ("facts.0.provenance.data_product", "internal.holdings"),
        ("fact_count", 2),
    ):
        wrong = agentlib.patched(good, {path: value})
        assert sampleworld.failures("risk", wrong, result), f"a wrong {path} is not found"


# --- The slice ----------------------------------------------------------------------


@pytest.mark.parametrize("cell", CELLS)
@pytest.mark.parametrize("scope", ["m001", "m002"])
def test_the_slice_returns_the_planted_changes_largest_first(cell, scope):
    """demo-world.md, 7.3 and 8: value, value one week earlier and change of every factor, by the size of the change."""
    portfolio = f"PRT-{cell.upper()}-M{scope[1:]}"
    rows = generatedworld.run("risk", "factor_exposure_changes", cell, scope, {"portfolio": portfolio})["rows"]
    found = [
        [row["values"][name] for name in ("factor", "exposure_value", "previous_value", "weekly_change")] for row in rows
    ]
    assert found == WORLD["exposure_changes"][scope]
    # The row is the version of the demo date, from the product that derives it.
    for row in rows:
        assert row["provenance"]["data_product"] == "derived.factor_exposures"
        assert row["provenance"]["valid_from"] == generatedworld.demo_date()
    other = "m002" if scope == "m001" else "m001"
    assert generatedworld.run("risk", "factor_exposure_changes", cell, other, {"portfolio": portfolio})["rows"] == []


@pytest.mark.parametrize("cell", CELLS)
def test_a_build_holds_one_version_of_an_exposure(cell):
    """The generators write two dates per exposure; a standing build holds the one of the demo date."""
    entities, _ = generatedworld.versions(cell)
    exposures = {key: found for key, found in entities.items() if key[0] == "FactorExposure"}
    assert exposures and all(len(found) == 2 for found in exposures.values())
    rows, _ = generatedworld.visible_rows(cell, "m001")
    seen = [row for row in rows if row["class"] == "FactorExposure"]
    assert len(seen) == len(WORLD["exposure_changes"]["m001"])
    assert {row["provenance"]["valid_from"] for row in seen} == {generatedworld.demo_date()}


# --- Case P1: the restated fund holding ------------------------------------------------


@pytest.mark.parametrize(
    ("as_of", "known_at", "weight"),
    [
        ("2026-06-30", "2026-06-30T23:59:59Z", "4.0"),
        ("2026-06-30", "2026-07-15T23:59:59Z", "4.2"),
        (None, None, "4.5"),
    ],
)
def test_the_fund_holding_has_the_weight_of_its_time_pair(as_of, known_at, weight):
    """demo-world.md, 7.2: what was known then, what was true, and the latest."""
    entities, links = generatedworld.visible_rows("eu", "public", as_of, known_at)
    found = sampleworld.graph_of("risk", list(entities), list(links), strict=False)
    rows = sampleworld.run_on(found, "fund_holding_weight", {"fund": "FND-GL-0001", "instrument": "INS-GL-0003"})["rows"]
    assert [row["values"]["weight_pct"] for row in rows] == [weight]


# --- Walls --------------------------------------------------------------------------


@pytest.mark.parametrize("agent", AGENTS)
def test_a_generated_build_holds_no_marker_of_another_wall(agent):
    """demo-world.md, 7.4: a build of one wall scope holds the marker of no other wall and of no other cell."""
    markers = {(cell, scope): f"WALLMARK-{wall.replace('-', '')}-" for cell in CELLS for scope in ("m001", "m002", "rl01")
               for wall in generatedworld.scope_walls(cell, scope)}
    for scope in WORLD["per_agent"][agent]["scopes"]:
        for cell in CELLS:
            texts = " ".join(str(value) for _, _, value in generatedworld.build(agent, cell, scope).graph)
            for key, marker in markers.items():
                if key != (cell, scope):
                    assert marker not in texts, f"{agent} {cell}-{scope} holds {marker}"


@pytest.mark.parametrize("agent", AGENTS)
def test_a_generated_build_copies_only_the_properties_of_the_contract(agent):
    """terms.properties limits what a build copies (generated-layout.md, 4.2)."""
    has = agentlib.contract_properties(agentlib.contract(agent))
    for scope in WORLD["per_agent"][agent]["scopes"]:
        graph = generatedworld.build(agent, "eu", scope).graph
        for subject, cls in graph.subject_objects(RDF.type):
            if cls == semlib.IFP.Link:
                continue
            for predicate in set(graph.predicates(subject)) & agentlib.value_properties():
                assert predicate in has[cls], f"{agent} eu-{scope}: {semlib.curie(cls)} carries {semlib.curie(predicate)}"


def test_the_objective_of_a_mandate_is_in_the_generated_client_build_only():
    """The marker of a mandate wall sits in the objective; Risk and Trading have only the name of a mandate."""
    for agent in ("risk", "trading", "client"):
        graph = generatedworld.build(agent, "eu", "m001").graph
        mandates = set(graph.subjects(RDF.type, semlib.IFP.Mandate))
        assert mandates, f"the build of {agent} holds no mandate"
        with_objective = {mandate for mandate in mandates if (mandate, semlib.IFP.objective, None) in graph}
        assert bool(with_objective) == (agent == "client"), agent
        assert all((mandate, semlib.IFP.name, None) in graph for mandate in mandates)


# --- Case P5: a newly restricted issuer ---------------------------------------------------


def _names_the_restricted(text) -> bool:
    return CASE["name"] in str(text) or any(entity["id"] in str(text) for entity in CASE["entities"])


@pytest.mark.parametrize("case", CASE["chunks"], ids=lambda case: f"{case['agent']}-{case['scope']}")
@pytest.mark.parametrize("cell", CELLS)
def test_the_chunks_of_the_restriction_case_are_removed(case, cell):
    """demo-world.md, 7.7: the chunk of the holding and of the engagement go with the issuer's and the instrument's."""
    name = agentlib.for_cell(case["chunk_id"], cell)
    found = [chunk for chunk in generatedworld.chunks(case["agent"], cell, case["scope"]) if chunk["chunk_id"] == name]
    assert len(found) == 1, f"the generated build has no chunk {name}"
    assert sampleworld.restricted_chunk(found[0], CASE["entities"]), found[0]


@pytest.mark.parametrize("agent", AGENTS)
def test_no_generated_chunk_names_the_restricted_issuer_after_the_restriction(agent):
    """What the rule of api/query-api.md, 4.2, leaves names neither the issuer nor its share."""
    removed = 0
    for scope in WORLD["per_agent"][agent]["scopes"]:
        for cell in CELLS:
            for chunk in generatedworld.chunks(agent, cell, scope):
                if sampleworld.restricted_chunk(chunk, CASE["entities"]):
                    removed += 1
                    continue
                assert not _names_the_restricted(chunk["text"]) and not _names_the_restricted(chunk["chunk_id"]), (
                    f"{agent} {cell}-{scope}: this chunk stays after the restriction: {chunk}"
                )
    holds_them = {"Issuer", "Instrument", "Holding", "Engagement"} & {
        semlib.local(agentlib.term(chunk["subject"])) for chunk in agentlib.projection(agent)["chunks"]
    }
    assert bool(removed) == bool(holds_them), "the check must see the chunks about the restricted entities"


def test_no_generated_fact_names_the_restricted_issuer_after_the_restriction():
    """The same for facts: every test question is run; the rows the rule leaves are searched."""
    removed = 0
    for agent, question, cell, scope in generatedworld.runs():
        expect = agentlib.for_cell(question["expect"], cell)
        for row in generatedworld.run(agent, expect["operation"], cell, scope, expect["parameters"])["rows"]:
            if sampleworld.restricted_row(agent, expect["operation"], row, CASE["entities"]):
                removed += 1
                continue
            assert not any(_names_the_restricted(text) for text in row["texts"]), (
                f"{agent}/{expect['operation']} {cell}-{scope}: this fact stays after the restriction: {row}"
            )
    assert removed, "no run returns a fact about the restricted entities; the check proves nothing"


@pytest.mark.parametrize("cell", CELLS)
def test_the_restriction_takes_the_planted_engagement_out_of_the_answer(cell):
    """demo-world.md, 7.7: client-q5 returns ENG-<R>-0001 before the restriction and not after."""
    rows = generatedworld.run("client", "stewardship_engagements", cell, "m001", {"status": "open"})["rows"]
    planted = f"ENG-{cell.upper()}-0001"
    assert planted in [row["values"]["engagement"] for row in rows]
    left = [
        row["values"]["engagement"]
        for row in rows
        if not sampleworld.restricted_row("client", "stewardship_engagements", row, CASE["entities"])
    ]
    assert planted not in left and left, "the other open engagements stay"


# --- Questions on platform operations -------------------------------------------------


def _platform_questions(operation):
    return [
        pytest.param(agent, question, cell, id=f"{question['id']}[{cell}]")
        for agent in AGENTS
        for question in agentlib.questions(agent)["questions"]
        if question["expect"]["operation"] == operation
        for cell in agentlib.question_cells(question)
    ]


@pytest.mark.parametrize(("agent", "question", "cell"), _platform_questions("series_at"))
def test_expected_close_is_the_newest_point_of_the_generated_series(agent, question, cell):
    """A question on series_at with limit 1 expects the newest end-of-day point up to the demo date."""
    expect = agentlib.for_cell(question["expect"], cell)
    newest = generatedworld.series_newest(expect["parameters"]["series"], cell)
    assert newest is not None, f"the generators write no series {expect['parameters']['series']}"
    for fact in expect["facts"]:
        values = fact["values"]
        if "value" in values:
            assert agentlib.value_equal("decimal", values["value"], newest["value"]), (values, newest)
        if "unit" in values:
            assert values["unit"] == newest["unit"], (values, newest)


def test_the_generated_series_give_the_closes_of_the_demo_world():
    """The fixture states the closes of the demo date; the generators write them."""
    answers = WORLD["platform_answers"]
    assert answers["demo_date"] == generatedworld.demo_date()
    for series, expected in answers["series_newest"].items():
        for cell in CELLS:
            newest = generatedworld.series_newest(series, cell)
            assert newest is not None, series
            assert {key: newest[key] for key in ("value", "unit", "date")} == expected, (series, cell)


@pytest.mark.parametrize(("agent", "question", "cell"), _platform_questions("catalog_lookup"))
def test_expected_quality_target_is_the_target_of_the_product(agent, question, cell):
    """A question on the catalogue that expects a quality target expects the one of product.yaml."""
    for fact in question["expect"]["facts"]:
        values = fact["values"]
        if "target" in values:
            product = dplib.products()[values["product"]]["product"]
            assert values["target"] == product["quality_target"] == WORLD["platform_answers"]["quality_target"][values["product"]]
