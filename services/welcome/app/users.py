"""The demo logins, read from the one source file deploy/keycloak/demo-users.yaml.

The image holds a copy of that file at /app/demo-users.yaml. The Keycloak realm is made from
the same file, so the table this job prints and the logins that work cannot drift apart.

The password of a demo user is never written in the file: it is always "demo-" + user name.
The labels of the working contexts come from the policy: the named wall scopes of
policy/wall_scopes.yaml, which the image holds at /app/policy/wall_scopes.yaml, or the policy
data generated/policy/data.json rendered from it (see load_labels). They are the labels the
policy engine and the session service use. A working context that is not a wall scope of the
policy is refused.
"""

from __future__ import annotations

from dataclasses import dataclass

import yaml

USERS_FILE = "/app/demo-users.yaml"
SCOPES_FILE = "/app/policy/wall_scopes.yaml"


class UsersFileError(Exception):
    """The source file is not as expected. Found by the tests when the image is built."""


@dataclass(frozen=True)
class DemoUser:
    username: str
    password: str
    role: str | None
    regions: tuple[str, ...]
    contexts: tuple[str, ...]  # labels of the working contexts, in the order of the file


def load_labels(path: str = SCOPES_FILE) -> dict[str, str]:
    """Wall scope id -> label, from the policy's named wall scopes.

    Two forms are read: the policy source policy/wall_scopes.yaml (a list "scopes" of
    {id, label, ...}) and the rendered policy data generated/policy/data.json (a map
    "ifp.wall_scopes" of id -> {label, ...}; docs/contracts/api/jobs.md names this file). The
    image holds the first until the schema compiler writes the second; both give the same
    labels. (JSON is read by the YAML parser as well.)
    """
    try:
        with open(path, encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
    except OSError as exc:
        raise UsersFileError(f"{path}: cannot be read ({exc.strerror})") from None
    except yaml.YAMLError:
        raise UsersFileError(f"{path}: not YAML or JSON") from None
    if isinstance(data, dict) and isinstance(data.get("ifp"), dict):
        mapping = data["ifp"].get("wall_scopes")
        if not isinstance(mapping, dict) or not mapping:
            raise UsersFileError(f"{path}: expected a map 'ifp.wall_scopes'")
        entries = [dict(scope, id=scope_id) if isinstance(scope, dict) else None for scope_id, scope in mapping.items()]
    elif isinstance(data, dict) and isinstance(data.get("scopes"), list) and data["scopes"]:
        entries = data["scopes"]
    else:
        raise UsersFileError(f"{path}: expected a list 'scopes' or a map 'ifp.wall_scopes'")
    labels = {}
    for scope in entries:
        if not isinstance(scope, dict) or not isinstance(scope.get("id"), str) or not isinstance(scope.get("label"), str):
            raise UsersFileError(f"{path}: every wall scope needs an id and a label")
        labels[scope["id"]] = scope["label"]
    return labels


def load_users(path: str = USERS_FILE, scopes_file: str = SCOPES_FILE) -> list[DemoUser]:
    with open(path, encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    if not isinstance(data, dict) or not isinstance(data.get("users"), list) or not data["users"]:
        raise UsersFileError("demo-users.yaml: expected a list 'users'")
    labels = load_labels(scopes_file)

    users = []
    for entry in data["users"]:
        if not isinstance(entry, dict):
            raise UsersFileError("demo-users.yaml: every user is a mapping")
        if not isinstance(entry.get("username"), str) or not entry["username"]:
            raise UsersFileError("demo-users.yaml: a user has no username")
        contexts = []
        for scope_id in entry.get("working_contexts") or []:
            if scope_id not in labels:
                raise UsersFileError(
                    f"demo-users.yaml: {entry['username']} names {scope_id}, which is not a wall scope of the policy"
                )
            contexts.append(labels[scope_id])
        role = entry.get("role")
        users.append(
            DemoUser(
                username=entry["username"],
                password="demo-" + entry["username"],
                role=str(role) if role else None,
                regions=tuple(str(region) for region in entry.get("regions") or []),
                contexts=tuple(contexts),
            )
        )
    names = [user.username for user in users]
    if len(set(names)) != len(names):
        raise UsersFileError("demo-users.yaml: a user name is listed twice")
    return users
