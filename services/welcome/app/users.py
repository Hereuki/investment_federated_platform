"""The demo logins, read from the Keycloak realm file that Keycloak imports.

Two files, both copies in the image:

- /app/realm-ifp.json, the committed realm file deploy/keycloak/realm-ifp.json. Keycloak
  imports exactly this file at its first start. The logins are read from it: the user name,
  the password of the user's password credential, the job role (group /roles/<role>) and the
  cells (groups /regions/<REGION>). So the logins printed are the logins Keycloak holds.
- /app/demo-users.yaml, the one source file deploy/keycloak/demo-users.yaml from which
  tools/render_realm.py makes the realm file. It gives the order of the table and the
  working contexts, which Keycloak does not know.

The two must name the same people in the same order, with the same job role and cells. If
they do not, the job stops: the realm file was edited by hand or not rendered again.

The labels of the working contexts come from the policy: the named wall scopes of
policy/wall_scopes.yaml, which the image holds at /app/policy/wall_scopes.yaml, or the policy
data generated/policy/data.json rendered from it (see load_labels). They are the labels the
policy engine and the session service use. A working context that is not a wall scope of the
policy is refused.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

import yaml

USERS_FILE = "/app/demo-users.yaml"
REALM_FILE = "/app/realm-ifp.json"
SCOPES_FILE = "/app/policy/wall_scopes.yaml"

ROLE_PREFIX = "/roles/"
REGION_PREFIX = "/regions/"


class UsersFileError(Exception):
    """The source file is not as expected. Found by the tests when the image is built."""


@dataclass(frozen=True)
class DemoUser:
    username: str
    password: str
    role: str | None
    regions: tuple[str, ...]
    contexts: tuple[str, ...]  # labels of the working contexts, in the order of the file


@dataclass(frozen=True)
class RealmLogin:
    """One person as the realm file gives it to Keycloak."""

    username: str
    password: str
    role: str | None
    regions: tuple[str, ...]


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


def load_realm_logins(path: str = REALM_FILE) -> list[RealmLogin]:
    """The people of the realm file, in its order: user name, password, job role, cells."""
    try:
        with open(path, encoding="utf-8") as handle:
            realm = json.load(handle)
    except OSError as exc:
        raise UsersFileError(f"{path}: cannot be read ({exc.strerror})") from None
    except json.JSONDecodeError:
        raise UsersFileError(f"{path}: not JSON") from None
    if not isinstance(realm, dict) or not isinstance(realm.get("users"), list) or not realm["users"]:
        raise UsersFileError(f"{path}: expected a realm with a list 'users'")
    logins = []
    for entry in realm["users"]:
        if not isinstance(entry, dict) or not isinstance(entry.get("username"), str) or not entry["username"]:
            raise UsersFileError(f"{path}: a user has no username")
        name = entry["username"]
        if entry.get("enabled") is not True:
            raise UsersFileError(f"{path}: {name} is not enabled, so the login would not work")
        passwords = [
            credential.get("value")
            for credential in entry.get("credentials") or []
            if isinstance(credential, dict) and credential.get("type") == "password"
        ]
        if len(passwords) != 1 or not isinstance(passwords[0], str) or not passwords[0]:
            raise UsersFileError(f"{path}: {name} needs exactly one password credential")
        groups = [group for group in entry.get("groups") or [] if isinstance(group, str)]
        roles = [group[len(ROLE_PREFIX):] for group in groups if group.startswith(ROLE_PREFIX)]
        if len(roles) > 1:
            raise UsersFileError(f"{path}: {name} has more than one job role")
        logins.append(
            RealmLogin(
                username=name,
                password=passwords[0],
                role=roles[0] if roles else None,
                regions=tuple(group[len(REGION_PREFIX):] for group in groups if group.startswith(REGION_PREFIX)),
            )
        )
    return logins


def load_users(path: str = USERS_FILE, scopes_file: str = SCOPES_FILE, realm_file: str = REALM_FILE) -> list[DemoUser]:
    with open(path, encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    if not isinstance(data, dict) or not isinstance(data.get("users"), list) or not data["users"]:
        raise UsersFileError("demo-users.yaml: expected a list 'users'")
    labels = load_labels(scopes_file)

    entries = []
    for entry in data["users"]:
        if not isinstance(entry, dict):
            raise UsersFileError("demo-users.yaml: every user is a mapping")
        if not isinstance(entry.get("username"), str) or not entry["username"]:
            raise UsersFileError("demo-users.yaml: a user has no username")
        entries.append(entry)
    names = [entry["username"] for entry in entries]
    if len(set(names)) != len(names):
        raise UsersFileError("demo-users.yaml: a user name is listed twice")

    logins = load_realm_logins(realm_file)
    if [login.username for login in logins] != names:
        raise UsersFileError(
            "the realm file and demo-users.yaml do not list the same people in the same order; "
            "render the realm file again (tools/render_realm.py)"
        )

    users = []
    for entry, login in zip(entries, logins):
        role = entry.get("role")
        role = str(role) if role else None
        regions = tuple(str(region) for region in entry.get("regions") or [])
        if (login.role, login.regions) != (role, regions):
            raise UsersFileError(
                f"the realm file and demo-users.yaml disagree about {login.username}'s job role or cells; "
                "render the realm file again (tools/render_realm.py)"
            )
        contexts = []
        for scope_id in entry.get("working_contexts") or []:
            if scope_id not in labels:
                raise UsersFileError(
                    f"demo-users.yaml: {login.username} names {scope_id}, which is not a wall scope of the policy"
                )
            contexts.append(labels[scope_id])
        users.append(
            DemoUser(
                username=login.username,
                password=login.password,
                role=login.role,
                regions=login.regions,
                contexts=tuple(contexts),
            )
        )
    return users
