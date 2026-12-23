"""Systems: the sample system is registered the way the contract says.

docs/contracts/generated-layout.md, section 6, docs/contracts/demo-world.md,
section 5, and the compiler rule unknown_operation of section 8: a system
contract names only operations of the projection's own contract.
"""

import pytest

import agentlib
import semlib
from agentlib import SYSTEMS_DIR

semlib.require_folder("systems")
semlib.require_folder("agents")

SCHEMAS = agentlib.schemas("systems.yaml")
SYSTEMS = agentlib.system_names()
FACTS = agentlib.demo_world()["system"]
CASES = agentlib.load(agentlib.FIXTURES / "bad_cases.yaml")["systems"]
TOP_FILES = {"README.md", "TESTPLAN.md", ".gitattributes"}  # TESTPLAN.md: branch 33, as in agents/ and ontology/
ALL_FILES = sorted(path for path in SYSTEMS_DIR.rglob("*") if path.is_file())


def _load(system, name):
    return agentlib.load(SYSTEMS_DIR / system / name)


def _agent_contracts():
    return {agent: agentlib.contract(agent) for agent in agentlib.AGENTS}


def test_the_sample_system_is_there():
    assert FACTS["folder"] in SYSTEMS
    found = {path.name for path in SYSTEMS_DIR.iterdir() if path.is_file()}
    assert found <= TOP_FILES, f"not expected in systems/: {sorted(found - TOP_FILES)}"


@pytest.mark.parametrize("system", SYSTEMS)
def test_system_folder_is_the_contract_layout(system):
    found = {path.name for path in (SYSTEMS_DIR / system).iterdir()}
    assert {"registration.yaml", "contract.yaml"} <= found
    assert found <= {"registration.yaml", "contract.yaml", "public_key.pem"}, sorted(found)


@pytest.mark.parametrize("system", SYSTEMS)
@pytest.mark.parametrize("name", ["registration", "contract"])
def test_system_file_has_the_form_of_the_contract(system, name):
    findings = agentlib.schema_findings(_load(system, f"{name}.yaml"), SCHEMAS[name])
    assert not findings, f"systems/{system}/{name}.yaml:\n{agentlib.report(findings)}"


@pytest.mark.parametrize("system", SYSTEMS)
def test_system_reuses_a_projection_and_a_part_of_its_contract(system):
    findings = agentlib.check_system(
        system, _load(system, "registration.yaml"), _load(system, "contract.yaml"), _agent_contracts()
    )
    assert not findings, f"systems/{system}:\n{agentlib.report(findings)}"


def test_the_sample_system_is_exactly_the_one_of_the_demo_world():
    assert _load(FACTS["folder"], "registration.yaml") == FACTS["registration"]
    assert _load(FACTS["folder"], "contract.yaml") == FACTS["contract"]


def test_the_sample_system_can_be_served_by_the_ops_templates():
    """Its two operations exist as templates of the Ops agent and have a publish test behind no wall."""
    contract = _load(FACTS["folder"], "contract.yaml")
    tested = {
        question["expect"]["operation"]
        for question in agentlib.questions(contract["projection"])["questions"]
        if "publish_test" in question["use"] and "public" in question["scopes"]
    }
    for operation in contract["operations"]:
        assert operation in agentlib.template_names(contract["projection"])
        assert operation in tested, f"no publish test behind no wall runs {operation}"


@pytest.mark.parametrize("path", ALL_FILES, ids=semlib.rel)
def test_system_file_is_plain_text_with_lf(path, denylist):
    findings = agentlib.hygiene_findings(path)
    text = path.read_text(encoding="utf-8")
    findings += agentlib.private_findings(text)
    assert not findings, f"{semlib.rel(path)}:\n{agentlib.report(findings)}"
    assert not semlib.scan_denylist(text, denylist)
    if path.suffix == ".yaml":
        assert not agentlib.code_findings(agentlib.load(path))


@pytest.mark.parametrize("path", ALL_FILES, ids=semlib.rel)
def test_system_file_holds_no_planted_value(path):
    """A system is registered in both cells, so its files hold no walled or resident value.

    The same search as for the files of an agent (generated-layout.md, 4.6):
    the markers, the planted names and the walled numbers of the demo world.
    A page may name the form of a text marker, not a whole one.
    """
    findings = agentlib.planted_findings(path.read_text(encoding="utf-8"), whole_markers_only=path.suffix == ".md")
    assert not findings, f"{semlib.rel(path)} holds:\n{agentlib.report(findings)}"


@pytest.mark.parametrize("case", [pytest.param(c, id=c["case"].replace(" ", "_")) for c in CASES["cases"]])
def test_bad_system_is_refused(case):
    system = CASES["base"]["system"]
    registration = {**_load(system, "registration.yaml"), **case.get("registration", {})}
    contract = {**_load(system, "contract.yaml"), **case.get("contract", {})}
    findings = agentlib.check_system(system, registration, contract, _agent_contracts())
    assert agentlib.codes(findings) == set(case["expect"]), agentlib.report(findings)
