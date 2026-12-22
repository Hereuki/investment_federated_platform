"""KCK cases of docs/test-plans/keycloak-realm.md that are checks of files (level L1).

They need no Keycloak. They run in the "test" stage of deploy/images/keycloak/Dockerfile:

    docker build -f deploy/images/keycloak/Dockerfile --target test .

KCK-01  the realm file parses; every demo user has a role, a cell and a group, or is the one
        user with no working context; no real e-mail address, no name of a real person.
KCK-02  the realm against policy/: every mandate and restricted list of a group is a
        registered wall; every job role is in the role -> agent table.
KCK-12  (the static half) no Compose file publishes a port of Keycloak; only the front door
        publishes the sign-in port, on 127.0.0.1. The running half is in tests/l2.sh and
        tests/stack.sh.
KCK-18  (the file half, EU cell) two compliance officers and one data steward work in the EU
        cell. The running half is in tests/signin_test.py.

Scope of this branch: the EU cell. The realm is one file for both cells, so KCK-01 and
KCK-02 check all of it; KCK-18 checks the EU cell only.
"""

from __future__ import annotations

import json
import pathlib
import re

import pytest
import yaml

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
REALM_FILE = ROOT / "deploy" / "keycloak" / "realm-ifp.json"
SOURCE = ROOT / "deploy" / "keycloak" / "demo-users.yaml"
POLICY = ROOT / "policy"
COMPOSE = ROOT / "deploy" / "compose"

# Words the demo names are made of: a first name and the job (or a word for none). The last
# name of every demo person is one of these, so the names are visibly invented.
INVENTED_LAST_NAMES = {"Research", "Risk", "Client", "Trader", "Ops", "Steward", "Compliance", "None", "Global"}
GROUP_KINDS = {"/roles/", "/regions/", "/mandates/", "/restricted-lists/"}


def load_yaml(path: pathlib.Path):
    with path.open(encoding="utf-8") as handle:
        return yaml.safe_load(handle)


@pytest.fixture(scope="module")
def realm() -> dict:
    with REALM_FILE.open(encoding="utf-8") as handle:
        return json.load(handle)


@pytest.fixture(scope="module")
def source() -> dict:
    return load_yaml(SOURCE)


def paths_of(user: dict, prefix: str) -> list[str]:
    return [group[len(prefix):] for group in user.get("groups", []) if group.startswith(prefix)]


# ---------------------------------------------------------------- KCK-01


def test_kck01_the_realm_file_parses_and_is_realm_ifp(realm):
    assert realm["realm"] == "ifp"
    assert realm["enabled"] is True
    assert len(realm["users"]) == 16


def test_kck01_every_user_has_a_role_a_cell_and_a_group_or_is_the_user_without_a_context(realm, source):
    contexts = {user["username"]: user["working_contexts"] for user in source["users"]}
    without = []
    for user in realm["users"]:
        roles = paths_of(user, "/roles/")
        regions = paths_of(user, "/regions/")
        if not roles and not regions:
            # Only a person with no working context at all may have no role and no cell
            # (nina.none: she signs in and sees "You have no working context").
            assert user["groups"] == [] and contexts[user["username"]] == [], user["username"]
            without.append(user["username"])
            continue
        assert len(roles) == 1, user["username"]
        assert regions and set(regions) <= {"EU", "US"}, user["username"]
        # At least one group behind a wall, or the "no wall" context (a public scope).
        walls = paths_of(user, "/mandates/") + paths_of(user, "/restricted-lists/")
        public = [c for c in contexts[user["username"]] if c.endswith("-public")]
        assert walls or public, user["username"]
        for group in user["groups"]:
            assert any(group.startswith(kind) for kind in GROUP_KINDS), (user["username"], group)
    assert without == ["nina.none"]


def test_kck01_every_user_can_sign_in_with_a_password_and_no_extra_step(realm):
    for user in realm["users"]:
        assert user["enabled"] is True and user["requiredActions"] == [], user["username"]
        passwords = [c for c in user["credentials"] if c["type"] == "password"]
        assert passwords == [{"type": "password", "value": "demo-" + user["username"], "temporary": False}]


def test_kck01_no_mail_address_in_the_realm_file():
    text = REALM_FILE.read_text(encoding="utf-8")
    assert not re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text)
    assert "@" not in text


def test_kck01_no_user_has_an_email_field_or_an_attribute(realm):
    for user in realm["users"]:
        assert "email" not in user and "attributes" not in user, user["username"]


def test_kck01_no_name_of_a_real_person(realm):
    # The names are a first name and the person's job: "Rob Risk", "Clara Client". The user
    # name is the same two words, lower case, joined by a dot.
    for user in realm["users"]:
        assert user["lastName"] in INVENTED_LAST_NAMES, user["username"]
        assert user["username"] == f"{user['firstName']}.{user['lastName']}".lower()


def test_kck01_the_realm_says_it_is_a_demo(realm):
    assert "(DEMO)" in realm["displayName"]


# ---------------------------------------------------------------- KCK-02


@pytest.fixture(scope="module")
def policy_walls() -> dict:
    return {wall["id"]: wall for wall in load_yaml(POLICY / "walls.yaml")["walls"]}


@pytest.fixture(scope="module")
def policy_roles() -> dict:
    return load_yaml(POLICY / "role_agents.yaml")["roles"]


def subgroups(realm: dict, parent: str) -> set[str]:
    group = next(g for g in realm["groups"] if g["name"] == parent)
    return {sub["name"] for sub in group.get("subGroups", [])}


def test_kck02_every_mandate_group_is_a_registered_mandate_wall(realm, policy_walls):
    for name in subgroups(realm, "mandates"):
        assert name in policy_walls and policy_walls[name]["kind"] == "mandate", name


def test_kck02_every_restricted_list_group_is_a_registered_restricted_list_wall(realm, policy_walls):
    for name in subgroups(realm, "restricted-lists"):
        assert name in policy_walls and policy_walls[name]["kind"] == "restricted_list", name


def test_kck02_every_registered_wall_is_a_group(realm, policy_walls):
    groups = subgroups(realm, "mandates") | subgroups(realm, "restricted-lists")
    assert set(policy_walls) == groups


def test_kck02_every_job_role_group_is_in_the_role_to_agent_table(realm, policy_roles):
    assert subgroups(realm, "roles") == set(policy_roles)


def test_kck02_every_wall_a_user_holds_is_registered_for_a_cell_of_the_user(realm, policy_walls):
    for user in realm["users"]:
        regions = {region.lower() for region in paths_of(user, "/regions/")}
        for wall in paths_of(user, "/mandates/") + paths_of(user, "/restricted-lists/"):
            assert wall in policy_walls, (user["username"], wall)
            assert policy_walls[wall]["cell"] in regions, (user["username"], wall)


def test_kck02_every_role_a_user_holds_is_in_the_role_to_agent_table(realm, policy_roles):
    for user in realm["users"]:
        for role in paths_of(user, "/roles/"):
            assert role in policy_roles, (user["username"], role)


def test_kck02_regions_are_the_regions_of_the_policy_wall_scopes(realm):
    scopes = load_yaml(POLICY / "wall_scopes.yaml")["scopes"]
    assert subgroups(realm, "regions") == {scope["region"] for scope in scopes}


def test_kck02_every_working_context_of_the_source_is_a_policy_wall_scope(source):
    scopes = {scope["id"] for scope in load_yaml(POLICY / "wall_scopes.yaml")["scopes"]}
    for user in source["users"]:
        assert set(user["working_contexts"]) <= scopes, user["username"]


# ---------------------------------------------------------------- KCK-12 (the files)


def compose_services() -> dict:
    services = {}
    for name in ("global.yaml", "cell-eu.yaml", "cell-us.yaml"):
        services.update(load_yaml(COMPOSE / name).get("services", {}))
    return services


def test_kck12_keycloak_publishes_no_port():
    keycloak = compose_services()["keycloak"]
    assert "ports" not in keycloak
    assert keycloak.get("network_mode") is None


def test_kck12_no_service_publishes_the_management_port_or_a_keycloak_port():
    for name, service in compose_services().items():
        for port in service.get("ports", []):
            text = str(port)
            assert text.startswith("127.0.0.1:"), (name, text)
            assert not text.endswith(":9000"), (name, text)
    edge = compose_services()["edge"]
    assert "127.0.0.1:8082:8082" in edge["ports"]


def test_kck12_no_administrator_is_configured():
    keycloak = compose_services()["keycloak"]
    environment = keycloak.get("environment", {})
    assert not any(key.startswith("KC_BOOTSTRAP_ADMIN") for key in environment)
    assert keycloak["command"] == ["start", "--import-realm"]


def test_kck12_the_admin_clients_of_the_realm_are_off(realm):
    clients = {client["clientId"]: client for client in realm["clients"]}
    for client_id in ("admin-cli", "security-admin-console", "account", "account-console"):
        assert clients[client_id]["enabled"] is False, client_id


# ---------------------------------------------------------------- KCK-18 (the file, EU cell)


def test_kck18_two_compliance_officers_and_one_steward_in_the_eu_cell(realm):
    def in_eu_with(role: str) -> list[str]:
        return [
            user["username"]
            for user in realm["users"]
            if f"/roles/{role}" in user["groups"] and "/regions/EU" in user["groups"] and user["enabled"]
        ]

    assert len(in_eu_with("compliance-officer")) >= 2
    assert len(in_eu_with("data-steward")) >= 1
    # The two-person rule needs two different people, not one person twice.
    assert len(set(in_eu_with("compliance-officer"))) == len(in_eu_with("compliance-officer"))


def test_kck18_the_policy_lets_these_roles_do_steward_work():
    roles = load_yaml(POLICY / "role_agents.yaml")["roles"]
    assert roles["compliance-officer"].get("steward") and roles["compliance-officer"].get("oversight")
    assert roles["data-steward"].get("steward")
