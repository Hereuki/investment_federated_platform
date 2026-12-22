#!/usr/bin/env python3
"""Make the Keycloak realm file: the hand-written template plus the demo users.

    deploy/keycloak/realm-ifp.template.json   realm settings, groups, client scopes, clients
  + deploy/keycloak/demo-users.yaml           the one source of the demo users
  = deploy/keycloak/realm-ifp.json            committed; baked into the image ifp/keycloak

The contract: docs/contracts/api/keycloak-realm.md, sections 4 and 8.

There is no render job at start. A person renders the file again after changing one of the
two sources, and commits it. With nothing on the host but Docker, from the repository root:

    docker build -f deploy/images/keycloak/Dockerfile --target realm-export \
        --output type=local,dest=deploy/keycloak .

With Python on the host:  python tools/render_realm.py

The "test" stage of the Keycloak image runs this script with --check and fails when the
committed realm file is not what this script produces.

Exit codes: 0 written (or, with --check, up to date); 1 with --check: the file is stale;
2 a source file breaks one of its rules.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
import uuid

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_SOURCE = ROOT / "deploy" / "keycloak" / "demo-users.yaml"
DEFAULT_TEMPLATE = ROOT / "deploy" / "keycloak" / "realm-ifp.template.json"
DEFAULT_TARGET = ROOT / "deploy" / "keycloak" / "realm-ifp.json"

REALM = "ifp"
CELLS = ("eu", "us")
USER_ID_BASE = "https://ifp.example/users/"  # the id of a user is uuid5(NAMESPACE_URL, base + name)


class DemoUsersError(ValueError):
    """A source file breaks one of its rules."""


# --------------------------------------------------------------------------- reading


def load_demo_users(path: pathlib.Path = DEFAULT_SOURCE) -> dict:
    with path.open(encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    validate(data)
    return data


def load_template(path: pathlib.Path = DEFAULT_TEMPLATE) -> dict:
    with path.open(encoding="utf-8") as handle:
        template = json.load(handle)
    if not isinstance(template, dict) or template.get("realm") != REALM:
        raise DemoUsersError(f"{path.name}: realm must be '{REALM}'")
    if "users" in template:
        raise DemoUsersError(f"{path.name}: the template holds no users; they come from demo-users.yaml")
    return template


def _walls(data: dict) -> dict:
    return {wall["id"]: wall for wall in data["walls"]}


def user_walls(user: dict) -> list[str]:
    """The walls a person is inside: mandates first, then restricted lists."""
    return list(user.get("mandates") or []) + list(user.get("restricted_lists") or [])


def password_of(user: dict) -> str:
    """The fixed demo password: "demo-" + user name."""
    return "demo-" + user["username"]


def validate(data: dict) -> None:
    """Refuse a file that would give a wrong realm."""
    if not isinstance(data, dict) or data.get("version") != 1:
        raise DemoUsersError("demo-users.yaml: version must be 1")
    if data.get("realm") != REALM:
        raise DemoUsersError(f"demo-users.yaml: realm must be '{REALM}'")

    roles = set(data["job_roles"])
    regions = set(data["regions"])
    walls = _walls(data)
    scopes = {scope["id"]: scope for scope in data["wall_scopes"]}
    for wall in walls.values():
        if wall["kind"] not in ("mandate", "restricted_list"):
            raise DemoUsersError(f"wall {wall['id']}: unknown kind '{wall['kind']}'")
        if wall["cell"] not in CELLS:
            raise DemoUsersError(f"wall {wall['id']}: unknown cell '{wall['cell']}'")
    for scope in scopes.values():
        for wall_id in scope["walls"]:
            if wall_id not in walls:
                raise DemoUsersError(f"wall scope {scope['id']}: unknown wall '{wall_id}'")
            if walls[wall_id]["cell"] != scope["cell"]:
                raise DemoUsersError(f"wall scope {scope['id']}: wall '{wall_id}' is of another cell")

    seen: set[str] = set()
    for user in data["users"]:
        name = user.get("username", "")
        if not name or name != name.lower() or " " in name:
            raise DemoUsersError(f"user '{name}': the user name must be lower case without spaces")
        if name in seen:
            raise DemoUsersError(f"user '{name}': listed twice")
        seen.add(name)
        if "password" in user:
            raise DemoUsersError(f"user '{name}': no password is written; it is always 'demo-{name}'")
        for field in ("first_name", "last_name"):
            if not isinstance(user.get(field), str) or not user[field]:
                raise DemoUsersError(f"user '{name}': {field} is missing")
        if user.get("role") is not None and user["role"] not in roles:
            raise DemoUsersError(f"user '{name}': unknown job role '{user['role']}'")
        for region in user.get("regions") or []:
            if region not in regions:
                raise DemoUsersError(f"user '{name}': unknown region '{region}'")
        for field, kind in (("mandates", "mandate"), ("restricted_lists", "restricted_list")):
            for wall_id in user.get(field) or []:
                if wall_id not in walls:
                    raise DemoUsersError(f"user '{name}': unknown wall '{wall_id}'")
                if walls[wall_id]["kind"] != kind:
                    raise DemoUsersError(f"user '{name}': '{wall_id}' does not belong under {field}")
        for scope_id in user.get("working_contexts") or []:
            if scope_id not in scopes:
                raise DemoUsersError(f"user '{name}': unknown working context '{scope_id}'")
        expected = working_contexts(data, user)
        if set(user.get("working_contexts") or []) != set(expected):
            raise DemoUsersError(
                f"user '{name}': working_contexts {sorted(user.get('working_contexts') or [])} "
                f"do not follow the rule, which gives {sorted(expected)}"
            )


def working_contexts(data: dict, user: dict) -> list[str]:
    """The rule of demo-world.md, section 4.

    A working context of a person is a named scope whose walls are all among the
    person's walls, whose region is among the person's regions, and for which at
    least one agent the person's role may use has a standing build.
    """
    agents = set(data["role_agents"].get(user.get("role") or "", []))
    standing = {(build["agent"], build["scope"]) for build in data["standing_builds"]}
    result = []
    for scope in data["wall_scopes"]:
        if scope.get("steward_only"):
            continue
        if scope["cell"].upper() not in (user.get("regions") or []):
            continue
        if not set(scope["walls"]) <= set(user_walls(user)):
            continue
        if not any((agent, scope["slug"]) in standing for agent in agents):
            continue
        result.append(scope["id"])
    return result


def group_paths(user: dict) -> list[str]:
    """The Keycloak group paths of one person (keycloak-realm.md, section 8.1)."""
    paths = []
    if user.get("role"):
        paths.append(f"/roles/{user['role']}")
    paths += [f"/regions/{region}" for region in user.get("regions") or []]
    paths += [f"/mandates/{wall_id}" for wall_id in user.get("mandates") or []]
    paths += [f"/restricted-lists/{wall_id}" for wall_id in user.get("restricted_lists") or []]
    return paths


# --------------------------------------------------------------------------- the realm


def user_id(username: str) -> str:
    """The same id ("sub") after every reset."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, USER_ID_BASE + username))


def _user(user: dict) -> dict:
    return {
        "id": user_id(user["username"]),
        "username": user["username"],
        "firstName": user["first_name"],
        "lastName": user["last_name"],
        "enabled": True,
        "emailVerified": True,
        "requiredActions": [],
        "credentials": [{"type": "password", "value": password_of(user), "temporary": False}],
        "groups": group_paths(user),
    }


def _template_groups(template: dict) -> set[str]:
    return {
        child["path"]
        for parent in template.get("groups", [])
        for child in parent.get("subGroups", [])
    }


def build_realm(data: dict, template: dict | None = None) -> dict:
    """The template with the users added. Every group a user is put in must be in the template."""
    realm = json.loads(json.dumps(template if template is not None else load_template()))
    known = _template_groups(realm)
    users = [_user(user) for user in data["users"]]
    for user in users:
        for path in user["groups"]:
            if path not in known:
                raise DemoUsersError(f"user '{user['username']}': the template has no group '{path}'")
    realm["users"] = users
    return realm


def render(data: dict, template: dict | None = None) -> str:
    """The realm file as text: sorted keys, two spaces, LF, final newline."""
    return json.dumps(build_realm(data, template), indent=2, sort_keys=True, ensure_ascii=True) + "\n"


# --------------------------------------------------------------------------- command line


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Make realm-ifp.json from the template and demo-users.yaml.")
    parser.add_argument("--source", type=pathlib.Path, default=DEFAULT_SOURCE)
    parser.add_argument("--template", type=pathlib.Path, default=DEFAULT_TEMPLATE)
    parser.add_argument("--out", type=pathlib.Path, default=DEFAULT_TARGET)
    parser.add_argument("--check", action="store_true", help="write nothing; fail if --out is stale")
    args = parser.parse_args(argv)

    try:
        text = render(load_demo_users(args.source), load_template(args.template))
    except DemoUsersError as error:
        print(f"render_realm: {error}", file=sys.stderr)
        return 2

    if args.check:
        current = args.out.read_bytes().decode("utf-8") if args.out.exists() else ""
        if current != text:
            print(
                f"render_realm: {args.out.name} is not what the template and demo-users.yaml give. "
                "Render it again (see the top of tools/render_realm.py) and commit it.",
                file=sys.stderr,
            )
            return 1
        print(f"render_realm: {args.out.name} is up to date")
        return 0

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    print(f"render_realm: wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
