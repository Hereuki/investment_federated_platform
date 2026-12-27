"""The generated files baked into the image (api/llm-gateway.md, section 2;
generated-layout.md, 7.1): instructions/, mcp/, contracts/, policy/data.json, release.json.

    release = Release.load("/app/generated")

The gateway calls no registry: what a model may be shown is read here, once, at start.
Every file is compared with its fingerprint in release.json ("files", and "instructions" for
the instructions): a file that differs, or is missing, makes the agent "unregistered". Its
runs are refused with 503 instructions_unregistered and /readyz reports generated = false
(contract, 6.7 and case 22). The gateway still starts, so that the fault is visible.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field

from ifp_common.caps import CapsProblem, caps_from_policy_data
from ifp_common.walls import PolicyDataError, WallScopes

# The caps this service reads (policy/caps.yaml; api/llm-gateway.md 3 moved them there).
LOCAL_CAPS = ("local_facts_per_envelope", "local_results_reserve_chars", "local_prompt_budget_chars")

GENERATED_DIR = "/app/generated"
AGENTS = ("research", "risk", "client", "trading", "ops")

# The platform's fixed answer rules, after the agent's registered instructions (5.2).
ANSWER_RULES = (
    "\n\n## Answer rules of the platform\n\n"
    "- Cite every statement with the reference of the fact it comes from, written as [F<n>].\n"
    "- Use only the facts shown in this conversation. Never work out, guess or remember a value.\n"
    "- When no fact answers the question, say that nothing was found in this view.\n"
)


class CapsInvalid(Exception):
    """The caps of the policy data cannot be used (api/llm-gateway.md 3: exit 2, caps_invalid)."""


class GeneratedProblem(Exception):
    """A generated file the gateway cannot start without. str() is one plain sentence."""


def _sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _read(path: str) -> bytes | None:
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError:
        return None


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_schema: dict

    def operation(self) -> str:
        """The operation an envelope answering this tool names (contract 6.4,
        generated-layout.md 7.4): <operation>__other_region gives <operation>/other-region."""
        if self.name.endswith("__other_region"):
            return self.name[: -len("__other_region")] + "/other-region"
        return self.name

    def as_listed(self) -> dict:
        """The tool as a model is shown it (5.2): name, description, inputSchema."""
        return {"name": self.name, "description": self.description, "inputSchema": self.input_schema}


@dataclass
class AgentFiles:
    """What one agent's runs need: its instructions, its contract's tools."""

    agent: str
    contract: str
    instructions: str | None  # None when the file is missing
    instructions_sha256: str | None
    registered: bool  # the instructions and the tool list equal their release fingerprints
    tools: list[Tool] = field(default_factory=list)
    # The operations that count (aggregate templates, or "count" in the name): offered as a candidate
    # in a guided run's fallback only when the question asks for a count (branch 56b).
    counts: frozenset = frozenset()

    def tool(self, name: str) -> Tool | None:
        for tool in self.tools:
            if tool.name == name:
                return tool
        return None

    def system_text(self) -> str:
        return (self.instructions or "") + ANSWER_RULES


@dataclass
class Release:
    """The release fingerprint and the files of the image, checked against it."""

    document: dict
    agents: dict[str, AgentFiles]
    scopes: WallScopes
    policy_data_ok: bool
    folder: str = GENERATED_DIR
    # local_facts_per_envelope, local_results_reserve_chars, local_prompt_budget_chars
    caps: dict = field(default_factory=dict)
    # caps.query_plan_steps (branch 56b): the fallback steps of a guided run; 0 when the policy data
    # does not name it (an older release: no fallback).
    plan_steps: int = 0

    @classmethod
    def load(cls, folder: str = GENERATED_DIR) -> "Release":
        raw = _read(os.path.join(folder, "release.json"))
        if raw is None:
            raise GeneratedProblem(f"the release fingerprint {folder}/release.json is missing; the image copies it "
                                   "from generated/ (docs/contracts/generated-layout.md, 7.1).")
        try:
            document = json.loads(raw.decode("utf-8"))
            files, instructions = document["files"], document["instructions"]
            for name in ("ontology_version", "compiler_version", "parts", "contract_versions"):
                document[name]  # noqa: B018 - KeyError when it is missing
            if not (isinstance(files, dict) and isinstance(instructions, dict)
                    and isinstance(document["release"], str) and document["release"].startswith("sha256:")):
                raise ValueError
        except (ValueError, KeyError, TypeError, UnicodeDecodeError):
            raise GeneratedProblem(f"{folder}/release.json is not a release fingerprint.") from None

        policy_raw = _read(os.path.join(folder, "policy", "data.json"))
        if policy_raw is None:
            raise GeneratedProblem(f"the policy data {folder}/policy/data.json is missing.")
        try:
            policy = json.loads(policy_raw.decode("utf-8"))
            scopes = WallScopes.from_policy_data(policy)
        except (ValueError, UnicodeDecodeError, PolicyDataError):
            raise GeneratedProblem(f"the policy data {folder}/policy/data.json cannot be used.") from None
        policy_data_ok = files.get("policy/data.json") == _sha256(policy_raw)
        # The local route's limits: caps of policy/caps.yaml, one source (branch 45).
        try:
            caps = caps_from_policy_data(policy, LOCAL_CAPS, source=f"{folder}/policy/data.json")
        except CapsProblem as problem:
            raise CapsInvalid(f"{problem}.") from None
        if caps["local_results_reserve_chars"] >= caps["local_prompt_budget_chars"]:
            raise CapsInvalid(f"the policy data {folder}/policy/data.json: local_results_reserve_chars must be "
                              "smaller than local_prompt_budget_chars.")

        agents = {}
        for agent in AGENTS:
            contract_raw = _read(os.path.join(folder, "contracts", f"{agent}.json"))
            tools_raw = _read(os.path.join(folder, "mcp", f"{agent}.tools.json"))
            text_raw = _read(os.path.join(folder, "instructions", f"{agent}.md"))
            contract_name, tools, counts = agent, [], frozenset()
            try:
                if contract_raw is not None:
                    compiled = json.loads(contract_raw.decode("utf-8"))
                    contract_name = compiled.get("contract", agent)
                    counts = frozenset(op["name"] for op in compiled.get("operations") or []
                                       if isinstance(op, dict) and isinstance(op.get("name"), str)
                                       and (op.get("aggregate") is True or "count" in op["name"]))
                if tools_raw is not None:
                    listed = json.loads(tools_raw.decode("utf-8"))
                    tools = [Tool(item["name"], item["description"], item["inputSchema"]) for item in listed["tools"]]
            except (ValueError, KeyError, TypeError, UnicodeDecodeError, AttributeError):
                tools_raw = None
            sha = _sha256(text_raw) if text_raw is not None else None
            registered = (
                text_raw is not None and tools_raw is not None and contract_raw is not None
                and instructions.get(agent) == sha
                and files.get(f"instructions/{agent}.md") == sha
                and files.get(f"mcp/{contract_name}.tools.json") == _sha256(tools_raw)
                and files.get(f"contracts/{contract_name}.json") == _sha256(contract_raw)
            )
            agents[agent] = AgentFiles(
                agent=agent, contract=contract_name,
                instructions=text_raw.decode("utf-8", errors="strict") if text_raw is not None else None,
                instructions_sha256=sha, registered=registered, tools=tools, counts=counts)
        raw_steps = ((policy.get("ifp") or policy).get("caps") or {}).get("query_plan_steps", 0) \
            if isinstance(policy, dict) else 0
        plan_steps = raw_steps if isinstance(raw_steps, int) and not isinstance(raw_steps, bool) and 0 <= raw_steps <= 6 else 0
        return cls(document=document, agents=agents, scopes=scopes, policy_data_ok=policy_data_ok, folder=folder,
                   caps=caps, plan_steps=plan_steps)

    def ready(self) -> bool:
        """The ready check "generated" (6.7): every agent's instructions and tool list are
        there and equal their release fingerprints, and so is the policy data."""
        return self.policy_data_ok and all(files.registered for files in self.agents.values())

    def release_fields(self) -> dict:
        """The fields of release.loaded (section 9), plus the fingerprints of the baked
        instructions (test case LLM-34). Every value is a version or a sha256 reference."""
        doc = self.document
        return {
            "release": doc["release"],
            "ontology_version": doc["ontology_version"],
            "compiler_version": doc["compiler_version"],
            "parts": doc["parts"],
            "contract_versions": doc["contract_versions"],
            "instructions": {agent: files.instructions_sha256 for agent, files in sorted(self.agents.items())},
            "policy_data": doc["files"].get("policy/data.json"),
        }
