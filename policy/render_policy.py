"""Render the policy sources into generated/policy/ (generated-layout.md, 7.8).

Stand-in for the compiler's policy step (plan branch 08) in the demo branch.
Usage: python render_policy.py <repository root> <output folder>
Writes <out>/data.json, <out>/bundle/{.manifest,data.json,ifp/*.rego,system/authz.rego}.
"""

import glob
import hashlib
import json
import os
import shutil
import sys

import yaml

REGO = {
    "session.rego": "ifp/session.rego",
    "query.rego": "ifp/query.rego",
    "model.rego": "ifp/model.rego",
    "build.rego": "ifp/build.rego",
    "system_authz.rego": "system/authz.rego",
}


def load(path):
    with open(path, encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def contracts(root):
    out = {}
    files = sorted(glob.glob(os.path.join(root, "agents", "*", "contract.yaml")))
    files += sorted(glob.glob(os.path.join(root, "systems", "*", "contract.yaml")))
    for path in files:
        c = load(path)
        out[c["contract"]] = {
            "caller": dict(c["caller"]),
            "operations": sorted(c.get("operations") or []),
            "platform_operations": sorted(c.get("platform_operations") or []),
            "projection": c["projection"],
            "purpose": c["purpose"],
            "surface": c["surface"],
        }
    return out


def policy_data(root):
    src = os.path.join(root, "policy")
    walls = {w["id"]: {"cell": w["cell"], "kind": w["kind"], "label": w["label"]}
             for w in load(os.path.join(src, "walls.yaml"))["walls"]}
    scopes_file = load(os.path.join(src, "wall_scopes.yaml"))
    scopes = {}
    for s in scopes_file["scopes"]:
        all_walls = bool(s.get("all_walls", False))
        listed = sorted(w for w, info in walls.items() if info["cell"] == s["cell"]) if all_walls else sorted(s["walls"])
        scopes[s["id"]] = {"all_walls": all_walls, "cell": s["cell"], "label": s["label"],
                           "region": s["region"], "slug": s["slug"], "walls": listed}
    purposes = {}
    for p in load(os.path.join(src, "purposes.yaml"))["purposes"]:
        purposes[p["id"]] = dict(p["for"])
    return {
        "ifp": {
            "caps": load(os.path.join(src, "caps.yaml")),
            "contracts": contracts(root),
            "model_routing": load(os.path.join(src, "model_routing.yaml")),
            "purposes": purposes,
            "role_agents": load(os.path.join(src, "roles.yaml"))["roles"],
            "standing_builds": scopes_file["standing_builds"],
            "wall_scopes": scopes,
            "walls": walls,
        }
    }


def main(root, out):
    data = (json.dumps(policy_data(root), indent=2, sort_keys=True) + "\n").encode("ascii")
    digest = hashlib.sha256(data)
    os.makedirs(os.path.join(out, "bundle", "ifp"), exist_ok=True)
    os.makedirs(os.path.join(out, "bundle", "system"), exist_ok=True)
    for name, target in REGO.items():
        source = os.path.join(root, "policy", "rego", name)
        with open(source, "rb") as handle:
            digest.update(handle.read())
        shutil.copyfile(source, os.path.join(out, "bundle", target))
    for path in (os.path.join(out, "data.json"), os.path.join(out, "bundle", "data.json")):
        with open(path, "wb") as handle:
            handle.write(data)
    manifest = {"revision": digest.hexdigest(), "roots": ["ifp", "system"]}
    with open(os.path.join(out, "bundle", ".manifest"), "w", encoding="ascii", newline="\n") as handle:
        handle.write(json.dumps(manifest) + "\n")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
