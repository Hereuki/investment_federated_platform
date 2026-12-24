"""The demo world the suite expects: who signs in, with which password, and what they see.

Read from the same files as the welcome banner (services/welcome/app/users.py), copies in the
image, never typed into a test:

- /app/realm-ifp.json (deploy/keycloak/realm-ifp.json, the realm Keycloak imports): user name,
  password, job role (group /roles/<role>), cells (groups /regions/<REGION>), display name.
- /app/demo-users.yaml (deploy/keycloak/demo-users.yaml): the working contexts of each person,
  as wall scope ids in the order they are shown. Keycloak does not know them.
- /app/generated/policy/data.json (rendered from policy/): the label and cell of each wall
  scope, the agents of each job role (the first is the default of automatic routing) and the
  standing builds (agent x scope slug), which say where an agent has a view to answer from.

The suite asks questions of existing builds only (no build on request, except WEB-14 at the gate).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

import yaml

REALM_FILE = "/app/realm-ifp.json"
USERS_FILE = "/app/demo-users.yaml"
POLICY_FILE = "/app/generated/policy/data.json"

ROLE_PREFIX = "/roles/"
REGION_PREFIX = "/regions/"
CELLS = ("eu", "us")


class DemoWorldError(Exception):
    """The files disagree or are not as expected."""


@dataclass(frozen=True)
class WorkingContext:
    context_id: str  # the wall scope id, e.g. eu-m001
    slug: str  # e.g. m001
    cell: str  # eu or us
    label: str  # e.g. "Mandate M-EU-001 (EU)"


@dataclass(frozen=True)
class Person:
    username: str
    password: str
    display_name: str
    role: str | None
    regions: tuple[str, ...]  # EU, US
    contexts: tuple[WorkingContext, ...]
    agents: tuple[str, ...]  # of the job role, the default first
    steward: bool = False
    oversight: bool = False

    @property
    def cells(self) -> tuple[str, ...]:
        return tuple(region.lower() for region in self.regions)

    def contexts_in(self, cell: str) -> tuple[WorkingContext, ...]:
        return tuple(c for c in self.contexts if c.cell == cell)


@dataclass(frozen=True)
class DemoWorld:
    people: tuple[Person, ...]
    standing_builds: frozenset[tuple[str, str]] = field(default_factory=frozenset)  # (agent, slug)

    def person(self, username: str) -> Person:
        for p in self.people:
            if p.username == username:
                return p
        raise KeyError(username)

    def has_view(self, agent: str, context: WorkingContext) -> bool:
        return (agent, context.slug) in self.standing_builds

    def questions_to_ask(self) -> list[tuple[Person, str, WorkingContext, str]]:
        """WEB-12: for every person and every cell they work in, the first of their working
        contexts (in the order shown) in which the first agent of their job role that has a view
        there can answer: (person, cell, context, agent). People without a context ask nothing."""
        out = []
        for p in self.people:
            for cell in CELLS:
                chosen = None
                for agent in p.agents:
                    for context in p.contexts_in(cell):
                        if self.has_view(agent, context):
                            chosen = (p, cell, context, agent)
                            break
                    if chosen:
                        break
                if chosen:
                    out.append(chosen)
        return out


def _load_json(path: str):
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except OSError as exc:
        raise DemoWorldError(f"{path}: cannot be read ({exc.strerror})") from None
    except json.JSONDecodeError:
        raise DemoWorldError(f"{path}: not JSON") from None


def load(realm_file: str = REALM_FILE, users_file: str = USERS_FILE, policy_file: str = POLICY_FILE) -> DemoWorld:
    realm = _load_json(realm_file)
    policy = _load_json(policy_file)
    try:
        with open(users_file, encoding="utf-8") as handle:
            source = yaml.safe_load(handle)
    except OSError as exc:
        raise DemoWorldError(f"{users_file}: cannot be read ({exc.strerror})") from None

    data = policy.get("ifp") if isinstance(policy, dict) else None
    if not isinstance(data, dict) or not isinstance(data.get("wall_scopes"), dict):
        raise DemoWorldError(f"{policy_file}: expected a map 'ifp.wall_scopes'")
    scopes = {}
    for scope_id, scope in data["wall_scopes"].items():
        scopes[scope_id] = WorkingContext(context_id=scope_id, slug=scope["slug"], cell=scope["cell"], label=scope["label"])
    role_agents = data.get("role_agents") or {}
    builds = frozenset((b["agent"], b["scope"]) for b in data.get("standing_builds") or [])

    contexts_of = {}
    for entry in (source or {}).get("users") or []:
        ids = entry.get("working_contexts") or []
        unknown = [i for i in ids if i not in scopes]
        if unknown:
            raise DemoWorldError(f"{users_file}: {entry.get('username')} names {unknown[0]}, not a wall scope of the policy")
        contexts_of[entry.get("username")] = tuple(scopes[i] for i in ids)

    people = []
    for entry in realm.get("users") or []:
        name = entry.get("username")
        passwords = [c.get("value") for c in entry.get("credentials") or [] if c.get("type") == "password"]
        if len(passwords) != 1 or not passwords[0]:
            raise DemoWorldError(f"{realm_file}: {name} needs exactly one password credential")
        if name not in contexts_of:
            raise DemoWorldError(f"{users_file}: {name} of the realm file is not listed; render the realm again")
        groups = [g for g in entry.get("groups") or [] if isinstance(g, str)]
        roles = [g[len(ROLE_PREFIX):] for g in groups if g.startswith(ROLE_PREFIX)]
        role = roles[0] if roles else None
        grants = role_agents.get(role, {}) if role else {}
        display = " ".join(part for part in (entry.get("firstName"), entry.get("lastName")) if part) or name
        people.append(
            Person(
                username=name,
                password=passwords[0],
                display_name=display,
                role=role,
                regions=tuple(g[len(REGION_PREFIX):] for g in groups if g.startswith(REGION_PREFIX)),
                contexts=contexts_of[name],
                agents=tuple(grants.get("agents") or ()),
                steward=bool(grants.get("steward")),
                oversight=bool(grants.get("oversight")),
            )
        )
    if not people:
        raise DemoWorldError(f"{realm_file}: no user")
    if set(contexts_of) != {p.username for p in people}:
        raise DemoWorldError("the realm file and demo-users.yaml do not list the same people; render the realm again")
    return DemoWorld(people=tuple(people), standing_builds=builds)
