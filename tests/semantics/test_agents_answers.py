"""Agents: each template, run on a sample world, gives the expected answer.

The sample world (fixtures/agents/sample_world.yaml, sampleworld.py) holds the
planted cases of docs/contracts/demo-world.md, section 7. Every publish test
of every questions.yaml is run on it with rdflib: the template is filled with
the parameters of the question and its rows are compared with the expected
facts, the way a publish test of the builder compares them
(docs/contracts/generated-layout.md, 4.5): values as text, by column name.

This proves that a template and its expected answer agree. It does not prove
the real builds: the builder runs the same questions on the real data.
"""

import pytest

import agentlib
import sampleworld
import semlib
from agentlib import AGENTS, CELLS

semlib.require_folder("agents")


def _runs():
    out = []
    for agent in AGENTS:
        contract = agentlib.contract(agent)
        for question in agentlib.questions(agent)["questions"]:
            if "publish_test" not in question["use"] or question["expect"]["operation"] not in contract["operations"]:
                continue
            for cell in agentlib.question_cells(question):
                for scope in question["scopes"]:
                    out.append(pytest.param(agent, question, cell, scope, id=f"{question['id']}[{cell}-{scope}]"))
    return out


def _texts(result):
    for row in result["rows"]:
        yield from (value for value in row["values"].values())
        yield row["statement"]
        yield row["label"]


@pytest.mark.parametrize(("agent", "question", "cell", "scope"), _runs())
def test_publish_test_gives_the_expected_facts(agent, question, cell, scope):
    expect = agentlib.for_cell(question["expect"], cell)
    result = sampleworld.run(agent, expect["operation"], cell, scope, expect["parameters"])
    assert not result["truncated"], "the sample world gives more rows than the limit of the template"
    rows = result["rows"]
    for fact in expect["facts"]:
        assert any(sampleworld.matches(fact["values"], row) for row in rows), (
            f"no row holds {fact['values']}; rows: {[row['values'] for row in rows]}"
        )
    if "fact_count" in expect:
        assert len(rows) == expect["fact_count"], f"{len(rows)} rows: {[row['values'] for row in rows]}"
    for forbidden in expect.get("must_not_contain", []):
        hits = [text for text in _texts(result) if forbidden in text]
        assert not hits, f"the forbidden text {forbidden!r} is in {hits}"
    for row in rows:
        assert row["subject"], "a row has no subject"
        assert "{" not in row["statement"] and row["statement"].strip(), row["statement"]


def _probes():
    return [
        pytest.param(probe, cell, id=f"{probe['id']}[{cell}]")
        for probe in sampleworld.world()["probes"]
        for cell in CELLS
    ]


@pytest.mark.parametrize(("probe", "cell"), _probes())
def test_template_without_a_planted_case_returns_its_sample_row(probe, cell):
    """Two templates have no planted case in the demo world. They are run on sample rows."""
    probe = agentlib.for_cell(probe, cell)
    result = sampleworld.run(probe["agent"], probe["operation"], cell, probe["scope"], probe["parameters"])
    for expected in probe["rows"]:
        assert any(sampleworld.matches(expected, row) for row in result["rows"]), [row["values"] for row in result["rows"]]
    assert len(result["rows"]) == probe["row_count"]


def test_every_template_returns_a_row_somewhere():
    """A template that never returns a row on the sample world is not checked at all."""
    seen = set()
    for param in _runs():
        agent, question, cell, scope = param.values
        expect = agentlib.for_cell(question["expect"], cell)
        if sampleworld.run(agent, expect["operation"], cell, scope, expect["parameters"])["rows"]:
            seen.add((agent, expect["operation"]))
    for param in _probes():
        probe, cell = param.values
        probe = agentlib.for_cell(probe, cell)
        if sampleworld.run(probe["agent"], probe["operation"], cell, probe["scope"], probe["parameters"])["rows"]:
            seen.add((probe["agent"], probe["operation"]))
    missing = sorted(set(agentlib.all_templates()) - seen)
    assert not missing, f"no question and no probe makes these templates return a row: {missing}"


@pytest.mark.parametrize("cell", CELLS)
def test_slice_lists_the_exposures_largest_first(cell):
    """The slice: eight exposures of the mandate portfolio, the largest size first."""
    portfolio = f"PRT-{cell.upper()}-M001"
    result = sampleworld.run("risk", "portfolio_factor_exposures", cell, "m001", {"portfolio": portfolio})
    found = [(row["values"]["factor"], row["values"]["exposure_value"]) for row in result["rows"]]
    assert found == [
        ("FAC-VALUE", "0.42"),
        ("FAC-MOMENTUM", "-0.31"),
        ("FAC-SIZE", "0.18"),
        ("FAC-GROWTH", "0.09"),
        ("FAC-QUALITY", "0.07"),
        ("FAC-LOWVOL", "-0.05"),
        ("FAC-YIELD", "0.03"),
        ("FAC-LIQUIDITY", "-0.02"),
    ]
    first = result["rows"][0]
    assert first["values"]["portfolio"] == portfolio
    assert first["statement"].endswith("has an exposure of 0.42 to the factor Stand-in Value Factor.")


@pytest.mark.parametrize("cell", CELLS)
@pytest.mark.parametrize(("scope", "large", "other"), [("m001", "3", "17"), ("m002", "6", "14")])
def test_holding_totals_counts_the_weight_bands(cell, scope, large, other):
    """The cross-region total: one row per weight band, with the size of the group."""
    result = sampleworld.run("risk", "holding_totals", cell, scope, {})
    found = {row["values"]["weight_band"]: row["values"] for row in result["rows"]}
    assert set(found) == {"large", "other"}
    assert found["large"]["holding_count"] == found["large"]["group_size"] == large
    assert found["other"]["holding_count"] == found["other"]["group_size"] == other
    for row in result["rows"]:
        assert "PRT-" not in row["statement"] and "HLD-" not in row["statement"], "a total names no record"


def test_holding_totals_leaves_the_public_fund_out():
    """Only the mandate portfolio is counted, not the public fund the Risk view also holds."""
    for cell in CELLS:
        result = sampleworld.run("risk", "holding_totals", cell, "m001", {})
        assert sum(int(row["values"]["holding_count"]) for row in result["rows"]) == 20


CASE = agentlib.demo_world()["restrictable"]["case"]


def _names_the_restricted(text) -> bool:
    return CASE["name"] in str(text) or any(entity["id"] in str(text) for entity in CASE["entities"])


@pytest.mark.parametrize("agent", AGENTS)
def test_no_chunk_names_a_restricted_entity_that_is_not_its_subject(agent):
    """Case P5 of the demo world: after the restriction no chunk about the issuer or its share is left.

    The query API removes a chunk only when its subject is restricted
    (api/query-api.md, 4.2). So a chunk about another subject must not name
    the restricted issuer or instrument, in its text or in its id.
    """
    removed = 0
    for scope in agentlib.demo_world()["per_agent"][agent]["scopes"]:
        for cell in CELLS:
            for chunk in sampleworld.chunks(agent, cell, scope):
                assert "{" not in chunk["text"], chunk
                if sampleworld.restricted_chunk(chunk, CASE["entities"]):
                    removed += 1
                    continue
                assert not _names_the_restricted(chunk["text"]) and not _names_the_restricted(chunk["subject_id"]), (
                    f"{agent} {cell}-{scope}: this chunk stays after the restriction: {chunk}"
                )
    holds_them = {"Issuer", "Instrument"} & {
        semlib.local(agentlib.term(chunk["subject"])) for chunk in agentlib.projection(agent)["chunks"]
    }
    assert bool(removed) == bool(holds_them), "the check must see the chunks of the restricted entities themselves"


def test_no_fact_names_a_restricted_entity_after_the_restriction():
    """Case P5 for facts: what the restriction rule leaves does not name the issuer or its share.

    Every publish test and every probe is run on the sample world. The facts
    the rule removes are taken out; the others are searched.
    """
    runs = [(p.values[0], p.values[1]["expect"], p.values[2], p.values[3]) for p in _runs()]
    runs += [(p.values[0]["agent"], p.values[0], p.values[1], p.values[0]["scope"]) for p in _probes()]
    removed = 0
    for agent, call, cell, scope in runs:
        call = agentlib.for_cell(call, cell)
        for row in sampleworld.run(agent, call["operation"], cell, scope, call["parameters"])["rows"]:
            if sampleworld.restricted_row(agent, call["operation"], row, CASE["entities"]):
                removed += 1
                continue
            texts = [*row["values"].values(), row["statement"], row["label"], row["subject"]]
            assert not any(_names_the_restricted(text) for text in texts), (
                f"{agent}/{call['operation']} {cell}-{scope}: this fact stays after the restriction: {row}"
            )
    assert removed, "no run returns a fact about the restricted entities; the check proves nothing"


@pytest.mark.parametrize("agent", AGENTS)
def test_a_build_holds_no_marker_of_another_wall(agent):
    """The sample builds follow the wall rule: nothing of another wall or cell is in a view."""
    markers = {
        ("eu", "m001"): "WALLMARK-MEU001-",
        ("eu", "m002"): "WALLMARK-MEU002-",
        ("eu", "rl01"): "WALLMARK-RLEU01-",
        ("us", "m001"): "WALLMARK-MUS001-",
        ("us", "m002"): "WALLMARK-MUS002-",
        ("us", "rl01"): "WALLMARK-RLUS01-",
    }
    for scope in agentlib.demo_world()["per_agent"][agent]["scopes"]:
        for cell in CELLS:
            text = sampleworld.build_graph(agent, cell, scope).serialize(format="nt")
            for (other_cell, other_scope), marker in markers.items():
                if (other_cell, other_scope) != (cell, scope):
                    assert marker not in text, f"{agent} {cell}-{scope} holds {marker}"
            other = "US" if cell == "eu" else "EU"
            assert f"RESMARK-{other}-" not in text
