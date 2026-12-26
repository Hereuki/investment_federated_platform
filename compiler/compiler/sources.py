"""Read every source folder into plain Python objects.

A file that is missing or does not parse is a problem (code syntax); nothing here judges the
content. The checks are in the modules that compile each kind of file.
"""

from __future__ import annotations

import pathlib
from dataclasses import dataclass, field

import yaml

from . import ontology as onto_mod
from .common import AGENTS, FAMILIES, Problems, listdir, load_yaml, rel

POLICY_FILES = ("walls.yaml", "wall_scopes.yaml", "role_agents.yaml", "purposes.yaml", "model_routing.yaml",
                "caps.yaml")


@dataclass
class Product:
    id: str
    folder: str  # repository path
    product: dict
    contract: dict
    mapping: dict


@dataclass
class Template:
    operation: str
    rq: str | None              # the SPARQL (until branch 54); None for a template written in Cypher only
    spec: dict
    rq_path: str | None
    spec_path: str
    source_bytes: bytes
    cypher: str | None = None   # templates/<operation>.cypher (drawing 07); None when there is none
    cypher_path: str | None = None
    cypher_bytes: bytes = b""   # the .cypher file (of the .yaml for an algorithm): cypher_source_sha256

    @property
    def paths(self) -> list:
        """The source files of the template: .rq and/or .cypher, and the .yaml."""
        return [p for p in (self.rq_path, self.cypher_path) if p] + [self.spec_path]


@dataclass
class Agent:
    name: str
    folder: str
    contract: dict
    projection: dict
    settings: dict
    questions: dict
    instructions: bytes
    templates: dict  # operation -> Template


@dataclass
class System:
    name: str
    folder: str
    registration: dict
    contract: dict


@dataclass
class Policy:
    folder: str  # repository path: policy
    documents: dict  # file name -> YAML document


@dataclass
class Sources:
    root: pathlib.Path
    ontology: onto_mod.Ontology
    products: list
    agents: dict  # name -> Agent
    systems: dict  # name -> System
    policy: Policy
    extra_agent_folders: list = field(default_factory=list)

    @property
    def contracts(self) -> dict:
        """Contract name -> (contract document, Agent or System)."""
        out = {}
        for agent in self.agents.values():
            out[str(agent.contract.get("contract", agent.name))] = (agent.contract, agent)
        for system in self.systems.values():
            out[str(system.contract.get("contract", system.name))] = (system.contract, system)
        return dict(sorted(out.items()))


def _yaml(problems: Problems, path: pathlib.Path, default=None):
    if not path.is_file():
        problems.add(path, "syntax", f"the file {path.name} is missing")
        return default
    try:
        value = load_yaml(path)
    except yaml.YAMLError as error:
        line = getattr(getattr(error, "problem_mark", None), "line", 0) + 1
        problems.add(path, "syntax", f"the YAML does not parse: {str(error).splitlines()[0]}", line=line)
        return default
    if default is not None and not isinstance(value, type(default)):
        problems.add(path, "syntax", f"{path.name} must hold a {type(default).__name__}")
        return default
    return value


def load(root: pathlib.Path, problems: Problems) -> Sources:
    root = root.resolve()
    ontology = onto_mod.load(root, problems)
    return Sources(
        root=root,
        ontology=ontology,
        products=_products(root, problems),
        agents=_agents(root, problems),
        systems=_systems(root, problems),
        policy=_policy(root, problems),
    )


def _products(root: pathlib.Path, problems: Problems) -> list:
    found = []
    base = root / "data-products"
    for family in listdir(base):
        if not family.is_dir() or family.name.startswith("_"):
            continue
        if family.name not in FAMILIES:
            problems.add(family, "unknown_term", f"data-products/{family.name}/ is not one of the five families")
            continue
        for folder in listdir(family):
            if not folder.is_dir():
                continue
            ident = f"{family.name}.{folder.name}"
            product = _yaml(problems, folder / "product.yaml", {})
            contract = _yaml(problems, folder / "contract.odcs.yaml", {})
            mapping = _yaml(problems, folder / "mapping.yaml", {})
            found.append(Product(ident, rel(root, folder), product, contract, mapping))
    return sorted(found, key=lambda p: p.id)


def _agents(root: pathlib.Path, problems: Problems) -> dict:
    out = {}
    for folder in listdir(root / "agents"):
        if not folder.is_dir() or folder.name.startswith("_"):
            continue
        if not (folder / "contract.yaml").is_file():
            continue
        templates = {}
        names = sorted({p.stem for p in listdir(folder / "templates") if p.suffix in (".rq", ".cypher", ".yaml")})
        for name in names:
            rq_path, spec_path = folder / "templates" / f"{name}.rq", folder / "templates" / f"{name}.yaml"
            cypher_path = folder / "templates" / f"{name}.cypher"
            if not spec_path.is_file():
                problems.add(rq_path if rq_path.is_file() else cypher_path, "unknown_operation",
                             f"templates/{name}.rq and templates/{name}.yaml must both exist")
                continue
            spec_bytes = spec_path.read_bytes()
            spec = _yaml(problems, spec_path, {})
            has_rq, has_cypher = rq_path.is_file(), cypher_path.is_file()
            if not has_rq and not has_cypher and spec.get("kind") != "algorithm":
                # a template without a query file is an algorithm template (drawing 07)
                problems.add(spec_path, "unknown_operation", f"templates/{name}.rq and templates/{name}.yaml must both exist")
                continue
            rq_bytes = rq_path.read_bytes() if has_rq else b""
            cypher_bytes = cypher_path.read_bytes() if has_cypher else b""
            # source_sha256: the .rq, a newline and the .yaml (as before); without a .rq the .cypher in its place.
            source = (rq_bytes if has_rq else cypher_bytes) + b"\n" + spec_bytes
            templates[name] = Template(
                name, rq_bytes.decode("utf-8") if has_rq else None, spec, rel(root, rq_path) if has_rq else None,
                rel(root, spec_path), source, cypher_bytes.decode("utf-8") if has_cypher else None,
                rel(root, cypher_path) if has_cypher else None, cypher_bytes if has_cypher else spec_bytes)
        instructions_path = folder / "instructions.md"
        out[folder.name] = Agent(
            name=folder.name,
            folder=rel(root, folder),
            contract=_yaml(problems, folder / "contract.yaml", {}),
            projection=_yaml(problems, folder / "projection.yaml", {}),
            settings=_yaml(problems, folder / "agent.yaml", {}),
            questions=_yaml(problems, folder / "questions.yaml", {}),
            instructions=instructions_path.read_bytes() if instructions_path.is_file() else b"",
            templates=templates,
        )
        if folder.name not in AGENTS:
            problems.add(folder, "wrong_name", f"agents/{folder.name}/ is not one of the five agents {list(AGENTS)}")
    return out


def _systems(root: pathlib.Path, problems: Problems) -> dict:
    out = {}
    for folder in listdir(root / "systems"):
        if not folder.is_dir():
            continue
        out[folder.name] = System(
            name=folder.name,
            folder=rel(root, folder),
            registration=_yaml(problems, folder / "registration.yaml", {}),
            contract=_yaml(problems, folder / "contract.yaml", {}),
        )
    return out


def _policy(root: pathlib.Path, problems: Problems) -> Policy:
    """The policy sources of policy/ (branch 07). The compiler reads the YAML for the facts the
    other sources depend on; the bundle itself is rendered by policy/render_bundle.py."""
    folder = root / "policy"
    if not folder.is_dir():
        problems.add("policy", "syntax", "the folder policy/ is missing")
        return Policy("policy", {name: {} for name in POLICY_FILES})
    documents = {name: _yaml(problems, folder / name, {}) for name in POLICY_FILES}
    return Policy(rel(root, folder), documents)