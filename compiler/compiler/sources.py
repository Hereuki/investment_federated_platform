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

BOOTSTRAP_POLICY = pathlib.Path(__file__).resolve().parent.parent / "bootstrap" / "policy"
POLICY_FILES = ("walls.yaml", "wall_scopes.yaml", "role_agents.yaml", "purposes.yaml", "model_routing.yaml",
                "caps.yaml")
REGO_FILES = ("session.rego", "query.rego", "model.rego", "build.rego", "system_authz.rego")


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
    rq: str
    spec: dict
    rq_path: str
    spec_path: str
    source_bytes: bytes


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
    folder: str  # repository path, or the bootstrap folder of the compiler
    bootstrap: bool
    documents: dict  # file name -> YAML document
    rego: dict  # file name -> bytes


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
        names = sorted({p.stem for p in listdir(folder / "templates") if p.suffix in (".rq", ".yaml")})
        for name in names:
            rq_path, spec_path = folder / "templates" / f"{name}.rq", folder / "templates" / f"{name}.yaml"
            if not rq_path.is_file() or not spec_path.is_file():
                missing = rq_path if not rq_path.is_file() else spec_path
                problems.add(missing, "unknown_operation", f"templates/{name}.rq and templates/{name}.yaml must both exist")
                continue
            rq_bytes, spec_bytes = rq_path.read_bytes(), spec_path.read_bytes()
            templates[name] = Template(name, rq_bytes.decode("utf-8"), _yaml(problems, spec_path, {}),
                                       rel(root, rq_path), rel(root, spec_path), rq_bytes + b"\n" + spec_bytes)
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
    """policy/ when the repository has it; otherwise the compiler's bootstrap copy.

    Branch 07 writes policy/. Until it is merged the compiler reads compiler/bootstrap/policy/,
    which holds the policy sources exactly as docs/contracts/generated-layout.md, section 5,
    writes them, and the deny-all rules of the skeleton.
    """
    folder = root / "policy"
    bootstrap = not folder.is_dir()
    if bootstrap:
        folder = BOOTSTRAP_POLICY
    documents = {name: _yaml(problems, folder / name, {}) for name in POLICY_FILES}
    rego = {}
    for name in REGO_FILES:
        path = folder / "rego" / name
        if path.is_file():
            rego[name] = path.read_bytes()
        else:
            problems.add(path if not bootstrap else f"compiler/bootstrap/policy/rego/{name}", "syntax",
                         f"the policy rule file rego/{name} is missing")
    shown = "compiler/bootstrap/policy" if bootstrap else rel(root, folder)
    return Policy(shown, bootstrap, documents, rego)
