"""What session-service reads from the generated files of its image (api/session-service.md, 2).

    /app/generated/policy/data.json    key "ifp" (generated-layout.md, 7.8):
        wall_scopes, walls    the named wall scopes and the registered walls of each cell
        role_agents           job role -> agents (first = default), flags steward, oversight, all_walls
        standing_builds       the pairs (agent, scope slug) that have a standing build
        purposes              purpose -> agent or session kind
        contracts             contract -> caller, projection, purpose
        caps                  session_ttl_seconds, xregion_sessions_per_person_per_day
    /app/generated/contracts/*.json    the compiled contracts: which systems are registered
                                       (caller.kind = "system"; client id sys-<system>)
    /app/generated/release.json        the release fingerprint, for release.loaded

The files are read once, at start. A missing or wrong file stops the start with a message that
names it (PolicyDataProblem). Every look-up by id goes through this module; a request never
carries a list of walls.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass

from ifp_common.walls import DEFAULT_POLICY_DATA, PolicyDataError, WallScope, WallScopes

GENERATED = "/app/generated"
CONTRACTS_DIR = os.path.join(GENERATED, "contracts")
AGENTS = ("research", "risk", "client", "trading", "ops")
CELLS = ("eu", "us")
DEFAULT_XREGION_PER_DAY = 20


class PolicyDataProblem(Exception):
    """A generated file of the image cannot be used. str() is a plain message with the file name."""


@dataclass(frozen=True)
class Contract:
    contract: str
    caller_kind: str  # agent or system
    agent: str | None
    system: str | None
    projection: str
    purpose: str


@dataclass(frozen=True)
class Policy:
    """The policy data one session service works with."""

    cell: str
    scopes: WallScopes
    role_agents: dict  # role -> {"agents": [...], "steward": bool, ...}
    standing: frozenset  # {(agent, slug)}
    purposes: dict
    contracts: dict  # contract id -> Contract
    caps: dict

    # ---------------------------------------------------------------- wall scopes

    def scope(self, scope_id: object, *, cell: str | None = None) -> WallScope | None:
        """The registered wall scope with this id in `cell` (default: this cell); None for an
        unknown id, for a scope of another cell and for anything that is not one id."""
        if not isinstance(scope_id, str):
            return None
        try:
            scope = self.scopes.get(scope_id)
        except KeyError:
            return None
        return scope if scope.cell == (cell or self.cell) else None

    def scopes_of(self, cell: str) -> list[WallScope]:
        return [self.scopes.get(scope_id) for scope_id in self.scopes.ids()
                if self.scopes.get(scope_id).cell == cell]

    def registered_walls(self, cell: str | None = None) -> frozenset[str]:
        return self.scopes.walls_of_cell(cell or self.cell)

    # ---------------------------------------------------------------- roles and agents

    def agents_of_roles(self, roles: list[str]) -> list[str]:
        """The agents the roles allow, in the order of role_agents (roles in the order of the
        table, agents in each role's order), without repeats."""
        held = set(roles)
        out: list[str] = []
        for role, entry in self.role_agents.items():
            if role in held:
                for agent in entry.get("agents", []):
                    if agent not in out:
                        out.append(agent)
        return out

    def role_flag(self, roles: list[str], flag: str) -> bool:
        return any(self.role_agents.get(role, {}).get(flag) is True for role in roles)

    def has_standing_build(self, agent: str, scope: WallScope) -> bool:
        return (agent, scope.slug) in self.standing

    # ---------------------------------------------------------------- contracts

    def agent_contract(self, agent: str) -> Contract | None:
        """The contract whose caller is this agent (api/session-service.md, 5.3, step 4)."""
        found = [c for c in self.contracts.values() if c.caller_kind == "agent" and c.agent == agent]
        return found[0] if len(found) == 1 else None

    def projection_contract(self, projection: str) -> Contract | None:
        """The agent contract of a projection (5.6: the contract of a build-test session)."""
        found = [c for c in self.contracts.values() if c.caller_kind == "agent" and c.projection == projection]
        return found[0] if len(found) == 1 else None

    def registered_systems(self) -> list[str]:
        return sorted(c.system for c in self.contracts.values() if c.caller_kind == "system" and c.system)

    def system_clients(self) -> list[str]:
        """The client ids of the registered systems: sys-<system> (section 4)."""
        return [f"sys-{system}" for system in self.registered_systems()]

    def xregion_per_day(self) -> int:
        value = self.caps.get("xregion_sessions_per_person_per_day", DEFAULT_XREGION_PER_DAY)
        return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else DEFAULT_XREGION_PER_DAY


def _read_json(path: str) -> object:
    if not os.path.isfile(path):
        raise PolicyDataProblem(
            f"{path} is missing. The schema compiler writes the generated files and the image copies them "
            "at build time (docs/contracts/generated-layout.md, 7.1).")
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError, RecursionError):
        raise PolicyDataProblem(f"{path} cannot be read as JSON.") from None


def _contracts_from(data: dict, folder: str) -> dict:
    """The contracts of data.json, checked against the compiled contract files."""
    contracts: dict[str, Contract] = {}
    for name, entry in (data.get("contracts") or {}).items():
        caller = entry.get("caller") or {}
        kind = caller.get("kind")
        if kind not in ("agent", "system") or not isinstance(entry.get("projection"), str) \
                or not isinstance(entry.get("purpose"), str):
            raise PolicyDataProblem(f"the contract {name} of the policy data has no caller, projection or purpose.")
        contracts[name] = Contract(contract=name, caller_kind=kind, agent=caller.get("agent"),
                                   system=caller.get("system"), projection=entry["projection"],
                                   purpose=entry["purpose"])
    if not os.path.isdir(folder):
        raise PolicyDataProblem(f"the folder {folder} of compiled contracts is missing.")
    files = sorted(name[:-5] for name in os.listdir(folder) if name.endswith(".json"))
    if files != sorted(contracts):
        raise PolicyDataProblem(
            f"the compiled contracts in {folder} and the contracts of the policy data differ. "
            "Both come from one run of the schema compiler.")
    for name in files:
        document = _read_json(os.path.join(folder, name + ".json"))
        caller = document.get("caller") if isinstance(document, dict) else None
        expected = contracts[name]
        if not isinstance(caller, dict) or caller.get("kind") != expected.caller_kind \
                or caller.get("system") != expected.system or caller.get("agent") != expected.agent:
            raise PolicyDataProblem(f"the caller of {folder}/{name}.json differs from the policy data.")
    return contracts


def load_policy(cell: str, path: str = DEFAULT_POLICY_DATA, contracts_dir: str = CONTRACTS_DIR) -> Policy:
    document = _read_json(path)
    data = document.get("ifp", document) if isinstance(document, dict) else None
    if not isinstance(data, dict):
        raise PolicyDataProblem(f"{path} is not the policy data (an object with the key ifp).")
    try:
        scopes = WallScopes.from_policy_data(data)
    except (PolicyDataError, KeyError, TypeError, ValueError):
        raise PolicyDataProblem(f"{path}: the wall scopes cannot be used.") from None
    role_agents = data.get("role_agents")
    purposes = data.get("purposes")
    caps = data.get("caps") or {}
    standing_list = data.get("standing_builds")
    if not isinstance(role_agents, dict) or not isinstance(purposes, dict) or not isinstance(standing_list, list) \
            or not isinstance(caps, dict):
        raise PolicyDataProblem(f"{path} lacks role_agents, purposes or standing_builds.")
    standing = frozenset((pair.get("agent"), pair.get("scope")) for pair in standing_list if isinstance(pair, dict))
    contracts = _contracts_from(data, contracts_dir)
    policy = Policy(cell=cell, scopes=scopes, role_agents=role_agents, standing=standing, purposes=purposes,
                    contracts=contracts, caps=caps)
    if not policy.scopes_of(cell):
        raise PolicyDataProblem(f"{path} registers no wall scope for cell {cell}.")
    for agent in AGENTS:
        if any(a == agent for a, _ in standing) and policy.agent_contract(agent) is None:
            raise PolicyDataProblem(f"{path}: the agent {agent} has standing builds but not exactly one contract.")
    return policy
