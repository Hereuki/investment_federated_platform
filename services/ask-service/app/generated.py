"""The generated files baked into the image (api/ask-service.md, section 2; generated-layout.md,
7.1): contracts/, questions/<agent>.json (the routing forms, without expected values),
policy/data.json, release.json.

    release = Release.load("/app/generated")

What the service reads from them:

- release.json: the fields of release.loaded;
- policy/data.json: the wall scopes (label, region, slug, walls) and the walls (kind, label);
- contracts/<agent>.json: display_name, description, guarantees.max_build_age_hours, the
  projection and the operations with their summary;
- questions/<agent>.json: the entries used for suggestions and for routing.

A missing or broken file stops the start (GeneratedProblem). A file that differs from its
fingerprint in release.json does not: /readyz then says generated = false.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field

from ifp_common.questions import fill_cell, holds_here
from ifp_common.walls import PolicyDataError, UnknownWallScope, WallScope, WallScopes

GENERATED_DIR = "/app/generated"
AGENTS = ("research", "risk", "client", "trading", "ops")


class GeneratedProblem(Exception):
    """A generated file the service cannot start without. str() is one plain sentence."""


def _sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _read(path: str) -> bytes | None:
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError:
        return None


@dataclass(frozen=True)
class AgentContract:
    """What ask-service needs of one agent's compiled contract (generated-layout.md, 7.10)."""

    agent: str
    contract: str
    projection: str
    display_name: str
    description: str
    max_age_hours: int
    summaries: dict[str, str]  # operation name -> summary (operations and platform operations)
    questions: list[dict] = field(default_factory=list)  # entries of questions/<agent>.json

    def entries(self, use: str, cell: str, scope_slug: str) -> list[dict]:
        """The entries with this use that hold for this cell and scope, {cell} filled."""
        out = []
        for entry in self.questions:
            uses = entry.get("use") or []
            if use in uses and holds_here(entry, cell, scope_slug):
                out.append(fill_cell(entry, cell))
        return out


@dataclass
class Release:
    document: dict
    scopes: WallScopes
    walls: dict[str, dict]  # wall id -> {"kind", "label", "cell"}
    agents: dict[str, AgentContract]
    files_ok: bool
    folder: str = GENERATED_DIR

    @classmethod
    def load(cls, folder: str = GENERATED_DIR) -> "Release":
        raw = _read(os.path.join(folder, "release.json"))
        if raw is None:
            raise GeneratedProblem(f"the release fingerprint {folder}/release.json is missing; the image copies it "
                                   "from generated/ (docs/contracts/generated-layout.md, 7.1).")
        try:
            document = json.loads(raw.decode("utf-8"))
            files = document["files"]
            for name in ("ontology_version", "compiler_version", "parts", "contract_versions"):
                document[name]  # noqa: B018 - KeyError when it is missing
            if not isinstance(files, dict) or not str(document["release"]).startswith("sha256:"):
                raise ValueError
        except (ValueError, KeyError, TypeError, UnicodeDecodeError):
            raise GeneratedProblem(f"{folder}/release.json is not a release fingerprint.") from None

        policy_raw = _read(os.path.join(folder, "policy", "data.json"))
        if policy_raw is None:
            raise GeneratedProblem(f"the policy data {folder}/policy/data.json is missing.")
        try:
            policy = json.loads(policy_raw.decode("utf-8"))
            policy = policy.get("ifp", policy) if isinstance(policy, dict) else policy
            scopes = WallScopes.from_policy_data(policy)
            walls = {wall_id: {"kind": str(wall.get("kind") or ""), "label": str(wall.get("label") or wall_id),
                               "cell": wall.get("cell")}
                     for wall_id, wall in policy.get("walls", {}).items()}
        except (ValueError, TypeError, AttributeError, UnicodeDecodeError, PolicyDataError):
            raise GeneratedProblem(f"the policy data {folder}/policy/data.json cannot be used.") from None
        files_ok = files.get("policy/data.json") == _sha256(policy_raw)

        agents: dict[str, AgentContract] = {}
        for agent in AGENTS:
            contract_raw = _read(os.path.join(folder, "contracts", f"{agent}.json"))
            questions_raw = _read(os.path.join(folder, "questions", f"{agent}.json"))
            if contract_raw is None or questions_raw is None:
                raise GeneratedProblem(f"the contract or the routing form of agent {agent} is missing in {folder} "
                                       "(contracts/<agent>.json, questions/<agent>.json).")
            try:
                contract = json.loads(contract_raw.decode("utf-8"))
                questions = json.loads(questions_raw.decode("utf-8"))
                summaries = {op["name"]: str(op.get("summary") or "") for op in contract.get("operations", [])}
                for name in contract.get("platform_operations", []) or []:
                    summaries.setdefault(name if isinstance(name, str) else name["name"], "")
                max_age = int(contract["guarantees"]["max_build_age_hours"])
                agents[agent] = AgentContract(
                    agent=agent, contract=str(contract["contract"]), projection=str(contract["projection"]),
                    display_name=str(contract["display_name"]), description=str(contract["description"]),
                    max_age_hours=max_age, summaries=summaries, questions=list(questions["questions"]))
                if any("expected" in entry or "facts" in entry for entry in questions["questions"]):
                    raise ValueError("a routing form holds no expected values")
            except (ValueError, KeyError, TypeError, UnicodeDecodeError):
                raise GeneratedProblem(f"the contract or the routing form of agent {agent} cannot be used.") from None
            name = agents[agent].contract
            files_ok = (files_ok and files.get(f"contracts/{name}.json") == _sha256(contract_raw)
                        and files.get(f"questions/{agent}.json") == _sha256(questions_raw))
        return cls(document=document, scopes=scopes, walls=walls, agents=agents, files_ok=files_ok, folder=folder)

    # ---------------------------------------------------------------- look-ups

    def scope(self, scope_id: str) -> WallScope | None:
        try:
            return self.scopes.get(scope_id)
        except UnknownWallScope:
            return None

    def agent(self, agent: str) -> AgentContract | None:
        return self.agents.get(agent)

    def summary(self, agent: str, operation: str) -> str | None:
        """The summary of an operation of the agent's contract; None if it is not one."""
        contract = self.agents.get(agent)
        if contract is None or not isinstance(operation, str):
            return None
        return contract.summaries.get(operation)

    def release_fields(self) -> dict:
        doc = self.document
        return {"release": doc["release"], "ontology_version": doc["ontology_version"],
                "compiler_version": doc["compiler_version"], "parts": doc["parts"],
                "contract_versions": doc["contract_versions"]}
