"""What the release baked into the image gives the supervisor (generated-layout.md 7.5, 7.6):

- the compiled templates, `generated/templates/<contract>/<operation>.json`: the only Cypher a
  slot runs, by template id; only those whose `engines` hold `neo4j`;
- the export plans, `generated/builder/<projection>.export.json`: the files of a build's export
  with their labels and types (load step 1), the constraints (step 3), the FastRP settings
  (step 4);
- the caps, key `caps` of generated/policy/data.json: `graph_budget_seconds` and the projection
  ceilings (policy/caps.yaml from branch 45; the defaults below until then).

The supervisor binds the platform parameters itself (api/neo4j-supervisor.md 6.1): $_build_id,
$_projection, $_wall_scope, $_region, $deny, $_graph, $_frontier, $_visited. A request parameter
whose name starts with "_" is refused.
"""

from __future__ import annotations

import dataclasses
import json
import os
import re

from ifp_common.logging import log_event

GENERATED_DIR = "/opt/ifp/generated"
POLICY_FILE = "/app/generated/policy/data.json"
PLATFORM = "_platform"
# _platform templates every caller of a slot may run; the others only a build-test session.
PLATFORM_OPEN = frozenset({"_platform/build_node"})
KINDS = ("graph", "traversal", "algorithm")
# The similarities that run as plain Cypher on the stored graph (generated-layout.md 4.4, owner's
# decision of 2026-12-25): the size-rule count, then the stream alone; no projection, no estimate.
STREAM_ONLY = frozenset({"jaccard", "cosine"})
DEFAULT_CAPS = {"graph_budget_seconds": 20, "projection_max_nodes": 17728, "projection_max_relationships": 62520}

_PART = re.compile(r"^[a-z_][a-z0-9_-]{0,62}$")
_ID = re.compile(r"^([a-z_][a-z0-9_-]{0,62})/([a-z_][a-z0-9_-]{0,62})$")
_PARAM = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
_LABEL = re.compile(r"^[A-Z][A-Za-z0-9]{0,62}$")
_TYPE = re.compile(r"^[A-Z][A-Z0-9_]{0,62}$")
_FILE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}\.csv$")
# The JSON types a parameter of each encoder may have (generated-layout.md 4.4; decimals arrive
# as scaled integers).
ENCODER_TYPES = {"entity": (str,), "string": (str,), "text": (str,), "enum": (str,), "date": (str,),
                 "datetime": (str,), "integer": (int,), "decimal": (int,), "boolean": (bool,),
                 "float": (int, float)}


@dataclasses.dataclass(frozen=True)
class Template:
    template_id: str
    contract: str
    kind: str
    deny: bool
    cypher: str | None
    parameters: tuple[tuple[str, str], ...]   # (name, encoder)
    node_cap: int | None
    size_rule: dict | None
    traversal: dict | None
    algorithm: dict | None

    @property
    def platform(self) -> bool:
        return self.contract == PLATFORM

    @property
    def projects(self) -> bool:
        """An algorithm that projects $_graph (every one but the stream-only similarities)."""
        return self.kind == "algorithm" and self.algorithm.get("project") is not None


@dataclasses.dataclass(frozen=True)
class ExportPlan:
    projection: str
    nodes: tuple[tuple[str, str], ...]          # (label, file); the :Build node first
    relationships: tuple[tuple[str, str], ...]  # (type, file)
    constraints: tuple[tuple[str, str], ...]    # (label, property), unique
    fastrp: dict

    @property
    def files(self) -> set[str]:
        return {f for _, f in self.nodes} | {f for _, f in self.relationships}

    @property
    def labels(self) -> list[str]:
        return [label for label, _ in self.nodes if label != "Build"]


class Release:
    def __init__(self, generated_dir: str = GENERATED_DIR, policy_file: str = POLICY_FILE):
        self.templates: dict[str, Template] = {}
        self.plans: dict[str, ExportPlan] = {}
        self.caps = dict(DEFAULT_CAPS)
        folder = os.path.join(generated_dir, "templates")
        for contract in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            directory = os.path.join(folder, contract)
            if not _PART.fullmatch(contract) or not os.path.isdir(directory):
                continue
            for name in sorted(os.listdir(directory)):
                operation, ext = os.path.splitext(name)
                if ext == ".json" and _PART.fullmatch(operation):
                    template = load_template(os.path.join(directory, name), contract, operation)
                    if template is not None:
                        self.templates[template.template_id] = template
        builder = os.path.join(generated_dir, "builder")
        for name in sorted(os.listdir(builder)) if os.path.isdir(builder) else []:
            if name.endswith(".export.json"):
                plan = load_plan(os.path.join(builder, name))
                if plan is not None:
                    self.plans[plan.projection] = plan
        # The vocabularies of query plans (docs/contracts/query-plans.md, 2), checked against the
        # label map; a file that does not agree is left out (logged): its contract has no plans here.
        self.vocabularies: dict[str, dict] = {}
        plans = os.path.join(generated_dir, "plans")
        label_map = None
        try:
            with open(os.path.join(generated_dir, "graph", "label_map.json"), encoding="utf-8") as handle:
                label_map = json.load(handle)
        except (OSError, ValueError):
            label_map = None
        for name in sorted(os.listdir(plans)) if os.path.isdir(plans) and label_map else []:
            contract, ext = os.path.splitext(name)
            if ext != ".json" or not _PART.fullmatch(contract):
                continue
            try:
                from ifp_common import query_plan

                with open(os.path.join(plans, name), encoding="utf-8") as handle:
                    vocab = json.load(handle)
                query_plan.check_vocabulary(vocab, label_map)
                if vocab.get("contract") != contract:
                    raise ValueError("contract")
                self.vocabularies[contract] = vocab
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                log_event("plan_vocabulary_malformed", "warning", contract=contract)
        try:
            with open(policy_file, encoding="utf-8") as handle:
                caps = json.load(handle).get("caps") or {}
            for key in DEFAULT_CAPS:
                if isinstance(caps.get(key), int) and not isinstance(caps.get(key), bool) and caps[key] > 0:
                    self.caps[key] = caps[key]
        except (OSError, ValueError, AttributeError):
            log_event("caps_defaults_used", "warning")
        log_event("release_loaded", templates=len(self.templates), export_plans=len(self.plans),
                  plan_vocabularies=len(self.vocabularies),
                  graph_budget_seconds=self.caps["graph_budget_seconds"])

    @property
    def budget(self) -> int:
        return self.caps["graph_budget_seconds"]

    def get(self, template_id: object) -> Template | None:
        if not isinstance(template_id, str) or len(template_id) > 200 or not _ID.fullmatch(template_id):
            return None
        return self.templates.get(template_id)


def _text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def load_template(path: str, contract: str, operation: str) -> Template | None:
    """The template of one file, or None when it is not runnable on Neo4j (or malformed)."""
    tid = f"{contract}/{operation}"
    try:
        with open(path, encoding="utf-8") as handle:
            doc = json.load(handle)
    except (OSError, ValueError):
        log_event("template_unreadable", "warning", template=tid)
        return None
    engines = doc.get("engines") if isinstance(doc, dict) else None
    if not isinstance(engines, list) or "neo4j" not in engines:
        return None                       # a template without a Neo4j form
    kind = doc.get("kind", "graph")
    parameters = []
    for p in doc.get("cypher_parameters") or []:
        name = p.get("name") if isinstance(p, dict) else None
        if not isinstance(name, str) or not _PARAM.fullmatch(name):
            log_event("template_malformed", "warning", template=tid)
            return None
        parameters.append((name, str(p.get("encoder") or "string")))
    traversal, algorithm = doc.get("traversal"), doc.get("algorithm")
    ok = kind in KINDS
    if kind == "graph":
        ok = ok and _text(doc.get("cypher"))
    elif kind == "traversal":
        ok = ok and isinstance(traversal, dict) and traversal.get("form") in ("stepwise", "bounded") \
            and isinstance(doc.get("node_cap"), int)
        if ok and traversal["form"] == "stepwise":
            ok = _text(traversal.get("step")) and isinstance(traversal.get("seed"), str) \
                and isinstance(traversal.get("frontier_column"), str) and traversal["seed"] in dict(parameters)
        elif ok:
            ok = _text(doc.get("cypher")) or _text(traversal.get("step"))
    else:
        ok = ok and isinstance(algorithm, dict) and _text(algorithm.get("count")) and _text(algorithm.get("stream")) \
            and isinstance(doc.get("size_rule"), dict)
        if ok and algorithm.get("project") is None:
            # Stream-only: a similarity only, with no estimate and no $_graph in its texts.
            ok = algorithm.get("name") in STREAM_ONLY and algorithm.get("estimate") is None \
                and "$_graph" not in algorithm["stream"] and "$_graph" not in algorithm["count"]
        elif ok:
            ok = _text(algorithm.get("project"))
    if not ok:
        log_event("template_malformed", "warning", template=tid)
        return None
    return Template(template_id=tid, contract=contract, kind=kind, deny=bool(doc.get("deny", kind != "graph")),
                    cypher=doc.get("cypher"), parameters=tuple(parameters), node_cap=doc.get("node_cap"),
                    size_rule=doc.get("size_rule"), traversal=traversal, algorithm=algorithm)


def load_plan(path: str) -> ExportPlan | None:
    """One export plan; None (logged) when a label, type or file name is not of the strict form
    that may go on the import's command line and into Cypher as `Label`."""
    try:
        with open(path, encoding="utf-8") as handle:
            doc = json.load(handle)
        build = doc["build_node"]
        nodes = [(build["label"], build["file"])] + [(n["label"], n["file"]) for n in doc["nodes"]]
        rels = [(r["type"], r["file"]) for r in doc["relationships"]]
        constraints = [(c["label"], c.get("property", "id")) for c in doc.get("constraints", [])]
        fastrp = dict(doc["fastrp"])
        ok = all(_LABEL.fullmatch(lab) and _FILE.fullmatch(f) for lab, f in nodes) \
            and all(_TYPE.fullmatch(t) and _FILE.fullmatch(f) for t, f in rels) \
            and all(_LABEL.fullmatch(lab) and _PARAM.fullmatch(p) for lab, p in constraints) \
            and build["label"] == "Build" and isinstance(doc.get("projection"), str)
        if not ok:
            raise ValueError("form")
        return ExportPlan(projection=doc["projection"], nodes=tuple(nodes), relationships=tuple(rels),
                          constraints=tuple(constraints), fastrp=fastrp)
    except (OSError, ValueError, KeyError, TypeError):
        log_event("export_plan_malformed", "warning", file=os.path.basename(path))
        return None


def _scalar(value) -> bool:
    return value is None or isinstance(value, (str, bool, int, float))


def check_parameters(template: Template, parameters: object) -> str | None:
    """None when `parameters` holds exactly the template's parameters, each of its type; else
    the reason (logged, never with a value). Values are bound, never pasted into the text."""
    if not isinstance(parameters, dict):
        return "not_an_object"
    if any(not isinstance(n, str) or n.startswith("_") for n in parameters):
        return "platform_parameter"
    declared = dict(template.parameters)
    if set(parameters) != set(declared):
        return "parameter_names"
    for name, encoder in declared.items():
        value = parameters[name]
        if isinstance(value, list):
            if len(value) > 1000 or not all(_scalar(v) for v in value):
                return "parameter_type"
            continue
        types = ENCODER_TYPES.get(encoder)
        if value is None:
            continue
        if isinstance(value, bool) and (types is None or bool not in types):
            return "parameter_type"
        if types is not None and not isinstance(value, types):
            return "parameter_type"
        if not _scalar(value) or (isinstance(value, str) and len(value) > 4096):
            return "parameter_type"
    return None
