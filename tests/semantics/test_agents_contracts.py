"""Agents: each semantic contract uses only what exists.

docs/contracts/generated-layout.md, section 4.2, and the compiler rules
unknown_term and unknown_operation of section 8. The names that other
contracts rely on come from docs/contracts/demo-world.md, section 3.
"""

import pytest

import agentlib
import semlib
from agentlib import AGENTS

semlib.require_folder("agents")


def _operations_found(agent):
    folder = agentlib.agent_dir(agent) / "templates"
    found = {}
    for path in folder.iterdir():
        found.setdefault(path.stem, set()).add(path.suffix)
    return found


@pytest.mark.parametrize("agent", AGENTS)
def test_contract_names_only_terms_and_operations_that_exist(agent):
    findings = agentlib.check_contract(agent, agentlib.contract(agent), _operations_found(agent))
    assert not findings, f"agents/{agent}/contract.yaml:\n{agentlib.report(findings)}"


@pytest.mark.parametrize("agent", AGENTS)
def test_contract_gives_every_class_at_least_one_property(agent):
    """A class the templates cannot read anything of is a mistake in terms.properties."""
    document = agentlib.contract(agent)
    listed = document["terms"]["properties"] or {}
    empty = [cls for cls, properties in listed.items() if not properties]
    assert not empty, f"agents/{agent}/contract.yaml: no property is left for {empty}"
    assert agentlib.vocabulary(document).properties, "the contract has no property at all"


@pytest.mark.parametrize("agent", AGENTS)
def test_contract_guarantees_are_those_of_the_first_build(agent):
    assert agentlib.contract(agent)["guarantees"] == {"max_build_age_hours": 168, "min_quality_score": "0.900"}


def test_risk_contract_has_exactly_the_operations_other_contracts_show():
    """generated-layout.md 4.2, 7.8 and 7.10 print the Risk contract with these four."""
    assert agentlib.contract("risk")["operations"] == agentlib.demo_world()["risk_operations_exactly"]


@pytest.mark.parametrize("agent", AGENTS)
def test_operations_are_listed_in_order(agent):
    """A sorted list makes a change easy to read and the generated files stable."""
    operations = agentlib.contract(agent)["operations"]
    assert operations == sorted(operations), f"agents/{agent}/contract.yaml: operations are not sorted"


def test_request_build_is_offered_by_every_agent():
    """A question about an earlier date needs a build on request (demo-world.md, 7.2)."""
    for agent in AGENTS:
        assert "request_build" in agentlib.contract(agent)["platform_operations"], agent
