"""What registry-api reads from the policy data of its image (api/registry-api.md, section 3).

File: /app/generated/policy/data.json, key "ifp" (generated-layout.md, 7.8):
  wall_scopes, walls   the registered wall scopes (read with ifp_common.walls)
  contracts            which projections exist (and the projection of each agent's contract)
  standing_builds      the standing builds of each cell ({agent, scope}); their projections
                       count inside caps.slots_per_cell once switched to Neo4j (section 3)
  caps                 requested_build_ttl_hours (default 24),
                       requested_builds_per_person_per_day (default 3), slots_per_cell,
                       build_row_cap (default 50000)

The file is read once, at start. A file that is missing or wrong stops the start with a
message that names it. A file that registers nothing (the placeholder of the skeleton) is
accepted: the service starts, and every wall scope and projection is unknown.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from ifp_common.walls import DEFAULT_POLICY_DATA, WallScope, WallScopes

DEFAULT_TTL_HOURS = 24
DEFAULT_REQUESTED_PER_PERSON_PER_DAY = 3
DEFAULT_BUILD_ROW_CAP = 50000  # the platform cap on the rows of one build (data-model.md, 3.3)


class PolicyDataProblem(Exception):
    """The policy data of the image cannot be used. str() is a plain message with the file name."""


@dataclass(frozen=True)
class Policy:
    """The policy data one registry works with."""

    cell: str
    scopes: WallScopes
    projections: frozenset[str]
    requested_build_ttl_hours: int
    requested_builds_per_person_per_day: int
    slots_per_cell: int | None  # None: the file does not say
    build_row_cap: int = DEFAULT_BUILD_ROW_CAP
    # The projection of each standing build of a cell (one entry per build; the same list holds
    # in each cell): research, research, risk, ...
    standing_projections: tuple[str, ...] = ()

    def scope(self, scope_id: object) -> WallScope | None:
        """The registered wall scope of THIS cell with this id; None for an unknown id and
        for a scope of the other cell. One id only: a text that names two scopes is unknown."""
        if not isinstance(scope_id, str):
            return None
        try:
            scope = self.scopes.get(scope_id)
        except KeyError:
            return None
        return scope if scope.cell == self.cell else None

    def scope_ids(self) -> list[str]:
        return [scope_id for scope_id in self.scopes.ids() if self.scope(scope_id) is not None]

    def is_empty(self) -> bool:
        return not self.scope_ids() or not self.projections


def _cap(caps: dict, name: str, default: int | None, path: str) -> int | None:
    value = caps.get(name, default)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise PolicyDataProblem(f"The policy data file {path} cannot be used: caps.{name} is not a whole number above 0.")
    return value


def from_document(document: object, cell: str, path: str = DEFAULT_POLICY_DATA) -> Policy:
    """The policy of a parsed data.json."""
    if not isinstance(document, dict) or not isinstance(document.get("ifp"), dict):
        raise PolicyDataProblem(f'The policy data file {path} cannot be used: it has no object under the key "ifp".')
    data = document["ifp"]
    try:
        scopes = WallScopes.from_policy_data(data)
    except (ValueError, TypeError) as exc:
        raise PolicyDataProblem(f"The policy data file {path} cannot be used: {exc}") from None

    contracts = data.get("contracts", {})
    if not isinstance(contracts, dict):
        raise PolicyDataProblem(f'The policy data file {path} cannot be used: "contracts" is not an object.')
    projections = set()
    agent_projection: dict[str, str] = {}
    for name, contract in contracts.items():
        projection = contract.get("projection") if isinstance(contract, dict) else None
        if not isinstance(projection, str) or not projection:
            raise PolicyDataProblem(
                f"The policy data file {path} cannot be used: the contract {name!r} names no projection."
            )
        projections.add(projection)
        caller = contract.get("caller")
        if isinstance(caller, dict) and caller.get("kind") == "agent" and isinstance(caller.get("agent"), str):
            agent_projection[caller["agent"]] = projection

    standing = data.get("standing_builds", [])
    if not isinstance(standing, list):
        raise PolicyDataProblem(f'The policy data file {path} cannot be used: "standing_builds" is not a list.')
    standing_projections = []
    for entry in standing:
        agent = entry.get("agent") if isinstance(entry, dict) else None
        if agent not in agent_projection:
            raise PolicyDataProblem(
                f"The policy data file {path} cannot be used: a standing build names the agent {agent!r}, "
                "which has no contract."
            )
        standing_projections.append(agent_projection[agent])

    caps = data.get("caps", {})
    if not isinstance(caps, dict):
        raise PolicyDataProblem(f'The policy data file {path} cannot be used: "caps" is not an object.')
    return Policy(
        cell=cell,
        scopes=scopes,
        projections=frozenset(projections),
        requested_build_ttl_hours=_cap(caps, "requested_build_ttl_hours", DEFAULT_TTL_HOURS, path),
        requested_builds_per_person_per_day=_cap(
            caps, "requested_builds_per_person_per_day", DEFAULT_REQUESTED_PER_PERSON_PER_DAY, path
        ),
        slots_per_cell=_cap(caps, "slots_per_cell", None, path),
        build_row_cap=_cap(caps, "build_row_cap", DEFAULT_BUILD_ROW_CAP, path),
        standing_projections=tuple(standing_projections),
    )


def load_policy(cell: str, path: str = DEFAULT_POLICY_DATA) -> Policy:
    """Read the policy data file of the image."""
    try:
        with open(path, "rb") as handle:
            document = json.loads(handle.read().decode("utf-8"))
    except FileNotFoundError:
        raise PolicyDataProblem(
            f"The policy data file {path} is missing. The image ifp/registry-api copies it from "
            "generated/policy/data.json (docs/contracts/generated-layout.md, 7.1)."
        ) from None
    except (OSError, ValueError, RecursionError):
        raise PolicyDataProblem(f"The policy data file {path} cannot be used: it is not a JSON document.") from None
    return from_document(document, cell, path)
