"""Generate the files the compiler owns, in memory; write them; compare them with a folder."""

from __future__ import annotations

import hashlib
import json
import pathlib

import yaml

from . import contract as ct
from . import db, products as pr
from .model import COMPILED_CONTRACTS, contract_versions, load_agent, load_ontology, load_products

COMPILER_VERSION = "1.0.0"
# Top-level entries of generated/ that this compiler writes. generated/policy/ is rendered by
# policy/render.Dockerfile and only read here (for release.json).
OWNED = ("db", "ontop", "templates", "contracts", "builder", "ingest", "checks", "catalog", "release.json")
PARTS = {"ontology": None, "contracts": "contracts/", "mappings": "ontop/", "templates": "templates/",
         "policy": "policy/", "checks": "checks/", "record_migrations": "db/record/"}


def dump(value) -> bytes:
    if isinstance(value, (bytes, str)):
        text = value.decode() if isinstance(value, bytes) else value
        return text.encode("utf-8")
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True) + "\n").encode("utf-8")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _part(lines: list) -> str:
    return "sha256:" + _sha("".join(f"{path} {digest}\n" for path, digest in sorted(lines)).encode())


def generate(root: pathlib.Path) -> dict:
    """{path relative to generated/: bytes} for every file the compiler owns."""
    onto = load_ontology(root)
    products = load_products(root)
    pr.check_wall_rules(products)
    with (root / "policy" / "caps.yaml").open(encoding="utf-8") as handle:
        caps = yaml.safe_load(handle)
    caps.setdefault("chain_depth_cap", 4)  # data.json section 7.8; not yet in policy/caps.yaml

    files = {path: dump(content) for path, content in db.migrations(onto).items()}
    for p in products:
        if p.product["ingest"]["mode"] == "batch":
            files[f"ingest/{p.id}.plan.json"] = dump(pr.ingest_plan(onto, p))
        files[f"checks/{p.id}.checks.json"] = dump(pr.checks(onto, p))
    files["catalog/products.json"] = dump(pr.catalog_products(products))

    instructions = {}
    for name in COMPILED_CONTRACTS:
        agent = load_agent(root, name)
        view = ct.ContractView(onto, agent.contract)
        compiled = [ct.compile_template(view, name, str(agent.contract["version"]), t) for t in agent.templates]
        for tpl in compiled:
            files[f"templates/{name}/{tpl['operation']}.json"] = dump(tpl)
        files[f"contracts/{name}.json"] = dump(ct.compiled_contract(agent, view, compiled))
        files[f"ontop/{name}/mapping.obda"] = dump(ct.ontop_mapping(view))
        files[f"ontop/{name}/ontology.ttl"] = dump(ct.ontop_ontology(view))
        projection = agent.projection["projection"]
        files[f"builder/{projection}.plan.json"] = dump(ct.builder_plan(view, agent.projection, products, caps))
        instructions[name] = "sha256:" + _sha(agent.instructions)
    files["templates/_platform/identity_probe.json"] = dump(ct.IDENTITY_PROBE)

    # The policy files are rendered elsewhere; release.json names them too.
    policy_dir = root / "generated" / "policy"
    policy = {}
    for path in sorted(policy_dir.rglob("*")):
        if path.is_file() and path.name != "README.md":
            policy["policy/" + path.relative_to(policy_dir).as_posix()] = path.read_bytes()

    every = {**files, **policy}
    digests = {path: _sha(data) for path, data in every.items()}
    parts = {}
    for key, prefix in PARTS.items():
        if prefix is None:
            lines = [(f, _sha((root / f).read_bytes())) for f in onto.source_files]
        else:
            lines = [(path, digest) for path, digest in digests.items() if path.startswith(prefix)]
        parts[key] = _part(lines)
    release = "sha256:" + _sha("".join(f"{key} {parts[key]}\n" for key in sorted(parts)).encode())
    files["release.json"] = dump({
        "release": release, "ontology_version": onto.version, "compiler_version": COMPILER_VERSION,
        "parts": parts, "contract_versions": contract_versions(root), "instructions": instructions,
        "files": {path: "sha256:" + digest for path, digest in sorted(digests.items())},
    })
    return files


def write(files: dict, out: pathlib.Path) -> None:
    for path, data in sorted(files.items()):
        target = out / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def owned_files(folder: pathlib.Path) -> dict:
    found = {}
    for top in OWNED:
        base = folder / top
        if base.is_file():
            found[top] = base.read_bytes()
        elif base.is_dir():
            for path in base.rglob("*"):
                if path.is_file() and path.name != "README.md":
                    found[path.relative_to(folder).as_posix()] = path.read_bytes()
    return found


def compare(files: dict, folder: pathlib.Path) -> list:
    """Paths that differ between the generated files and the folder."""
    committed = owned_files(folder)
    return sorted(path for path in set(files) | set(committed) if files.get(path) != committed.get(path))
