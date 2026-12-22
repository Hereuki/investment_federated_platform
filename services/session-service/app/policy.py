"""The policy data of the image (/app/generated/policy/data.json) and the rules this service
applies itself before it asks opa (api/session-service.md, 5.2 and 5.3)."""

from __future__ import annotations

import json

from ifp_common.walls import DEFAULT_POLICY_DATA

AGENTS = ("research", "risk", "client", "trading", "ops")
AGENT_AUD = ["query-api", "llm-gateway", "ontop-slot", "catalog-api", "audit-service"]
BUILD_TEST_AUD = ["ontop-slot"]
BUILD_TEST_TTL_SECONDS = 900
BUILD_TEST_PURPOSE = "build_verification"
BUILDER_ACTOR = "service:projection-builder"


class Policy:
    def __init__(self, data: dict, cell: str, region: str):
        self.data = data["ifp"] if "ifp" in data else data
        self.cell = cell
        self.region = region

    @classmethod
    def load(cls, cell: str, region: str, path: str = DEFAULT_POLICY_DATA) -> "Policy":
        with open(path, encoding="utf-8") as handle:
            return cls(json.load(handle), cell, region)

    @property
    def scopes(self) -> dict:
        return self.data["wall_scopes"]

    def walls_of_cell(self, cell: str | None = None) -> set:
        cell = cell or self.cell
        return {w for w, info in self.data["walls"].items() if info["cell"] == cell}

    def has_standing_build(self, agent: str, slug: str) -> bool:
        return any(p["agent"] == agent and p["scope"] == slug for p in self.data["standing_builds"])

    def agents_of(self, roles: list) -> list:
        """Agents the roles allow, in the order of role_agents."""
        out: list = []
        for role, entry in self.data["role_agents"].items():
            if role in roles:
                out.extend(a for a in entry["agents"] if a not in out)
        return out

    def role_flag(self, roles: list, flag: str) -> bool:
        return any(self.data["role_agents"].get(r, {}).get(flag) is True for r in roles)

    def agent_contract(self, agent: str) -> tuple[str, dict] | None:
        for name, contract in sorted(self.data["contracts"].items()):
            if contract["caller"].get("kind") == "agent" and contract["caller"].get("agent") == agent:
                return name, contract
        return None

    def projection_contract(self, projection: str) -> tuple[str, dict] | None:
        """The agent contract of a projection (5.6: a build-test session carries it)."""
        for name, contract in sorted(self.data["contracts"].items()):
            if contract["caller"].get("kind") == "agent" and contract.get("projection") == projection:
                return name, contract
        return None

    def scope_entitled(self, scope: dict, ents: dict) -> bool:
        """Rules 1 and 2 of tokens.md, 3.2: region held and every wall of the scope held."""
        return scope["region"] in ents["regions"] and set(scope["walls"]) <= set(ents["walls"])

    def contexts(self, ents: dict, cell: str | None = None) -> list:
        """The working contexts of a person in a cell (5.2)."""
        cell = cell or self.cell
        allowed = self.agents_of(ents["roles"])
        items = []
        for scope_id, scope in sorted(self.scopes.items()):
            if scope["cell"] != cell or scope.get("all_walls"):
                continue
            if not self.scope_entitled(scope, ents):
                continue
            agents = [a for a in allowed if self.has_standing_build(a, scope["slug"])]
            if not agents:
                continue
            items.append({
                "context_id": scope_id, "label": scope["label"], "region": scope["region"],
                "walls": sorted(scope["walls"]), "walled": bool(scope["walls"]),
                "agents": agents, "default_agent": agents[0],
            })
        return items
