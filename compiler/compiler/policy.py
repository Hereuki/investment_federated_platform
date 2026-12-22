"""Policy data and the OPA bundle (generated-layout.md, 7.8; api/opa-policy.md, 10).

data.json joins the policy sources (policy/*.yaml) and the contracts. The rule files of
policy/rego/ are copied into the bundle; <name>_test.rego files are not. The bundle's revision is
the "policy" part of release.json, which is computed over every policy file but .manifest.
"""

from __future__ import annotations

import json

from .common import AGENTS, CELLS

CAPS = ("build_row_cap", "chain_depth_cap", "requested_build_ttl_hours", "requested_builds_per_person_per_day",
        "session_ttl_seconds", "slots_per_cell", "xregion_min_group_size", "xregion_queries_per_session",
        "xregion_sessions_per_person_per_day")
REGO_TARGETS = {"session.rego": "ifp/session.rego", "query.rego": "ifp/query.rego", "model.rego": "ifp/model.rego",
                "build.rego": "ifp/build.rego", "system_authz.rego": "system/authz.rego"}
REGION = {"eu": "EU", "us": "US"}


def check(sources) -> list[tuple[str, str, str]]:
    """(policy file, code, sentence)."""
    docs = sources.policy.documents
    out = []
    caps = docs["caps.yaml"]
    for name in CAPS:
        if not isinstance(caps.get(name), int) or isinstance(caps.get(name), bool) or caps.get(name) < 1:
            out.append(("caps.yaml", "syntax", f"{name} is a whole number of at least 1"))
    for name in sorted(set(caps) - set(CAPS)):
        out.append(("caps.yaml", "syntax", f"{name} is not one of the nine caps"))
    walls = {}
    for wall in docs["walls.yaml"].get("walls") or []:
        if wall.get("kind") not in ("mandate", "restricted_list") or wall.get("cell") not in CELLS:
            out.append(("walls.yaml", "syntax", f"wall {wall.get('id')}: kind is mandate or restricted_list, cell eu or us"))
        if wall.get("id") in walls:
            out.append(("walls.yaml", "syntax", f"wall {wall.get('id')} is listed twice"))
        walls[wall.get("id")] = wall
    scopes = docs["wall_scopes.yaml"].get("scopes") or []
    ids, slugs = set(), {}
    for scope in scopes:
        sid = scope.get("id")
        if sid in ids:
            out.append(("wall_scopes.yaml", "unknown_scope", f"scope {sid} is listed twice"))
        ids.add(sid)
        if scope.get("cell") not in CELLS or scope.get("region") != REGION.get(scope.get("cell")):
            out.append(("wall_scopes.yaml", "unknown_scope", f"scope {sid}: cell eu or us, with its region"))
        if sid != f"{scope.get('cell')}-{scope.get('slug')}":
            out.append(("wall_scopes.yaml", "unknown_scope", f"scope {sid}: the id is <cell>-<slug>"))
        slugs.setdefault(scope.get("slug"), set()).add(scope.get("cell"))
        for wall in scope.get("walls") or []:
            if wall not in walls or walls[wall].get("cell") != scope.get("cell"):
                out.append(("wall_scopes.yaml", "unknown_scope", f"scope {sid}: {wall} is not a wall of the cell"))
        if scope.get("all_walls") and (scope.get("walls") or scope.get("slug") != "all"):
            out.append(("wall_scopes.yaml", "unknown_scope", f"scope {sid}: only <cell>-all has all_walls, with no walls"))
    for build in docs["wall_scopes.yaml"].get("standing_builds") or []:
        if build.get("agent") not in sources.agents:
            out.append(("wall_scopes.yaml", "unknown_scope", f"standing build: {build.get('agent')} is not an agent"))
        if slugs.get(build.get("scope")) != set(CELLS) or build.get("scope") == "all":
            out.append(("wall_scopes.yaml", "unknown_scope",
                        f"standing build {build.get('agent')} x {build.get('scope')}: the slug must name a scope "
                        "in every cell, and not the all-walls scope"))
    for role, item in (docs["role_agents.yaml"].get("roles") or {}).items():
        for agent in item.get("agents") or []:
            if agent not in AGENTS:
                out.append(("role_agents.yaml", "unknown_scope", f"role {role}: {agent} is not an agent"))
    purposes = docs["purposes.yaml"].get("purposes") or []
    for purpose in purposes:
        target = purpose.get("for") or {}
        if "agent" in target and target["agent"] not in AGENTS:
            out.append(("purposes.yaml", "unknown_scope", f"purpose {purpose.get('id')}: {target['agent']} is not an agent"))
    routing = docs["model_routing.yaml"]
    for rule in routing.get("rules") or []:
        for route in rule.get("permit") or []:
            if route not in (routing.get("routes") or {}):
                out.append(("model_routing.yaml", "syntax", f"rule {rule.get('id')}: {route} is not a route"))
    return out


def data(sources) -> dict:
    docs = sources.policy.documents
    contracts = {}
    for name, (document, _owner) in sources.contracts.items():
        contracts[name] = {
            "caller": dict(document["caller"]),
            "operations": sorted(document.get("operations") or []),
            "platform_operations": sorted(document.get("platform_operations") or []),
            "projection": document["projection"],
            "purpose": document["purpose"],
            "surface": document["surface"],
        }
    purposes = {}
    for purpose in docs["purposes.yaml"].get("purposes") or []:
        purposes[purpose["id"]] = dict(purpose.get("for") or {})
    role_agents = {role: dict(item) for role, item in (docs["role_agents.yaml"].get("roles") or {}).items()}
    walls = {w["id"]: {"cell": w["cell"], "kind": w["kind"], "label": w["label"]}
             for w in docs["walls.yaml"].get("walls") or []}
    wall_scopes = {}
    for scope in docs["wall_scopes.yaml"].get("scopes") or []:
        all_walls = bool(scope.get("all_walls", False))
        # The all-walls scope lists every wall of its cell, as ifp_common.walls and the demo users
        # read it; a session token of that scope still carries "walls": [] (tokens.md, 3.2, rule 5).
        listed = [w for w, item in walls.items() if item["cell"] == scope["cell"]] if all_walls else scope.get("walls")
        wall_scopes[scope["id"]] = {"all_walls": all_walls, "cell": scope["cell"], "label": scope["label"],
                                    "region": scope["region"], "slug": scope["slug"], "walls": sorted(listed or [])}
    routing = docs["model_routing.yaml"]
    return {"ifp": {
        "caps": {name: docs["caps.yaml"][name] for name in CAPS},
        "contracts": contracts,
        "model_routing": {"on_none": routing.get("on_none"), "prefer": list(routing.get("prefer") or []),
                          "routes": routing.get("routes") or {}, "rules": list(routing.get("rules") or [])},
        "purposes": purposes,
        "role_agents": role_agents,
        "standing_builds": [{"agent": b["agent"], "scope": b["scope"]}
                            for b in docs["wall_scopes.yaml"].get("standing_builds") or []],
        "wall_scopes": wall_scopes,
        "walls": walls,
    }}


def bundle_files(sources, data_bytes: bytes) -> dict:
    """The bundle without .manifest: {path under generated/: bytes}."""
    out = {"policy/data.json": data_bytes, "policy/bundle/data.json": data_bytes}
    for name, target in REGO_TARGETS.items():
        if name in sources.policy.rego:
            out[f"policy/bundle/{target}"] = sources.policy.rego[name]
    return out


def manifest(revision: str) -> bytes:
    return (json.dumps({"revision": revision, "roots": ["ifp", "system"]}) + "\n").encode("utf-8")
