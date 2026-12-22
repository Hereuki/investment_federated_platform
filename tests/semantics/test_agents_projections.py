"""Agents: each projection spec is declarative, connected and within the cap.

docs/contracts/generated-layout.md, section 4.3, and the compiler rules
unknown_term, row_cap_too_high, chain_rule, chunk_rule and
term_outside_contract of section 8. Test cases ARK-13 and BLD-13 of the test
plans need the chain depths and the row cap to be honest.
"""

import pytest

import agentlib
import semlib
from agentlib import AGENTS

semlib.require_folder("agents")

ROW_CAP = agentlib.demo_world()["build_row_cap"]
CHAIN_DEPTH_CAP = agentlib.demo_world()["chain_depth_cap"]


@pytest.mark.parametrize("agent", AGENTS)
def test_projection_is_connected_and_within_the_cap(agent):
    """Terms exist, edges end at nodes, chains connect, depths fit, chunks state their refs, the row cap holds."""
    findings = agentlib.check_projection(agentlib.projection(agent), ROW_CAP, CHAIN_DEPTH_CAP)
    assert not findings, f"agents/{agent}/projection.yaml:\n{agentlib.report(findings)}"


@pytest.mark.parametrize("agent", AGENTS)
def test_projection_holds_what_the_contract_and_the_demo_world_need(agent):
    """Every term of the contract is in the projection, and the projection uses no term outside the contract."""
    findings = agentlib.check_projection_serves(agent, agentlib.projection(agent), agentlib.contract(agent))
    assert not findings, f"agents/{agent}/projection.yaml:\n{agentlib.report(findings)}"


@pytest.mark.parametrize("agent", AGENTS)
def test_every_chain_states_its_depth(agent):
    """Each relation chain has a depth of at least 1, at most its number of steps and at most the platform cap."""
    chains = agentlib.projection(agent)["chains"]
    assert chains, f"agents/{agent}/projection.yaml declares no relation chain"
    for chain in chains:
        assert 1 <= chain["depth"] <= min(len(chain["path"]), CHAIN_DEPTH_CAP), chain["name"]


@pytest.mark.parametrize("agent", AGENTS)
def test_a_chunk_about_another_entity_states_the_path_to_it(agent):
    """A chunk of a holding, an instrument, an engagement, a deal or a restriction names its path in "refs" (section 4.3)."""
    for chunk in agentlib.projection(agent)["chunks"]:
        needed = agentlib.CHUNK_REFS.get(chunk["subject"].removeprefix("ifp:"))
        if needed:
            assert any(tuple(path[: len(needed)]) == needed for path in chunk.get("refs", [])), (
                f"{chunk['profile']}: refs lacks the path {list(needed)}"
            )


@pytest.mark.parametrize("agent", AGENTS)
def test_projection_holds_no_sql_and_no_code(agent):
    findings = agentlib.code_findings(agentlib.projection(agent))
    assert not findings, f"agents/{agent}/projection.yaml:\n{agentlib.report(findings)}"


@pytest.mark.parametrize("agent", AGENTS)
def test_extraction_by_a_model_is_switched_off(agent):
    """Owner decision: relationship extraction by a model is designed, and off."""
    assert agentlib.projection(agent)["extraction"] == {"enabled": False}


def test_risk_projection_weights_holdings_by_their_weight():
    """The slice: the Risk projection weights a holding edge by the holding's weight."""
    edges = {edge["relation"]: edge["weight"] for edge in agentlib.projection("risk")["edges"]}
    assert edges["ifp:holdsInstrument"] == {"kind": "attribute", "source": "Holding.weightPct", "scale": "0.01"}
