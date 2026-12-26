"""Agents: what a sample build holds.

The sample world (fixtures/agents/sample_world.yaml, sampleworld.py) holds the planted cases of
docs/contracts/demo-world.md, section 7. These checks ask what a build of it holds: the version of
the demo date, the properties the contract has, the edge weights, the chunks and what is left
after a restriction (case P5), and no marker of another wall.

The templates are not run here: the parity L2 runs the Cypher of every test question on Neo4j
against the expected answers (tests/parity/, `sh tests/parity/l2/l2.sh`), and the builder runs the
same questions on the real builds.
"""

import pytest
from rdflib.namespace import RDF

import agentlib
import sampleworld
import semlib
from agentlib import AGENTS, CELLS

semlib.require_folder("agents")

WORLD = agentlib.demo_world()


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

