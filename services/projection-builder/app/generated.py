"""The generated files the builder reads at start (generated-layout.md, 7.1).

A plan or a template that does not parse stops the start (projection-builder.md, 13).
"""

import json
import os
from dataclasses import dataclass, field

import yaml

from ifp_common.envelope import sha256_ref


@dataclass
class Generated:
    plans: dict = field(default_factory=dict)          # projection -> plan
    templates: dict = field(default_factory=dict)      # contract -> operation -> template
    identity_probe: dict = field(default_factory=dict)
    contracts: dict = field(default_factory=dict)      # contract name -> generated/contracts/<c>.json
    policy: dict = field(default_factory=dict)         # data.json "ifp"
    release: dict = field(default_factory=dict)
    mapping_versions: dict = field(default_factory=dict)  # projection -> sha256:...
    policy_version: str = ""
    questions: dict = field(default_factory=dict)      # agent -> list of test entries

    def agent_of_projection(self, projection: str) -> str | None:
        for name, contract in sorted(self.policy.get("contracts", {}).items()):
            if contract.get("projection") == projection and contract.get("caller", {}).get("kind") == "agent":
                return name
        return None


def _read_json(path: str) -> dict:
    with open(path, "rb") as handle:
        return json.loads(handle.read())


def load(generated_dir: str, agents_dir: str) -> Generated:
    out = Generated()
    builder_dir = os.path.join(generated_dir, "builder")
    for name in sorted(os.listdir(builder_dir)):
        if name.endswith(".plan.json"):
            plan = _read_json(os.path.join(builder_dir, name))
            if not isinstance(plan.get("nodes"), list) or not isinstance(plan.get("edges"), list):
                raise ValueError(f"plan {name} has no nodes or edges")
            out.plans[plan["projection"]] = plan
    templates_dir = os.path.join(generated_dir, "templates")
    for contract in sorted(os.listdir(templates_dir)):
        folder = os.path.join(templates_dir, contract)
        if not os.path.isdir(folder):
            continue
        for name in sorted(os.listdir(folder)):
            if name.endswith(".json"):
                template = _read_json(os.path.join(folder, name))
                out.templates.setdefault(contract, {})[template["operation"]] = template
    out.identity_probe = out.templates.get("_platform", {}).get("_identity_probe", {})
    if "sparql" not in out.identity_probe:
        raise ValueError("generated/templates/_platform/identity_probe.json is missing")
    contracts_dir = os.path.join(generated_dir, "contracts")
    for name in sorted(os.listdir(contracts_dir)):
        if name.endswith(".json"):
            out.contracts[name[:-5]] = _read_json(os.path.join(contracts_dir, name))
    policy_path = os.path.join(generated_dir, "policy", "data.json")
    with open(policy_path, "rb") as handle:
        raw = handle.read()
    out.policy = json.loads(raw)["ifp"]
    out.policy_version = sha256_ref(raw)
    out.release = _read_json(os.path.join(generated_dir, "release.json"))
    files = out.release.get("files", {})
    for projection in out.plans:
        out.mapping_versions[projection] = files.get(f"ontop/{projection}/mapping.obda") or out.release["release"]
        out.policy_version = files.get("policy/data.json", out.policy_version)
    for projection in out.plans:
        agent = out.agent_of_projection(projection)
        if agent:
            out.questions[agent] = load_questions(generated_dir, agents_dir, agent)
    return out


def load_questions(generated_dir: str, agents_dir: str, agent: str) -> list:
    """The publish-test entries of one agent. The compiled test form
    generated/questions/<agent>.tests.json is used when the image holds it; until the compiler
    writes it, the source agents/<agent>/questions.yaml (the same entries, every key)."""
    compiled = os.path.join(generated_dir, "questions", f"{agent}.tests.json")
    if os.path.exists(compiled):
        entries = _read_json(compiled)["questions"]
    else:
        source = os.path.join(agents_dir, agent, "questions.yaml")
        if not os.path.exists(source):
            return []
        with open(source, encoding="utf-8") as handle:
            entries = (yaml.safe_load(handle) or {}).get("questions", [])
    return [entry for entry in entries if "publish_test" in (entry.get("use") or []) and entry.get("expect")]
