"""Agents: each template, run on a sample world, gives the expected answer.

The sample world (fixtures/agents/sample_world.yaml, sampleworld.py) holds the
planted cases of docs/contracts/demo-world.md, section 7. Every publish test
of every questions.yaml is run on it with rdflib: the template is filled with
the parameters of the question and its rows are judged the way a publish test
of the builder judges them (docs/contracts/generated-layout.md, 4.5, and
docs/contracts/api/projection-builder.md, section 7): values by column type,
"contains", the provenance, the count, and the texts that must not appear.

This proves that a template and its expected answer agree. The same entries
are run on the files the generators really write in test_agents_generated.py.
Neither proves the real builds: the builder runs the same questions there.
"""

import pytest
from rdflib.namespace import RDF

import agentlib
import sampleworld
import semlib
from agentlib import AGENTS, CELLS

semlib.require_folder("agents")

WORLD = agentlib.demo_world()


def _runs():
    out = []
    for agent in AGENTS:
        contract = agentlib.contract(agent)
        for question in agentlib.questions(agent)["questions"]:
            if "publish_test" not in question["use"] or question["expect"]["operation"] not in contract["operations"]:
                continue
            # Traversal and algorithm templates have no SPARQL form to run on the sample world
            # (generatedworld.runs says where their answers are checked).
            if agentlib.template_kind(agent, question["expect"]["operation"]) in agentlib.NEO4J_ONLY_KINDS:
                continue
            for cell in agentlib.question_cells(question):
                for scope in question["scopes"]:
                    out.append(pytest.param(agent, question, cell, scope, id=f"{question['id']}[{cell}-{scope}]"))
    return out


@pytest.mark.parametrize(("agent", "question", "cell", "scope"), _runs())
def test_publish_test_gives_the_expected_facts(agent, question, cell, scope):
    expect = agentlib.for_cell(question["expect"], cell)
    result = sampleworld.run(agent, expect["operation"], cell, scope, expect["parameters"])
    assert not result["truncated"], "the sample world gives more rows than the limit of the template"
    problems = sampleworld.failures(agent, expect, result)
    assert not problems, f"{problems}; rows: {[row['values'] for row in result['rows']]}"
    total = agentlib.template_spec(agent, expect["operation"])["aggregate"]
    for row in result["rows"]:
        assert (row["subject"] is None) == total, "a fact has a subject; a total has none"
        assert "{" not in row["statement"] and row["statement"].strip(), row["statement"]
        assert "{" not in row["label"] and row["label"].strip(), row["label"]


def _probes():
    return [
        pytest.param(probe, cell, id=f"{probe['id']}[{cell}]")
        for probe in sampleworld.world()["probes"]
        for cell in CELLS
    ]


@pytest.mark.parametrize(("probe", "cell"), _probes())
def test_probe_returns_its_sample_rows(probe, cell):
    """Runs no test question makes: an answer about another entity, a fixed number of rows."""
    probe = agentlib.for_cell(probe, cell)
    result = sampleworld.run(probe["agent"], probe["operation"], cell, probe["scope"], probe["parameters"])
    for expected in probe["rows"]:
        assert any(sampleworld.matches(probe["agent"], probe["operation"], expected, row) for row in result["rows"]), [
            row["values"] for row in result["rows"]
        ]
    assert len(result["rows"]) == probe["row_count"]


def test_every_template_returns_a_row_somewhere():
    """A template that never returns a row on the sample world is not checked at all."""
    seen = set()
    for param in _runs():
        agent, question, cell, scope = param.values
        expect = agentlib.for_cell(question["expect"], cell)
        if sampleworld.run(agent, expect["operation"], cell, scope, expect["parameters"])["rows"]:
            seen.add((agent, expect["operation"]))
    missing = sorted(set(agentlib.sparql_templates()) - seen)
    assert not missing, f"no publish test makes these templates return a row: {missing}"


@pytest.mark.parametrize("cell", CELLS)
@pytest.mark.parametrize("scope", ["m001", "m002"])
def test_slice_lists_the_exposures_with_the_largest_change_first(cell, scope):
    """The slice: eight exposures with their value a week earlier and the change, largest change first."""
    portfolio = f"PRT-{cell.upper()}-M{scope[1:]}"
    result = sampleworld.run("risk", "factor_exposure_changes", cell, scope, {"portfolio": portfolio})
    found = [
        [row["values"][name] for name in ("factor", "exposure_value", "previous_value", "weekly_change")]
        for row in result["rows"]
    ]
    assert found == WORLD["exposure_changes"][scope]
    assert all(row["values"]["portfolio"] == portfolio for row in result["rows"])
    if scope == "m001":
        assert result["rows"][0]["statement"].endswith(
            "to the factor Stand-in Momentum Factor changed by -0.12 over the week, from -0.19 to -0.31."
        )
        # A change of zero is written with its scale and without a sign.
        assert result["rows"][-1]["values"]["weekly_change"] == "0.00"


@pytest.mark.parametrize("cell", CELLS)
@pytest.mark.parametrize("scope", ["m001", "m002"])
def test_current_exposures_come_largest_size_first(cell, scope):
    """portfolio_factor_exposures: the same eight exposures, by the size of the current value."""
    portfolio = f"PRT-{cell.upper()}-M{scope[1:]}"
    result = sampleworld.run("risk", "portfolio_factor_exposures", cell, scope, {"portfolio": portfolio})
    found = [(row["values"]["factor"], row["values"]["exposure_value"]) for row in result["rows"]]
    planted = [(factor, value) for factor, value, _, _ in WORLD["exposure_changes"][scope]]
    assert found == sorted(planted, key=lambda item: (-abs(float(item[1])), item[0]))


def test_a_build_holds_the_later_version_of_an_exposure_only():
    """Two versions of each exposure are in the sample world; a build shows the one of the demo date."""
    graph = sampleworld.build_graph("risk", "eu", "m001")
    exposure = sampleworld.entity("FactorExposure", "FEX-PRT-EU-M001-FAC-VALUE")
    assert [str(value) for value in graph.objects(exposure, semlib.IFP.exposureValue)] == ["0.42"]
    assert [str(value) for value in graph.objects(exposure, semlib.IFP.previousExposureValue)] == ["0.37"]
    for mandate in sampleworld.world()["cells"]["eu"]["mandates"].values():
        for factor, row in mandate["exposures"].items():
            change = agentlib.fixed(float(row["value"]) - float(row["previous"]), 2)
            assert row["change"] == change, f"sample_world.yaml: the change of {factor} is not value minus previous"


@pytest.mark.parametrize("cell", CELLS)
@pytest.mark.parametrize(("scope", "large", "other"), [("m001", "3", "17"), ("m002", "6", "14")])
def test_holding_totals_counts_the_weight_bands(cell, scope, large, other):
    """The cross-region total: one row per weight band, with the size of the group."""
    result = sampleworld.run("risk", "holding_totals", cell, scope, {})
    found = {row["values"]["weight_band"]: row["values"] for row in result["rows"]}
    assert set(found) == {"large", "other"}
    assert found["large"]["holding_count"] == found["large"]["group_size"] == large
    assert found["other"]["holding_count"] == found["other"]["group_size"] == other


@pytest.mark.parametrize("cell", CELLS)
@pytest.mark.parametrize("scope", ["m001", "m002"])
def test_a_total_names_no_entity_and_no_record(cell, scope):
    """What may cross to the other cell holds a band, two counts and nothing else."""
    spec = agentlib.template_spec("risk", "holding_totals")
    values = set(spec["result"]["columns"][0]["values"])
    result = sampleworld.run("risk", "holding_totals", cell, scope, {})
    assert result["rows"]
    for row in result["rows"]:
        assert row["subject"] is None and row["provenance"] == {}
        assert set(row["values"]) == {"weight_band", "holding_count", "group_size"}
        assert row["values"]["weight_band"] in values
        assert row["label"] == f"Weight band {row['values']['weight_band']}"
        for text in row["texts"]:
            assert "https://" not in text and not any(mark in text for mark in ("PRT-", "HLD-", "MND-", "INS-")), text


def test_holding_totals_leaves_the_public_fund_out():
    """Only the mandate portfolio is counted, not the public fund the Risk view also holds."""
    for cell in CELLS:
        result = sampleworld.run("risk", "holding_totals", cell, "m001", {})
        assert sum(int(row["values"]["holding_count"]) for row in result["rows"]) == 20


# --- terms.properties limits what a build copies ---------------------------------------


@pytest.mark.parametrize("agent", AGENTS)
def test_a_build_copies_only_the_properties_the_contract_has(agent):
    """A class narrowed by terms.properties has no other property in a build of the agent."""
    has = agentlib.contract_properties(agentlib.contract(agent))
    narrowed = {agentlib.term(cls) for cls in agentlib.contract(agent)["terms"]["properties"] or {}}
    for scope in WORLD["per_agent"][agent]["scopes"]:
        for cell in CELLS:
            graph = sampleworld.build_graph(agent, cell, scope)
            for cls in narrowed:
                for subject in graph.subjects(RDF.type, cls):
                    found = {p for p in graph.predicates(subject, None) if p in agentlib.value_properties()}
                    assert found <= has[cls], f"{agent} {cell}-{scope}: {subject} carries {sorted(found - has[cls])}"


def test_the_objective_of_a_mandate_is_in_the_client_build_only():
    """Risk and Trading list ifp:Mandate: [ifp:name]; their builds do not hold the objective and its marker."""
    marker = "WALLMARK-MEU001-"
    assert marker in sampleworld.build_graph("client", "eu", "m001").serialize(format="nt")
    for agent in ("risk", "trading"):
        text = sampleworld.build_graph(agent, "eu", "m001").serialize(format="nt")
        assert marker not in text and str(semlib.IFP.objective) not in text, agent
        assert "Lindqvist Pension Mandate" in text, "the name of the mandate is copied"


def test_an_edge_gets_the_weight_of_its_rule():
    """Step 2 of the builder: a constant, or an attribute times its scale."""
    graph = sampleworld.build_graph("risk", "eu", "m001")
    link = semlib.ID["link/holds_instrument/HLD-PRT-EU-M001-INS-GL-0001/INS-GL-0001"]
    assert float(graph.value(link, semlib.IFP.weight)) == pytest.approx(0.031)
    link = semlib.ID["link/held_in/HLD-PRT-EU-M001-INS-GL-0001/PRT-EU-M001"]
    assert float(graph.value(link, semlib.IFP.weight)) == 1.0
    graph = sampleworld.build_graph("research", "eu", "public")
    link = semlib.ID["link/supplies_to/ISS-GL-0003/ISS-GL-0042"]
    assert float(graph.value(link, semlib.IFP.weight)) == pytest.approx(0.35)


# --- Case P5: a newly restricted issuer -------------------------------------------------

CASE = WORLD["restriction_case"]


def _names_the_restricted(text) -> bool:
    return CASE["name"] in str(text) or any(entity["id"] in str(text) for entity in CASE["entities"])


@pytest.mark.parametrize("agent", AGENTS)
def test_no_chunk_names_a_restricted_entity_after_the_restriction(agent):
    """Case P5 of the demo world: after the restriction no chunk about the issuer or its share is left.

    The query API removes a chunk when any entity it references is
    restricted (api/query-api.md, 4.2). What stays must not name the
    restricted issuer or instrument, in its text or in its id.
    """
    removed = 0
    for scope in WORLD["per_agent"][agent]["scopes"]:
        for cell in CELLS:
            for chunk in sampleworld.chunks(agent, cell, scope):
                assert "{" not in chunk["text"], chunk
                assert chunk["chunk_id"] == f"{chunk['profile']}:{semlib.snake(chunk['subject_class'])}/{chunk['subject_id']}"
                assert chunk["refs"] == sorted(set(chunk["refs"])), "refs are sorted and have no duplicates"
                assert f"{semlib.snake(chunk['subject_class'])}/{chunk['subject_id']}" in chunk["refs"], "refs hold the subject"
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


@pytest.mark.parametrize("case", CASE["chunks"], ids=lambda case: f"{case['agent']}-{case['scope']}")
@pytest.mark.parametrize("cell", CELLS)
def test_the_chunks_of_the_case_are_removed(case, cell):
    """demo-world.md, 7.7: the holding's chunk and the engagement's chunk go with the issuer's and the instrument's."""
    name = agentlib.for_cell(case["chunk_id"], cell)
    found = [chunk for chunk in sampleworld.chunks(case["agent"], cell, case["scope"]) if chunk["chunk_id"] == name]
    assert len(found) == 1, f"the sample build has no chunk {name}"
    assert sampleworld.restricted_chunk(found[0], CASE["entities"]), found[0]


def test_a_holding_chunk_references_the_instrument_and_its_issuer():
    """The entities of a chunk: the subject, what a placeholder reads, every step of a refs path."""
    chunks = {chunk["chunk_id"]: chunk for chunk in sampleworld.chunks("risk", "eu", "m001")}
    chunk = chunks["holding_summary:holding/HLD-PRT-EU-M001-INS-GL-0042"]
    assert chunk["text"] == (
        "Lindqvist Pension Mandate portfolio holds Halcyon Robotics AG ordinary shares: weight 2.4 percent, quantity 182."
    )
    assert chunk["refs"] == [
        "holding/HLD-PRT-EU-M001-INS-GL-0042",
        "instrument/INS-GL-0042",
        "issuer/ISS-GL-0042",
        "mandate/MND-EU-001",  # the name net: the text holds the name of the mandate
        "portfolio/PRT-EU-M001",
    ]


def test_the_name_net_finds_an_entity_that_refs_forgets(monkeypatch):
    """A text that names an entity of the build references it, whatever "refs" says (builder, step 4)."""
    spec = agentlib.patched(agentlib.projection("client"), drop=["chunks.2.refs"])
    assert spec["chunks"][2]["profile"] == "engagement_note"
    found = sampleworld.build("client", "eu", "m001")
    original = agentlib.projection
    monkeypatch.setattr(agentlib, "projection", lambda agent: spec if agent == "client" else original(agent))
    chunks = {chunk["chunk_id"]: chunk for chunk in sampleworld.chunks_of(found)}
    chunk = chunks["engagement_note:engagement/ENG-EU-0001"]
    assert "Halcyon Robotics AG" in chunk["text"]
    assert "issuer/ISS-GL-0042" in chunk["refs"], "the name net did not find the issuer named in the summary"
    # The other engagements name no issuer in their text; without refs they reference none.
    assert chunks["engagement_note:engagement/ENG-EU-0002"]["refs"] == ["engagement/ENG-EU-0002"]


def test_the_name_net_takes_whole_words_only():
    assert sampleworld._stands_in("Ireland", "A fund domiciled in Ireland.")
    assert not sampleworld._stands_in("Ireland", "A fund domiciled in Irelandia.")
    assert not sampleworld._stands_in("Atlas", "The Atlas2 fund.")
    assert sampleworld._stands_in("Atlas Europe Equity Fund", "(Atlas Europe Equity Fund)")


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
            assert not any(_names_the_restricted(text) for text in row["texts"]), (
                f"{agent}/{call['operation']} {cell}-{scope}: this fact stays after the restriction: {row}"
            )
    assert removed, "no run returns a fact about the restricted entities; the check proves nothing"


@pytest.mark.parametrize("cell", CELLS)
def test_the_restriction_takes_the_planted_engagement_and_leaves_the_others(cell):
    """demo-world.md, 7.7: client-q5 no longer returns ENG-<R>-0001; the other open engagements stay."""
    rows = sampleworld.run("client", "stewardship_engagements", cell, "m001", {"status": "open"})["rows"]
    left = [
        row["values"]["engagement"]
        for row in rows
        if not sampleworld.restricted_row("client", "stewardship_engagements", row, CASE["entities"])
    ]
    assert f"ENG-{cell.upper()}-0001" in [row["values"]["engagement"] for row in rows]
    assert left == [f"ENG-{cell.upper()}-0002"]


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
    for scope in WORLD["per_agent"][agent]["scopes"]:
        for cell in CELLS:
            text = sampleworld.build_graph(agent, cell, scope).serialize(format="nt")
            for (other_cell, other_scope), marker in markers.items():
                if (other_cell, other_scope) != (cell, scope):
                    assert marker not in text, f"{agent} {cell}-{scope} holds {marker}"
            other = "US" if cell == "eu" else "EU"
            assert f"RESMARK-{other}-" not in text


# --- How expected values are compared (generated-layout.md, 4.5) -----------------------


@pytest.mark.parametrize(
    ("kind", "expected", "actual", "same"),
    [
        ("entity", "FND-GL-0001", "https://ifp.example/id/fund/FND-GL-0001", True),
        ("entity", "FND-GL-0001", "FND-GL-0001", True),
        ("entity", "FND-GL-0001", "https://ifp.example/id/fund/FND-GL-0002", False),
        ("decimal", "4.5", "4.50", True),
        ("decimal", "4.5", "4.5000000000000000000", True),
        ("decimal", "0.00", "0", True),
        ("decimal", "4.5", "4.51", False),
        ("decimal", "4.5", "four", False),
        ("integer", 3, "3", True),
        ("integer", 3, "03", True),
        ("integer", 3, "4", False),
        ("boolean", True, "true", True),
        ("boolean", True, "false", False),
        ("string", "A1a", "A1a", True),
        ("string", "A1a", "a1a", False),
        ("enum", "open", "open", True),
        ("enum", "open", "open ", False),
        ("date", "2026-03-30", "2026-03-30", True),
        ("date", "2026-03-30", "2026-3-30", False),
        ("dateTime", "2026-12-18T06:00:00Z", "2026-12-18T06:00:00+00:00", True),
        ("dateTime", "2026-12-18T06:00:00Z", "2026-12-18T07:00:00+01:00", True),
        ("dateTime", "2026-12-18T06:00:00Z", "2026-12-18T06:00:01Z", False),
        ("string", "x", None, False),
    ],
)
def test_expected_values_are_compared_by_column_type(kind, expected, actual, same):
    assert agentlib.value_equal(kind, expected, actual) is same


def test_a_fact_is_met_by_values_contains_and_provenance_of_one_row():
    spec = agentlib.template_spec("research", "issuer_deal_events")
    row = {
        "values": {"deal": "DEAL-EU-0001", "headline": "Project X: possible offer", "indicative_value": "730001.33"},
        "provenance": {"data_product": "internal.deal_events", "valid_from": "2026-12-01", "known_at": "2026-12-01T08:00:00+00:00"},
    }
    assert agentlib.fact_matches({"values": {"deal": "DEAL-EU-0001", "indicative_value": "730001.330"}}, row, spec)
    assert agentlib.fact_matches({"contains": {"headline": "Project X"}}, row, spec)
    assert not agentlib.fact_matches({"contains": {"headline": "Project Y"}}, row, spec)
    assert not agentlib.fact_matches({"contains": {"currency": "EUR"}}, row, spec), "a column without a value contains nothing"
    assert agentlib.fact_matches({"values": {"deal": "DEAL-EU-0001"}, "provenance": {"valid_from": "2026-12-01"}}, row, spec)
    assert agentlib.fact_matches({"values": {"deal": "DEAL-EU-0001"}, "provenance": {"known_at": "2026-12-01T08:00:00Z"}}, row, spec)
    assert not agentlib.fact_matches({"values": {"deal": "DEAL-EU-0001"}, "provenance": {"valid_from": "2026-12-02"}}, row, spec)
    assert not agentlib.fact_matches({"values": {"deal": "DEAL-EU-0001"}, "provenance": {"valid_to": "2027-01-01"}}, row, spec)


def test_a_wrong_expected_answer_is_found_on_the_sample_world():
    """The answer check bites: a wrong value, a wrong count, a wrong provenance and a leak are all seen."""
    good = next(q for q in agentlib.questions("risk")["questions"] if q["id"] == "risk-q2")["expect"]
    result = sampleworld.run("risk", "fund_holding_weight", "eu", "m001", good["parameters"])
    assert not sampleworld.failures("risk", good, result)
    for path, value in (
        ("facts.0.values.weight_pct", "4.6"),
        ("facts.0.provenance.valid_from", "2026-06-30"),
        ("facts.0.provenance.data_product", "internal.holdings"),
        ("fact_count", 2),
        ("must_not_contain", ["Aurora"]),
    ):
        wrong = agentlib.patched(good, {path: value})
        assert sampleworld.failures("risk", wrong, result), f"a wrong {path} is not found"
    other = sampleworld.run("risk", "portfolio_factor_exposures", "eu", "m001", {"portfolio": "PRT-EU-M002"})
    assert other["rows"] == [], "the view of mandate 1 must not show the portfolio of mandate 2"
    public = sampleworld.run("research", "issuer_deal_events", "eu", "public", {"issuer": "ISS-GL-0002"})
    assert public["rows"] == [], "a view behind no wall must not show a deal of the restricted list"
