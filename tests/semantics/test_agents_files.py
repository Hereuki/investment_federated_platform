"""Agents: the files are where the contract says and have the form it says.

docs/contracts/generated-layout.md, section 4.1 (the folder), 4.2 to 4.6 (the
form of each file) and section 1 (text files: LF, no machine paths).
"""

import re

import pytest

import agentlib
import semlib
from agentlib import AGENTS, AGENTS_DIR

semlib.require_folder("agents")

# Files of the folder that are not source files of an agent.
TOP_FILES = {"README.md", "TESTPLAN.md", ".gitattributes"}
# Section 4.1 also lists the Dockerfile. The image of an agent brings its own
# pages, its thin team layer (team/) and the tests of the image (tests/); they
# are parts of the image, not source files of the agent, and this check lets
# them be.
LATER_FILES = {"Dockerfile", "README.md", "TESTPLAN.md"}
IMAGE_FOLDERS = {"team", "tests"}
LATER_FOLDERS = {"_runtime"}

ALL_FILES = sorted(
    path
    for path in AGENTS_DIR.rglob("*")
    if path.is_file() and path.relative_to(AGENTS_DIR).parts[0] not in LATER_FOLDERS
)
SCHEMAS = agentlib.schemas("agents.yaml")


def test_the_five_agents_are_there():
    found = {path.name for path in AGENTS_DIR.iterdir() if path.is_dir()} - LATER_FOLDERS
    assert found == set(AGENTS), f"missing: {sorted(set(AGENTS) - found)}; not an agent: {sorted(found - set(AGENTS))}"


def test_top_folder_holds_only_its_pages():
    found = {path.name for path in AGENTS_DIR.iterdir() if path.is_file()}
    assert found <= TOP_FILES, f"not expected in agents/: {sorted(found - TOP_FILES)}"
    assert {"README.md", "TESTPLAN.md"} <= found, "agents/README.md and agents/TESTPLAN.md must exist"


@pytest.mark.parametrize("agent", AGENTS)
def test_agent_folder_is_the_contract_layout(agent):
    """Five files, and in templates/ one .rq and one .yaml per operation. Nothing else.

    From branch 43 a traversal template is <operation>.yaml and .cypher, an algorithm template
    the .yaml alone (layout 4.4, "Three kinds").

    Phase H: an operation may also have its Cypher form, <operation>.cypher, beside the pair
    (the switch branches write it; the .rq stays until branch 54). test_agents_cypher.py checks it.
    """
    folder = agentlib.agent_dir(agent)
    found = {path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file()}
    templates = {name for name in found if name.startswith("templates/")}
    image_parts = {name for name in found if name.split("/")[0] in IMAGE_FOLDERS}
    other = found - templates - image_parts - LATER_FILES
    assert other == set(agentlib.AGENT_FILES), (
        f"missing: {sorted(set(agentlib.AGENT_FILES) - other)}; not in the layout: {sorted(other - set(agentlib.AGENT_FILES))}"
    )
    assert templates, f"agents/{agent}/templates/ holds no template"
    for name in sorted(templates):
        assert re.fullmatch(r"templates/[a-z][a-z0-9]*(_[a-z0-9]+)*\.(rq|yaml|cypher)", name), (
            f"agents/{agent}/{name}: a template file is <operation>.rq, <operation>.yaml or <operation>.cypher, "
            f"the operation in snake_case"
        )
    for operation in agentlib.template_names(agent):
        # A look-up is a pair (.rq and .yaml); a traversal is .yaml and .cypher; an algorithm the
        # .yaml alone (layout 4.4, "Three kinds").
        kind = agentlib.template_kind(agent, operation)
        for suffix in sorted(agentlib.TEMPLATE_FILES.get(kind, agentlib.TEMPLATE_FILES["graph"])):
            assert f"templates/{operation}{suffix}" in templates, (
                f"agents/{agent}/templates/{operation}{suffix} is missing: a template of the kind {kind} has it"
            )
        if kind in agentlib.NEO4J_ONLY_KINDS:
            extra = {name for name in templates if name.startswith(f"templates/{operation}.")} \
                - {f"templates/{operation}{suffix}" for suffix in agentlib.TEMPLATE_FILES[kind]}
            assert not extra, f"agents/{agent}: {sorted(extra)} do not belong to a template of the kind {kind}"


@pytest.mark.parametrize("path", ALL_FILES, ids=semlib.rel)
def test_file_is_plain_text_with_lf(path):
    findings = agentlib.hygiene_findings(path)
    assert not findings, f"{semlib.rel(path)}:\n{agentlib.report(findings)}"


@pytest.mark.parametrize("path", ALL_FILES, ids=semlib.rel)
def test_file_names_no_machine_and_no_licensed_scheme(path, denylist):
    text = path.read_text(encoding="utf-8")
    findings = agentlib.private_findings(text)
    assert not findings, f"{semlib.rel(path)}:\n{agentlib.report(findings)}"
    found = semlib.scan_denylist(text, denylist)
    assert not found, f"{semlib.rel(path)} names a licensed scheme: {found}"


def _reaches_a_session(path):
    """Not the test questions, and not the tests of an agent image (agents/<agent>/tests/)."""
    parts = path.relative_to(AGENTS_DIR).parts
    return path.name != "questions.yaml" and not (len(parts) > 2 and parts[1] == "tests")


@pytest.mark.parametrize("path", [p for p in ALL_FILES if _reaches_a_session(p)], ids=semlib.rel)
def test_planted_values_stand_only_in_the_test_questions(path):
    """A value planted behind a wall or in one cell must not leak into a file every build ships.

    The text markers, the planted names and the walled numbers (the number
    markers, the factor exposures, the mandate holdings) of the demo world.
    The instructions and the descriptions reach every session of an agent,
    whatever its wall and its cell.
    """
    text = path.read_text(encoding="utf-8")
    if path.name in ("README.md", "TESTPLAN.md"):
        # The pages may name the form of a text marker, not a whole one.
        findings = agentlib.planted_findings(text, whole_markers_only=True)
    elif path.name == "projection.yaml":
        # Weights and scales are numbers of the file's own ("0.01"). The
        # numbers are looked for in the chunk texts, the part a session reads.
        findings = agentlib.planted_findings(text, numbers=False)
        for chunk in agentlib.load(path)["chunks"]:
            findings += agentlib.planted_findings(chunk["text"])
    else:
        findings = agentlib.planted_findings(text)
    assert not findings, f"{semlib.rel(path)} holds:\n{agentlib.report(findings)}"


def _documents():
    for agent in AGENTS:
        folder = agentlib.agent_dir(agent)
        yield "contract", folder / "contract.yaml"
        yield "projection", folder / "projection.yaml"
        yield "questions", folder / "questions.yaml"
        yield "agent", folder / "agent.yaml"
        for operation in agentlib.template_names(agent):
            yield "template", folder / "templates" / f"{operation}.yaml"


@pytest.mark.parametrize(("schema", "path"), list(_documents()), ids=lambda value: value if isinstance(value, str) else semlib.rel(value))
def test_file_has_the_form_of_the_contract(schema, path):
    """Every YAML file validates against its schema (schemas/agents.yaml)."""
    findings = agentlib.schema_findings(agentlib.load(path), SCHEMAS[schema])
    assert not findings, f"{semlib.rel(path)}:\n{agentlib.report(findings)}"


@pytest.mark.parametrize("agent", AGENTS)
def test_every_yaml_file_has_a_schema(agent):
    checked = {path for _, path in _documents()}
    missing = [semlib.rel(path) for path in agentlib.yaml_files(agent) if path not in checked]
    assert not missing, f"no schema checks {missing}"


@pytest.mark.parametrize("agent", AGENTS)
def test_agent_settings_name_their_folder(agent):
    assert agentlib.settings(agent)["agent"] == agent
    assert agentlib.settings(agent)["max_steps"] <= agentlib.demo_world()["max_steps_per_run"]


@pytest.mark.parametrize("agent", AGENTS)
def test_instructions_are_short_and_name_only_real_operations(agent):
    """instructions.md is the text given to the model (section 4.6).

    The local model has a small window, so the text stays short: not empty
    and at most 2,500 characters (compiler rule instructions_rule). Every
    operation it names exists in the contract, and it names every template
    operation, so the model knows what each one is for.
    """
    text = agentlib.instructions(agent)
    document = agentlib.contract(agent)
    findings = agentlib.check_instructions(text)
    assert not findings, f"agents/{agent}/instructions.md:\n{agentlib.report(findings)}"
    assert text.startswith("# "), "instructions.md starts with a heading"
    named = set(re.findall(r"`([a-z][a-z0-9]*(?:_[a-z0-9]+)+)`", text))
    allowed = set(document["operations"]) | set(document["platform_operations"])
    assert named <= allowed, f"instructions.md names operations the contract does not have: {sorted(named - allowed)}"
    missing = set(document["operations"]) - named
    assert not missing, f"instructions.md does not say what these operations are for: {sorted(missing)}"
    assert "{" not in text and "}" not in text, "instructions.md is plain text, not a template"
    assert not agentlib.SQL_RE.search(text), "instructions.md holds SQL"
