"""POL-25 and the to-do of branch 07 (docs/contracts/CHANGES-AFTER-REVIEW.md, 4.5).

POL-25: the wall names in the policy data, the realm file and the generated policy data are
the same set. To-do: the policy data's wall scopes, role agents and standing builds equal
those of deploy/keycloak/demo-users.yaml, the one source file of the demo people.

The comparisons with generated/policy/ are expected to fail until branch 08 writes it.
"""

from __future__ import annotations

import json

import render_bundle
from conftest import GENERATED, ROOT, UNTIL_08, UNTIL_PHASE_H, load_yaml

KIND_OF_GROUP = {"mandates": "mandate", "restricted-lists": "restricted_list"}


def realm_groups() -> dict[str, set[str]]:
    realm = json.loads((ROOT / "deploy" / "keycloak" / "realm-ifp.json").read_text(encoding="utf-8"))
    out: dict[str, set[str]] = {}
    for group in realm.get("groups", []):
        out[group["name"]] = {sub["name"] for sub in group.get("subGroups", [])}
    return out


def demo_users() -> dict:
    return load_yaml("deploy/keycloak/demo-users.yaml")


# ---------------------------------------------------------------- POL-25 walls


def test_pol25_walls_equal_the_realm_groups(policy_data):
    groups = realm_groups()
    from_realm = {(wall, KIND_OF_GROUP[group]) for group in KIND_OF_GROUP for wall in groups.get(group, set())}
    from_policy = {(wall, entry["kind"]) for wall, entry in policy_data["walls"].items()}
    assert from_policy == from_realm
    assert from_policy, "no wall at all"


def test_pol25_walls_equal_demo_users(policy_data):
    from_users = {(w["id"], w["kind"], w["cell"]) for w in demo_users()["walls"]}
    from_policy = {(wall, e["kind"], e["cell"]) for wall, e in policy_data["walls"].items()}
    assert from_policy == from_users


@UNTIL_08
def test_pol25_walls_equal_the_generated_policy_data(policy_data):
    generated = json.loads((GENERATED / "data.json").read_text(encoding="utf-8"))
    assert set(generated["ifp"]["walls"]) == set(policy_data["walls"])


def test_pol25_roles_equal_the_realm_and_demo_users(policy_data):
    assert set(policy_data["role_agents"]) == realm_groups()["roles"] == set(demo_users()["job_roles"])


def test_regions_equal_the_realm_and_demo_users(policy_data):
    regions = {scope["region"] for scope in policy_data["wall_scopes"].values()}
    assert regions == realm_groups()["regions"] == set(demo_users()["regions"])


# ---------------------------------------------------------------- the to-do of 4.5


def test_todo_wall_scopes_equal_demo_users(policy_data):
    from_users = {
        s["id"]: {"cell": s["cell"], "slug": s["slug"], "walls": sorted(s["walls"]), "label": s["label"],
                  "all_walls": bool(s.get("steward_only", False))}
        for s in demo_users()["wall_scopes"]
    }
    from_policy = {
        sid: {"cell": s["cell"], "slug": s["slug"], "walls": s["walls"], "label": s["label"], "all_walls": s["all_walls"]}
        for sid, s in policy_data["wall_scopes"].items()
    }
    assert from_policy == from_users


def test_todo_role_agents_equal_demo_users(policy_data):
    assert {role: entry["agents"] for role, entry in policy_data["role_agents"].items()} == demo_users()["role_agents"]


def test_todo_standing_builds_equal_demo_users(policy_data):
    assert policy_data["standing_builds"] == demo_users()["standing_builds"]


def test_every_working_context_of_a_demo_user_is_a_scope_the_policy_would_grant(policy_data):
    # A working context is a scope of the person's region whose walls the person holds, and
    # for which one of the person's role's agents has a standing build.
    for user in demo_users()["users"]:
        held = set(user["mandates"]) | set(user["restricted_lists"])
        agents = policy_data["role_agents"].get(user["role"] or "", {}).get("agents", [])
        for context in user["working_contexts"]:
            scope = policy_data["wall_scopes"][context]
            assert scope["region"] in user["regions"], (user["username"], context)
            assert set(scope["walls"]) <= held, (user["username"], context)
            steward = policy_data["role_agents"].get(user["role"] or "", {}).get("steward", False)
            standing = any({"agent": a, "scope": scope["slug"]} in policy_data["standing_builds"] for a in agents)
            assert standing or (steward and scope["slug"] == "public"), (user["username"], context)


@UNTIL_08
@UNTIL_PHASE_H
def test_todo_generated_policy_is_the_rendered_policy():
    # The real generated/policy/data.json and bundle are what the policy sources give.
    assert render_bundle.differences(render_bundle.render(str(ROOT)), str(GENERATED)) == []
