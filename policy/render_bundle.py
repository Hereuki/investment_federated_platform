"""Render the policy sources into the policy bundle (generated-layout.md, 7.8; opa-policy.md, 10).

    python policy/render_bundle.py --root . --out <folder>     write <folder>/data.json and <folder>/bundle/
    python policy/render_bundle.py --root . --check <folder>   exit 1 if <folder> differs from a fresh render

The schema compiler (plan branch 08) owns generated/policy/ and writes it. This script is the
policy branch's own renderer: the OPA image's test stage runs the rules against what it writes,
and its output is the reference the compiler's generated/policy/ must equal byte for byte
(test test_generated_bundle_matches_sources).

Inputs: policy/*.yaml and policy/rego/*.rego (not the *_test.rego files), plus every
agents/*/contract.yaml and systems/*/contract.yaml (the "contracts" key of the data).

Output layout (paths relative to the output folder, which stands for generated/policy/):

    data.json                 the policy data (the same bytes as bundle/data.json)
    bundle/.manifest          {"revision": "<policy fingerprint>", "roots": ["ifp", "system"]}
    bundle/data.json          the policy data under the key "ifp"
    bundle/ifp/<name>.rego    session, query, model, build
    bundle/system/authz.rego  system_authz.rego

The policy fingerprint (the bundle's revision, and the "policy" part of generated/release.json,
generated-layout.md, 7.9) is "sha256:" + the SHA-256 of the sorted lines
"<path> <file sha256 hex>", one per file, each ended by a newline, where <path> is relative
to generated/ (for example "policy/bundle/ifp/session.rego"). It covers every file above
except .manifest itself, which holds it.

Exit codes: 0 done; 1 --check found a difference; 2 a source file breaks a rule.
"""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import re
import sys

import yaml

REGO_FILES = {
    "session.rego": "bundle/ifp/session.rego",
    "query.rego": "bundle/ifp/query.rego",
    "model.rego": "bundle/ifp/model.rego",
    "build.rego": "bundle/ifp/build.rego",
    "system_authz.rego": "bundle/system/authz.rego",
}
REGION_OF_CELL = {"eu": "EU", "us": "US"}
WALL_KINDS = {"mandate", "restricted_list"}
SESSION_KINDS = {"agent", "steward", "system", "build_test", "xregion"}
ROLE_FLAGS = {"steward", "oversight", "all_walls"}
FACTS = {"session_walled", "data_resident", "data_synthetic", "cell_synthetic_demo"}
CAPS = {
    "build_row_cap", "chain_depth_cap", "slots_per_cell", "requested_builds_per_person_per_day",
    "requested_build_ttl_hours", "session_ttl_seconds", "xregion_min_group_size",
    "xregion_sessions_per_person_per_day", "xregion_queries_per_session",
    # drawing 07 (branch 45; generated-layout.md 5)
    "local_facts_per_envelope", "local_results_reserve_chars", "local_prompt_budget_chars",
    "agent_guided_max_operations", "graph_budget_seconds", "algorithms_per_cell", "algorithm_lock_wait_seconds",
    "projection_max_nodes", "projection_max_relationships", "graph_calls_per_session",
    "algorithm_calls_per_person_per_hour",
    # drawing 08 (branch 56b; docs/contracts/query-plans.md)
    "query_plan_steps",
}
SLUG = re.compile(r"^[a-z0-9]+$")
NAME = re.compile(r"^[a-z][a-z0-9_-]*$")


class SourceError(Exception):
    """A policy source breaks a rule. The message names the file and the entry."""


def _load(path: str):
    with open(path, encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def _need(condition: bool, message: str) -> None:
    if not condition:
        raise SourceError(message)


def _keys(entry: dict, allowed: set[str], required: set[str], where: str) -> None:
    _need(isinstance(entry, dict), f"{where}: expected a mapping")
    extra = set(entry) - allowed
    missing = required - set(entry)
    _need(not extra, f"{where}: unknown keys {sorted(extra)}")
    _need(not missing, f"{where}: missing keys {sorted(missing)}")


OPERATION_KINDS = {"graph", "traversal", "algorithm"}


def _operation_kind(folder: str, operation: str, where: str) -> str:
    """The `kind` of templates/<operation>.yaml next to the contract; `graph` when the file or the
    key is absent (every template before branch 45 is a look-up)."""
    path = os.path.join(folder, "templates", f"{operation}.yaml")
    if not os.path.exists(path):
        return "graph"
    document = _load(path) or {}
    kind = document.get("kind", "graph") if isinstance(document, dict) else "graph"
    _need(kind in OPERATION_KINDS, f"{where}: templates/{operation}.yaml: kind is graph, traversal or algorithm")
    return kind


def read_contracts(root: str) -> dict:
    files = sorted(glob.glob(os.path.join(root, "agents", "*", "contract.yaml")))
    files += sorted(glob.glob(os.path.join(root, "systems", "*", "contract.yaml")))
    _need(bool(files), "no contract.yaml under agents/ or systems/")
    out = {}
    for path in files:
        where = os.path.relpath(path, root).replace(os.sep, "/")
        c = _load(path)
        _need(isinstance(c, dict), f"{where}: expected a mapping")
        for key in ("contract", "caller", "projection", "purpose", "surface", "operations"):
            _need(key in c, f"{where}: missing {key}")
        name = c["contract"]
        _need(isinstance(name, str) and name not in out, f"{where}: contract name missing or listed twice")
        caller = c["caller"]
        _need(isinstance(caller, dict) and caller.get("kind") in {"agent", "system"}, f"{where}: caller.kind")
        if caller["kind"] == "agent":
            _need(set(caller) == {"kind", "agent"}, f"{where}: an agent caller has kind and agent")
        else:
            _need(set(caller) == {"kind", "system"}, f"{where}: a system caller has kind and system")
        _need(c["surface"] in {"rest", "mcp"}, f"{where}: surface is rest or mcp")
        ops = c.get("operations") or []
        platform = c.get("platform_operations") or []
        _need(all(isinstance(o, str) and NAME.match(o) for o in ops + platform), f"{where}: operation names")
        out[name] = {
            "caller": dict(caller),
            # from branch 45: the kind of each operation's template (graph, traversal or
            # algorithm), so the policy can decide on request.kind (generated-layout.md 7.9)
            "operation_kinds": {op: _operation_kind(os.path.dirname(path), op, where) for op in sorted(set(ops))},
            "operations": sorted(set(ops)),
            "platform_operations": sorted(set(platform)),
            "projection": c["projection"],
            "purpose": c["purpose"],
            "surface": c["surface"],
        }
    return out


def policy_data(root: str) -> dict:
    """The content of data.json, checked for consistency. Raises SourceError."""
    src = os.path.join(root, "policy")

    # walls
    walls = {}
    for i, w in enumerate((_load(os.path.join(src, "walls.yaml")) or {}).get("walls") or []):
        where = f"policy/walls.yaml: wall {i + 1}"
        _keys(w, {"id", "kind", "cell", "label"}, {"id", "kind", "cell", "label"}, where)
        _need(w["cell"] in REGION_OF_CELL, f"{where}: unknown cell {w['cell']!r}")
        _need(w["kind"] in WALL_KINDS, f"{where}: unknown kind {w['kind']!r}")
        _need(isinstance(w["id"], str) and w["id"] not in walls, f"{where}: id missing or listed twice")
        walls[w["id"]] = {"cell": w["cell"], "kind": w["kind"], "label": str(w["label"])}
    _need(bool(walls), "policy/walls.yaml: no wall")

    # wall scopes and standing builds
    scopes_file = _load(os.path.join(src, "wall_scopes.yaml")) or {}
    scopes = {}
    for i, s in enumerate(scopes_file.get("scopes") or []):
        where = f"policy/wall_scopes.yaml: scope {i + 1}"
        _keys(s, {"id", "slug", "cell", "region", "walls", "all_walls", "label"},
              {"id", "slug", "cell", "region", "label"}, where)
        cell, slug = s["cell"], s["slug"]
        _need(cell in REGION_OF_CELL, f"{where}: unknown cell {cell!r}")
        _need(s["region"] == REGION_OF_CELL[cell], f"{where}: the region of cell {cell} is {REGION_OF_CELL[cell]}")
        _need(isinstance(slug, str) and bool(SLUG.match(slug)), f"{where}: slug")
        _need(s["id"] == f"{cell}-{slug}", f"{where}: the id is <cell>-<slug>")
        _need(s["id"] not in scopes, f"{where}: listed twice")
        all_walls = s.get("all_walls", False)
        _need(all_walls is (slug == "all"), f"{where}: only <cell>-all is the all-walls scope, and it says all_walls: true")
        if all_walls:
            _need("walls" not in s, f"{where}: the all-walls scope lists no walls; it has every wall of its cell")
            listed = sorted(w for w, info in walls.items() if info["cell"] == cell)
        else:
            _need(isinstance(s.get("walls"), list), f"{where}: walls is a list")
            listed = sorted(set(s["walls"]))
            _need(len(listed) == len(s["walls"]), f"{where}: a wall is listed twice")
            for wall in listed:
                _need(walls.get(wall, {}).get("cell") == cell, f"{where}: wall {wall} is not registered for cell {cell}")
        scopes[s["id"]] = {"all_walls": all_walls, "cell": cell, "label": str(s["label"]),
                           "region": s["region"], "slug": slug, "walls": listed}
    for cell in REGION_OF_CELL:
        _need(f"{cell}-public" in scopes and f"{cell}-all" in scopes,
              f"policy/wall_scopes.yaml: cell {cell} needs {cell}-public and {cell}-all")

    contracts = read_contracts(root)
    agents = {c["caller"]["agent"] for c in contracts.values() if c["caller"]["kind"] == "agent"}
    slugs = {s["slug"] for s in scopes.values() if not s["all_walls"]}

    standing = []
    for i, b in enumerate(scopes_file.get("standing_builds") or []):
        where = f"policy/wall_scopes.yaml: standing build {i + 1}"
        _keys(b, {"agent", "scope"}, {"agent", "scope"}, where)
        _need(b["agent"] in agents, f"{where}: no agent contract for {b['agent']!r}")
        _need(b["scope"] in slugs, f"{where}: {b['scope']!r} is not the slug of a walled or public scope")
        pair = {"agent": b["agent"], "scope": b["scope"]}
        _need(pair not in standing, f"{where}: listed twice")
        standing.append(pair)

    # roles
    roles = {}
    for role, entry in ((_load(os.path.join(src, "role_agents.yaml")) or {}).get("roles") or {}).items():
        where = f"policy/role_agents.yaml: {role}"
        _keys(entry, {"agents"} | ROLE_FLAGS, {"agents"}, where)
        _need(isinstance(entry["agents"], list) and entry["agents"], f"{where}: agents is a non-empty list")
        _need(len(set(entry["agents"])) == len(entry["agents"]), f"{where}: an agent is listed twice")
        for agent in entry["agents"]:
            _need(agent in agents, f"{where}: no agent contract for {agent!r}")
        out = {"agents": list(entry["agents"])}
        for flag in sorted(ROLE_FLAGS & set(entry)):
            _need(entry[flag] is True, f"{where}: {flag} is written only as true")
            out[flag] = True
        if out.get("oversight") or out.get("all_walls"):
            _need(out.get("steward") is True, f"{where}: oversight and all_walls need steward: true")
        roles[role] = out
    _need(bool(roles), "policy/role_agents.yaml: no role")

    # purposes
    purposes = {}
    for i, p in enumerate((_load(os.path.join(src, "purposes.yaml")) or {}).get("purposes") or []):
        where = f"policy/purposes.yaml: purpose {i + 1}"
        _keys(p, {"id", "for"}, {"id", "for"}, where)
        _need(p["id"] not in purposes, f"{where}: listed twice")
        target = p["for"]
        _need(isinstance(target, dict), f"{where}: for is a mapping")
        if "agent" in target:
            _keys(target, {"agent"}, {"agent"}, where)
            _need(target["agent"] in agents, f"{where}: no agent contract for {target['agent']!r}")
        else:
            _keys(target, {"session_kind", "role"}, {"session_kind"}, where)
            _need(target["session_kind"] in SESSION_KINDS - {"agent"}, f"{where}: session_kind")
            if "role" in target:
                _need(target["session_kind"] == "steward", f"{where}: only a steward purpose names a role")
                _need(roles.get(target["role"], {}).get("steward") is True, f"{where}: {target['role']} is not a steward role")
        purposes[p["id"]] = dict(target)

    for name, c in contracts.items():
        where = f"contract {name}"
        _need(c["purpose"] in purposes, f"{where}: unknown purpose {c['purpose']!r}")
        if c["caller"]["kind"] == "agent":
            _need(purposes[c["purpose"]] == {"agent": c["caller"]["agent"]}, f"{where}: the purpose is not the agent's")
        else:
            _need(purposes[c["purpose"]].get("session_kind") == "system", f"{where}: a system contract has a system purpose")
            _need(c["projection"] in {x["projection"] for x in contracts.values() if x["caller"]["kind"] == "agent"},
                  f"{where}: a system reuses an agent's projection")

    # model routing
    routing = _load(os.path.join(src, "model_routing.yaml")) or {}
    _keys(routing, {"routes", "rules", "prefer", "on_none"}, {"routes", "rules", "prefer", "on_none"}, "policy/model_routing.yaml")
    route_names = set(routing["routes"])
    _need(route_names == {"local", "hosted"}, "policy/model_routing.yaml: the routes are local and hosted")
    ids = set()
    for i, rule in enumerate(routing["rules"]):
        where = f"policy/model_routing.yaml: rule {i + 1}"
        _keys(rule, {"id", "when", "permit"}, {"id", "when", "permit"}, where)
        _need(rule["id"] not in ids, f"{where}: id listed twice")
        ids.add(rule["id"])
        _keys(rule["when"], {"any_of", "all_of", "not_all"}, set(), where + ": when")
        for key, facts in rule["when"].items():
            _need(isinstance(facts, list) and facts and set(facts) <= FACTS, f"{where}: when.{key} names known facts")
        _need(isinstance(rule["permit"], list) and set(rule["permit"]) <= route_names, f"{where}: permit")
    _need(routing["rules"] and routing["rules"][-1]["when"] == {}, "policy/model_routing.yaml: the last rule holds always")
    _need(sorted(routing["prefer"]) == sorted(route_names), "policy/model_routing.yaml: prefer names every route once")
    _need(routing["on_none"] == "refuse", "policy/model_routing.yaml: on_none is refuse")

    # caps
    caps = _load(os.path.join(src, "caps.yaml")) or {}
    _need(set(caps) == CAPS, f"policy/caps.yaml: the caps are exactly {sorted(CAPS)}")
    _need(all(isinstance(v, int) and not isinstance(v, bool) and v > 0 for v in caps.values()),
          "policy/caps.yaml: every cap is a positive integer")
    _need(caps["local_results_reserve_chars"] < caps["local_prompt_budget_chars"],
          "policy/caps.yaml: local_results_reserve_chars is smaller than local_prompt_budget_chars")

    return {
        "ifp": {
            "caps": caps,
            "contracts": contracts,
            "model_routing": routing,
            "purposes": purposes,
            "role_agents": roles,
            "standing_builds": standing,
            "wall_scopes": scopes,
            "walls": walls,
        }
    }


def data_bytes(data: dict) -> bytes:
    """The one serialisation of data.json: sorted keys, two-space indent, ASCII, final newline."""
    return (json.dumps(data, indent=2, sort_keys=True, ensure_ascii=True) + "\n").encode("ascii")


def fingerprint(files: dict[str, bytes]) -> str:
    """The policy fingerprint of {path relative to generated/policy/: bytes}, .manifest excluded."""
    lines = sorted(
        f"policy/{path} {hashlib.sha256(content).hexdigest()}\n"
        for path, content in files.items()
        if not path.endswith(".manifest")
    )
    return "sha256:" + hashlib.sha256("".join(lines).encode("ascii")).hexdigest()


def render(root: str) -> dict[str, bytes]:
    """{path relative to generated/policy/: bytes} of every file of the rendered bundle."""
    files: dict[str, bytes] = {}
    data = data_bytes(policy_data(root))
    files["data.json"] = data
    files["bundle/data.json"] = data
    for source, target in REGO_FILES.items():
        with open(os.path.join(root, "policy", "rego", source), "rb") as handle:
            content = handle.read()
        _need(b"\r" not in content, f"policy/rego/{source}: line ends are LF only")
        files[target] = content
    manifest = {"revision": fingerprint(files), "roots": ["ifp", "system"]}
    files["bundle/.manifest"] = (json.dumps(manifest, sort_keys=True) + "\n").encode("ascii")
    return files


def write(files: dict[str, bytes], out: str) -> None:
    for path, content in files.items():
        target = os.path.join(out, *path.split("/"))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as handle:
            handle.write(content)


def differences(files: dict[str, bytes], folder: str) -> list[str]:
    """Paths that differ between a render and a folder (missing, changed, or extra bundle files)."""
    out = []
    for path, content in sorted(files.items()):
        target = os.path.join(folder, *path.split("/"))
        try:
            with open(target, "rb") as handle:
                if handle.read() != content:
                    out.append(f"changed: {path}")
        except OSError:
            out.append(f"missing: {path}")
    bundle = os.path.join(folder, "bundle")
    for base, _dirs, names in os.walk(bundle):
        for name in names:
            rel = os.path.relpath(os.path.join(base, name), folder).replace(os.sep, "/")
            if rel not in files:
                out.append(f"extra: {rel}")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=".", help="the repository root")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--out", help="write the bundle to this folder")
    group.add_argument("--check", help="compare this folder with a fresh render")
    args = parser.parse_args(argv)
    try:
        files = render(args.root)
    except (SourceError, OSError, yaml.YAMLError, KeyError, TypeError) as exc:
        print(f"render_bundle: {exc}", file=sys.stderr)
        return 2
    if args.out:
        write(files, args.out)
        print(f"render_bundle: wrote {len(files)} files, revision {json.loads(files['bundle/.manifest'])['revision']}")
        return 0
    diff = differences(files, args.check)
    for line in diff:
        print(f"render_bundle: {line}", file=sys.stderr)
    return 1 if diff else 0


if __name__ == "__main__":
    sys.exit(main())
