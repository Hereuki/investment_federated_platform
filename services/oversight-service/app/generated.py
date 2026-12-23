"""What oversight-service reads from the generated files of its image (api/oversight-service.md, 2).

    /app/generated/policy/data.json    role_agents: which role has steward and oversight
    /app/generated/contracts/*.json    the compiled contracts (5.3; generated-layout.md, 7.10)
    /app/generated/release.json        the release fingerprint, for release.loaded

Read once, at start. A missing or wrong file stops the start with a message that names it.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass

from ifp_common.release import load_release

GENERATED_DIR = "/app/generated"
RELEASE_FIELDS = ("release", "ontology_version", "compiler_version", "parts", "contract_versions")


class GeneratedProblem(Exception):
    """A generated file cannot be used. str() names the file, never a value."""


def _read(path: str) -> dict:
    try:
        with open(path, "rb") as handle:
            document = json.loads(handle.read().decode("utf-8"))
    except FileNotFoundError:
        raise GeneratedProblem(f"{path} is missing") from None
    except (OSError, UnicodeDecodeError, ValueError):
        raise GeneratedProblem(f"{path} cannot be read as JSON") from None
    if not isinstance(document, dict):
        raise GeneratedProblem(f"{path} is not a JSON object")
    return document


@dataclass(frozen=True)
class Generated:
    role_agents: dict
    contracts: dict[str, dict]
    release: dict

    @classmethod
    def load(cls, folder: str = GENERATED_DIR) -> "Generated":
        data = _read(os.path.join(folder, "policy", "data.json"))
        role_agents = (data.get("ifp") or data).get("role_agents")
        if not isinstance(role_agents, dict) or not role_agents:
            raise GeneratedProblem(f"{folder}/policy/data.json has no role_agents")
        contract_dir = os.path.join(folder, "contracts")
        try:
            names = sorted(name for name in os.listdir(contract_dir) if name.endswith(".json"))
        except OSError:
            raise GeneratedProblem(f"{contract_dir} is missing") from None
        contracts = {}
        for name in names:
            document = _read(os.path.join(contract_dir, name))
            if document.get("contract") != name[: -len(".json")]:
                raise GeneratedProblem(f"{contract_dir}/{name} names another contract")
            contracts[document["contract"]] = document
        if not contracts:
            raise GeneratedProblem(f"{contract_dir} holds no contract")
        try:
            release = load_release(os.path.join(folder, "release.json"))
        except FileNotFoundError:
            raise GeneratedProblem(f"{folder}/release.json is missing") from None
        except (OSError, ValueError) as exc:
            raise GeneratedProblem(str(exc)) from None
        return cls(role_agents=role_agents, contracts=contracts, release=release)

    def role_flag(self, roles: list[str], flag: str) -> bool:
        """Some role of the person has `flag` true in role_agents (steward, oversight, all_walls)."""
        return any((self.role_agents.get(role) or {}).get(flag) is True for role in roles)

    def release_fields(self) -> dict:
        return {name: self.release[name] for name in RELEASE_FIELDS}

    def contract_item(self, name: str) -> dict:
        """One item of GET /v1/steward/contracts (5.3), cut from the compiled contract."""
        document = self.contracts[name]
        caller = document.get("caller") or {}
        return {
            "contract": document["contract"], "version": document.get("version"),
            "caller": caller.get("kind"), "agent": document.get("agent", caller.get("agent")),
            "display_name": document.get("display_name"), "projection": document.get("projection"),
            "purpose": document.get("purpose"), "surface": document.get("surface"),
            "operations": [entry.get("name") for entry in document.get("operations") or []
                           if isinstance(entry, dict)],
            "platform_operations": list(document.get("platform_operations") or []),
            "max_build_age_hours": (document.get("guarantees") or {}).get("max_build_age_hours"),
        }
