"""The team layer of an agent image (api/agent-runtime.md, sections 3 and 8).

An agent image is the runtime plus files only, copied at build time to fixed places:

    /app/agent.yaml                              agents/<agent>/agent.yaml
    /app/generated/contracts/<agent>.json        the compiled contract
    /app/generated/mcp/<agent>.tools.json        the tool list (names, descriptions, input schemas)
    /app/generated/openapi/<agent>.openapi.json  the REST description
    /app/generated/instructions/<agent>.md       the instructions (for reference; the gateway uses its own)
    /app/generated/questions/<agent>.json        the routing form: no expected values

The runtime image itself adds one file under the same folder (branch 45):

    /app/generated/policy/data.json              the policy data; the runtime reads only its key caps

load_team() reads and checks them. A team layer that is missing or breaks a limit of section 8
does not stop the process: /readyz reports `generated: false` and every run is refused, so a
container never runs one team's layer under another team's identity or past a limit.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field

import yaml

TEAM_DIR = "/app"
GATEWAY_MAX_STEPS = 8  # the gateway's MAX_STEPS_PER_RUN: a team may never ask for more
OTHER_REGION = "__other_region"
AGENT_YAML_KEYS = frozenset({"agent", "display_name", "description", "max_steps", "answer"})
GENERATED_FOLDERS = ("contracts", "instructions", "mcp", "openapi", "policy", "questions")
_NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


class TeamProblem(Exception):
    """The team layer cannot be used. The text is one plain sentence without file contents."""


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_schema: dict


@dataclass(frozen=True)
class Team:
    agent: str
    contract: str
    surface: str
    max_steps: int
    operations: dict[str, bool]  # template operation -> aggregate
    platform_operations: tuple[str, ...]
    tools: dict[str, Tool]  # every tool of the contract's tool list, __other_region forms included
    questions: list[dict] = field(default_factory=list)  # the routing form's entries, unfilled

    def callable(self, name: str) -> bool:
        """True if `name` is an operation of this contract (a tool of its list)."""
        return name in self.tools


def _read_json(path: str) -> object:
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        raise TeamProblem(f"the team layer has no {path}") from None
    except (OSError, ValueError):
        raise TeamProblem(f"{path} cannot be read as JSON") from None


def _agent_yaml(path: str, agent: str) -> dict:
    try:
        with open(path, encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
    except FileNotFoundError:
        raise TeamProblem(f"the team layer has no {path}") from None
    except (OSError, yaml.YAMLError):
        raise TeamProblem(f"{path} cannot be read as YAML") from None
    if not isinstance(data, dict):
        raise TeamProblem("agent.yaml is not a mapping")
    unknown = sorted(set(data) - AGENT_YAML_KEYS)
    if unknown:
        raise TeamProblem("agent.yaml sets what a team may not set: " + ", ".join(map(str, unknown)))
    missing = sorted(AGENT_YAML_KEYS - set(data))
    if missing:
        raise TeamProblem("agent.yaml lacks " + ", ".join(missing))
    if data["agent"] != agent:
        raise TeamProblem(f"agent.yaml is the layer of agent {data['agent']!s:.20}, not of {agent}")
    steps = data["max_steps"]
    if not isinstance(steps, int) or isinstance(steps, bool) or not 1 <= steps <= GATEWAY_MAX_STEPS:
        raise TeamProblem(f"agent.yaml: max_steps must be a whole number from 1 to {GATEWAY_MAX_STEPS}")
    if data["answer"] != {"citations": "required", "language": "en"}:
        raise TeamProblem("agent.yaml: answer must be {citations: required, language: en}")
    for key in ("display_name", "description"):
        if not isinstance(data[key], str) or not data[key].strip():
            raise TeamProblem(f"agent.yaml: {key} must be a text")
    return data


def load_team(agent: str, surface: str, team_dir: str = TEAM_DIR) -> Team:
    """Read and check the team layer of `agent`. Raises TeamProblem."""
    settings_file = _agent_yaml(os.path.join(team_dir, "agent.yaml"), agent)
    generated = os.path.join(team_dir, "generated")
    expected = {
        "contracts": {f"{agent}.json"},
        "instructions": {f"{agent}.md"},
        "mcp": {f"{agent}.tools.json"},
        "openapi": {f"{agent}.openapi.json"},
        "policy": {"data.json"},  # from the runtime image, not the team (api/agent-runtime.md, 3)
        "questions": {f"{agent}.json"},
    }
    try:
        present = set(os.listdir(generated))
    except OSError:
        raise TeamProblem(f"the team layer has no {generated}") from None
    if present != set(GENERATED_FOLDERS):
        raise TeamProblem(f"{generated} must hold exactly: " + ", ".join(GENERATED_FOLDERS))
    for folder, names in expected.items():
        try:
            held = set(os.listdir(os.path.join(generated, folder)))
        except OSError:
            held = set()
        if held != names:
            # The test form <agent>.tests.json holds expected values: it never enters an image.
            raise TeamProblem(f"{generated}/{folder} must hold exactly " + ", ".join(sorted(names)))

    contract = _read_json(os.path.join(generated, "contracts", f"{agent}.json"))
    if not isinstance(contract, dict) or contract.get("agent") != agent:
        raise TeamProblem(f"the compiled contract is not the contract of agent {agent}")
    name = contract.get("contract")
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise TeamProblem("the compiled contract has no name")
    if contract.get("caller") != {"kind": "agent", "agent": agent}:
        raise TeamProblem("the compiled contract is not for this agent as caller")
    if contract.get("surface") != surface:
        raise TeamProblem(f"the contract's surface is not AGENT_SURFACE={surface}")
    if contract.get("max_steps") != settings_file["max_steps"]:
        raise TeamProblem("the compiled contract's max_steps differs from agent.yaml")
    operations: dict[str, bool] = {}
    for item in contract.get("operations") or []:
        if not isinstance(item, dict) or not _NAME.fullmatch(str(item.get("name"))):
            raise TeamProblem("the compiled contract lists an operation without a name")
        # True for a total that may be asked of the other cell; a total with cross_region false
        # stays in its cell and has no __other_region form (layout 4.4, branch 39).
        operations[item["name"]] = item.get("aggregate") is True and item.get("cross_region") is not False
    platform = tuple(sorted(contract.get("platform_operations") or []))
    if not operations:
        raise TeamProblem("the compiled contract lists no operation")

    tool_list = _read_json(os.path.join(generated, "mcp", f"{agent}.tools.json"))
    if not isinstance(tool_list, dict) or tool_list.get("contract") != name:
        raise TeamProblem("the tool list is not the list of this contract")
    tools: dict[str, Tool] = {}
    for item in tool_list.get("tools") or []:
        if not isinstance(item, dict) or not isinstance(item.get("inputSchema"), dict):
            raise TeamProblem("the tool list holds a tool without an input schema")
        tools[str(item.get("name"))] = Tool(str(item["name"]), str(item.get("description") or ""), item["inputSchema"])
    wanted = set(operations) | set(platform) | {op + OTHER_REGION for op, aggregate in operations.items() if aggregate}
    if set(tools) != wanted:
        raise TeamProblem("the tool list does not name exactly the operations of the contract")

    openapi = _read_json(os.path.join(generated, "openapi", f"{agent}.openapi.json"))
    paths = set((openapi or {}).get("paths") or {}) if isinstance(openapi, dict) else set()
    rest = {f"/v1/{name}/{op}" for op in set(operations) | set(platform)}
    rest |= {f"/v1/{name}/{op}/other-region" for op, aggregate in operations.items() if aggregate}
    if paths != rest:
        raise TeamProblem("the REST description does not name exactly the operations of the contract")

    instructions = os.path.join(generated, "instructions", f"{agent}.md")
    try:
        if os.path.getsize(instructions) == 0:
            raise TeamProblem("the instructions are empty")
    except OSError:
        raise TeamProblem("the instructions cannot be read") from None

    form = _read_json(os.path.join(generated, "questions", f"{agent}.json"))
    if not isinstance(form, dict) or form.get("agent") != agent or not isinstance(form.get("questions"), list):
        raise TeamProblem("the routing form is not the form of this agent")
    questions = []
    for entry in form["questions"]:
        expect = entry.get("expect") if isinstance(entry, dict) else None
        # An entry may name a template or a platform operation of the contract
        # (generated-layout.md 4.5: only publish tests are limited to templates).
        if not isinstance(expect, dict) or (expect.get("operation") not in operations
                                            and expect.get("operation") not in platform):
            raise TeamProblem("the routing form names an operation the contract does not have")
        if "facts" in expect or "fact_count" in expect or "must_not_contain" in entry:
            raise TeamProblem("the routing form holds expected values: only the test form may")
        if not isinstance(entry.get("question"), str) or not isinstance(expect.get("parameters", {}), dict):
            raise TeamProblem("the routing form holds an entry without a question or parameters")
        questions.append(entry)

    return Team(agent=agent, contract=name, surface=surface, max_steps=settings_file["max_steps"],
                operations=operations, platform_operations=platform, tools=tools, questions=questions)
