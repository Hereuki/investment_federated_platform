"""Policy data and the OPA bundle (generated-layout.md, 7.8; api/opa-policy.md, 10).

The bundle is rendered by the policy branch's own renderer, policy/render_bundle.py: the
compiler calls it and does not render a second time. It writes data.json (the policy sources and
every contract) and copies the rule files; its .manifest revision is the policy fingerprint, which
must equal the "policy" part of release.json. The checks below only report, in the compiler's
form, the policy facts the other sources depend on (scopes, agents, caps).
"""

from __future__ import annotations

import importlib.util
import pathlib

from .common import AGENTS, CELLS, Problem

CAPS = ("build_row_cap", "chain_depth_cap", "requested_build_ttl_hours", "requested_builds_per_person_per_day",
        "session_ttl_seconds", "slots_per_cell", "xregion_min_group_size", "xregion_queries_per_session",
        "xregion_sessions_per_person_per_day")
REGION = {"eu": "EU", "us": "US"}
RENDERER = "policy/render_bundle.py"


def check(sources) -> list[tuple[str, str, str]]:
    """(policy file, code, sentence)."""
    docs = sources.policy.documents
    out = []
    caps = docs["caps.yaml"]
    for name in CAPS:
        if not isinstance(caps.get(name), int) or isinstance(caps.get(name), bool) or caps.get(name) < 1:
            out.append(("caps.yaml", "syntax", f"{name} is a whole number of at least 1"))
    walls = {}
    for wall in docs["walls.yaml"].get("walls") or []:
        walls[wall.get("id")] = wall
    slugs = {}
    for scope in docs["wall_scopes.yaml"].get("scopes") or []:
        sid = scope.get("id")
        if scope.get("cell") not in CELLS or scope.get("region") != REGION.get(scope.get("cell")):
            out.append(("wall_scopes.yaml", "unknown_scope", f"scope {sid}: cell eu or us, with its region"))
        slugs.setdefault(scope.get("slug"), set()).add(scope.get("cell"))
        for wall in scope.get("walls") or []:
            if wall not in walls or walls[wall].get("cell") != scope.get("cell"):
                out.append(("wall_scopes.yaml", "unknown_scope", f"scope {sid}: {wall} is not a wall of the cell"))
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
    return out


def _renderer(root: pathlib.Path):
    path = root / RENDERER
    spec = importlib.util.spec_from_file_location("ifp_policy_render_bundle", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def bundle_files(root: pathlib.Path) -> tuple[dict, list[Problem]]:
    """({path under generated/: bytes}, problems): every file of generated/policy/."""
    if not (root / RENDERER).is_file():
        return {}, [Problem(RENDERER, 1, "syntax", "the policy renderer is missing (branch 07 writes policy/)")]
    renderer = _renderer(root)
    try:
        files = renderer.render(str(root))
    except Exception as error:  # noqa: BLE001 - SourceError, and what a broken source raises
        return {}, [Problem("policy", 1, "syntax", f"the policy does not render: {error}")]
    return {f"policy/{path}": data for path, data in sorted(files.items())}, []


def revision(files: dict) -> str:
    import json

    return json.loads(files["policy/bundle/.manifest"])["revision"]
