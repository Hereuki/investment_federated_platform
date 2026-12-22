"""The generated files this image holds (generated-layout.md, 7.1), read once at start.

    builder/<projection>.plan.json        what a build copies and computes (7.6)
    templates/<contract>/<op>.json        compiled templates, for the question tests (7.5)
    templates/_platform/identity_probe.json
    questions/<agent>.tests.json          the test forms (4.5); only this image holds them
    contracts/<contract>.json             which agent contract has which projection (7.10)
    policy/data.json                      wall scopes, standing builds, caps (7.8)
    release.json                          the release fingerprint (7.9)

A plan that does not parse, or breaks the rules below, stops the start (api/projection-builder.md,
13). check_plan() is also the refusal of BLD-14: a spec holding an SQL fragment, or one that
breaks the plan's shape, is refused before any row is read. Every name a plan gives is used as
an SQL identifier, so every name must be a plain lower-case identifier; nothing of a plan is
ever pasted into SQL as text.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
from dataclasses import dataclass, field

DEFAULT_ROOT = "/app/generated"

IDENT = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
RECORD_TABLE = re.compile(r"^rec\.[a-z][a-z0-9_]{0,58}$")
PRODUCT = re.compile(r"^[a-z]+\.[a-z0-9_]+$")
CLASS = re.compile(r"^ifp:[A-Z][A-Za-z0-9]*$")
RELATION = re.compile(r"^ifp:[a-z][A-Za-z0-9]*$")
DECIMAL = re.compile(r"^-?\d{1,12}(\.\d{1,8})?$")
VERSION = re.compile(r"^\d+\.\d+\.\d+$")
PLACEHOLDER = re.compile(r"\{(\^?)([A-Za-z][A-Za-z0-9]*)(?:\.([A-Za-z][A-Za-z0-9]*))?\}")
# Text that looks like SQL anywhere in a plan (BLD-14). Chunk texts are free text, but they are
# filled in Python and never reach SQL; they are still held to this rule.
SQL_FRAGMENT = re.compile(
    r"(;|--|/\*|\*/|\b(select|insert|update|delete|drop|alter|create|grant|revoke|truncate|copy|execute|union)\b\s"
    r"|\b(pg_|current_setting|set_config)\w*)",
    re.IGNORECASE,
)

COLUMN_TYPES = {"text": "text", "numeric": "numeric", "bigint": "bigint", "integer": "integer",
                "boolean": "boolean", "date": "date", "timestamptz": "timestamptz"}
COMBINE = ("product", "min", "max", "sum")
ALGORITHMS = ("jaccard", "cosine", "shared_neighbours")
METRICS = ("pagerank", "degree", "community")
SERIES_KINDS = ("eod_close", "factor_return", "macro_value")
PLAN_KEYS = {"projection", "version", "row_cap", "sources", "nodes", "edges", "chains", "derived_edges",
             "scores", "chunks", "series", "extraction"}


class PlanError(ValueError):
    """A plan the builder refuses. `code` is short and holds no content of the plan."""

    def __init__(self, code: str, where: str = ""):
        super().__init__(f"{code}{': ' + where if where else ''}")
        self.code = code
        self.where = where


def snake(name: str) -> str:
    """camelCase -> snake_case: weightPct -> weight_pct, RiskFactor -> risk_factor."""
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def local(term: str) -> str:
    """ifp:heldIn -> heldIn."""
    return term.split(":", 1)[1] if ":" in term else term


def _keys(obj, allowed: set, required: set, where: str) -> None:
    if not isinstance(obj, dict):
        raise PlanError("plan_shape", where)
    if set(obj) - allowed:
        raise PlanError("plan_shape", where + ": unknown key")
    if required - set(obj):
        raise PlanError("plan_shape", where + ": missing key")


def _ident(value, where: str, prefix: str = "") -> str:
    if not isinstance(value, str) or not IDENT.fullmatch(value) or not value.startswith(prefix):
        raise PlanError("plan_identifier", where)
    return value


def _int(value, low: int, high: int, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise PlanError("plan_number", where)
    return value


def _strings(obj, path: str = "plan"):
    if isinstance(obj, str):
        yield path, obj
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            yield from _strings(item, f"{path}[{i}]")
    elif isinstance(obj, dict):
        for key, item in obj.items():
            yield path, str(key)
            yield from _strings(item, f"{path}.{key}")


def check_plan(plan: dict, *, chain_depth_cap: int = 4, platform_row_cap: int = 50000) -> dict:
    """Return the plan unchanged, or raise PlanError (see the module text)."""
    for where, text in _strings(plan):
        if SQL_FRAGMENT.search(text):
            raise PlanError("sql_fragment", where)
    _keys(plan, PLAN_KEYS, PLAN_KEYS, "plan")
    _ident(plan["projection"], "projection")
    if not isinstance(plan["version"], str) or not VERSION.fullmatch(plan["version"]):
        raise PlanError("plan_shape", "version")
    _int(plan["row_cap"], 1, platform_row_cap, "row_cap")
    sources = plan["sources"]
    if (not isinstance(sources, list) or not sources or sources != sorted(set(sources))
            or not all(isinstance(s, str) and PRODUCT.fullmatch(s) for s in sources)):
        raise PlanError("plan_sources", "sources")
    if sources and any(s == "market.ticks" for s in sources):
        raise PlanError("stream_source_in_plan", "sources")

    nodes: dict[str, dict] = {}
    for i, node in enumerate(plan["nodes"] if isinstance(plan["nodes"], list) else [None]):
        where = f"nodes[{i}]"
        _keys(node, {"class", "record_table", "build_table", "columns"}, {"class", "record_table", "build_table", "columns"}, where)
        if not isinstance(node["class"], str) or not CLASS.fullmatch(node["class"]):
            raise PlanError("plan_shape", where + ".class")
        if not isinstance(node["record_table"], str) or not RECORD_TABLE.fullmatch(node["record_table"]):
            raise PlanError("plan_identifier", where + ".record_table")
        table = _ident(node["build_table"], where + ".build_table", "n_")
        if table in nodes:
            raise PlanError("plan_shape", where + ": duplicate")
        columns = {}
        for j, column in enumerate(node["columns"] if isinstance(node["columns"], list) else [None]):
            cw = f"{where}.columns[{j}]"
            _keys(column, {"name", "type", "scale"}, {"name", "type"}, cw)
            name = _ident(column["name"], cw + ".name")
            if name in ("id", "walls", "residency", "valid_from", "valid_to", "known_at", "source") or name in columns:
                raise PlanError("plan_identifier", cw + ".name")
            if column["type"] not in COLUMN_TYPES:
                raise PlanError("plan_type", cw + ".type")
            if "scale" in column:
                _int(column["scale"], 0, 18, cw + ".scale")
            columns[name] = column
        nodes[table] = node

    edges: dict[str, dict] = {}
    for i, edge in enumerate(plan["edges"] if isinstance(plan["edges"], list) else [None]):
        where = f"edges[{i}]"
        _keys(edge, {"relation", "record_table", "build_table", "from", "to", "weight", "attributes"},
              {"relation", "record_table", "build_table", "from", "to", "weight"}, where)
        if not isinstance(edge["relation"], str) or not RELATION.fullmatch(edge["relation"]):
            raise PlanError("plan_shape", where + ".relation")
        if not isinstance(edge["record_table"], str) or not RECORD_TABLE.fullmatch(edge["record_table"]):
            raise PlanError("plan_identifier", where + ".record_table")
        table = _ident(edge["build_table"], where + ".build_table", "e_")
        if table in edges or edge["from"] not in nodes or edge["to"] not in nodes:
            raise PlanError("plan_shape", where + ": ends")
        attributes = {}
        for j, attribute in enumerate(edge.get("attributes", [])):
            aw = f"{where}.attributes[{j}]"
            _keys(attribute, {"name", "type", "scale"}, {"name", "type"}, aw)
            name = _ident(attribute["name"], aw + ".name")
            if name in ("src_id", "dst_id", "weight", "walls", "residency", "valid_from", "valid_to", "known_at", "source"):
                raise PlanError("plan_identifier", aw + ".name")
            if attribute["type"] not in COLUMN_TYPES:
                raise PlanError("plan_type", aw + ".type")
            if "scale" in attribute:
                _int(attribute["scale"], 0, 18, aw + ".scale")
            attributes[name] = attribute
        weight = edge["weight"]
        ww = where + ".weight"
        if not isinstance(weight, dict) or weight.get("kind") not in ("constant", "attribute"):
            raise PlanError("plan_weight", ww)
        if weight["kind"] == "constant":
            _keys(weight, {"kind", "value"}, {"kind", "value"}, ww)
            if not isinstance(weight["value"], str) or not DECIMAL.fullmatch(weight["value"]):
                raise PlanError("plan_weight", ww)
        else:
            _keys(weight, {"kind", "table", "column", "scale"}, {"kind", "table", "column", "scale"}, ww)
            if not isinstance(weight["scale"], str) or not DECIMAL.fullmatch(weight["scale"]):
                raise PlanError("plan_weight", ww)
            if weight["table"] == table:
                ok = weight["column"] in attributes
            elif weight["table"] in (edge["from"], edge["to"]):
                ok = any(c["name"] == weight["column"] for c in nodes[weight["table"]]["columns"])
            else:
                ok = False
            if not ok:
                raise PlanError("plan_weight", ww)
        edges[table] = dict(edge, attributes=list(attributes.values()))

    def check_path(steps, where, start=None):
        if not isinstance(steps, list) or not steps:
            raise PlanError("chain_rule", where)
        at = start
        for k, step in enumerate(steps):
            _keys(step, {"edge", "reverse"}, {"edge", "reverse"}, f"{where}[{k}]")
            if step["edge"] not in edges or not isinstance(step["reverse"], bool):
                raise PlanError("chain_rule", f"{where}[{k}]")
            edge = edges[step["edge"]]
            begin, end = (edge["to"], edge["from"]) if step["reverse"] else (edge["from"], edge["to"])
            if at is not None and begin != at:
                raise PlanError("chain_rule", f"{where}[{k}]")
            at = end
        return at

    chain_tables = {}
    for i, chain in enumerate(plan["chains"] if isinstance(plan["chains"], list) else [None]):
        where = f"chains[{i}]"
        _keys(chain, {"name", "table", "steps", "depth", "combine"}, {"name", "table", "steps", "depth", "combine"}, where)
        name = _ident(chain["name"], where + ".name")
        if chain["table"] != "reach_" + name or chain["table"] in chain_tables:
            raise PlanError("plan_identifier", where + ".table")
        check_path(chain["steps"], where + ".steps")
        _int(chain["depth"], 1, min(len(chain["steps"]), chain_depth_cap), where + ".depth")
        if chain["combine"] not in COMBINE:
            raise PlanError("chain_rule", where + ".combine")
        chain_tables[chain["table"]] = chain

    derived = set()
    for i, item in enumerate(plan["derived_edges"] if isinstance(plan["derived_edges"], list) else [None]):
        where = f"derived_edges[{i}]"
        _keys(item, {"name", "table", "algorithm", "between", "via", "top_k"},
              {"name", "table", "algorithm", "between", "via", "top_k"}, where)
        name = _ident(item["name"], where + ".name")
        if item["table"] != "d_" + name or item["table"] in derived:
            raise PlanError("plan_identifier", where + ".table")
        if item["algorithm"] not in ALGORITHMS:
            raise PlanError("plan_algorithm", where + ".algorithm")
        if item["between"] not in nodes or item["via"] not in chain_tables:
            raise PlanError("plan_shape", where)
        chain = chain_tables[item["via"]]
        first = edges[chain["steps"][0]["edge"]]
        start = first["to"] if chain["steps"][0]["reverse"] else first["from"]
        if start != item["between"]:
            raise PlanError("plan_shape", where + ".via")
        _int(item["top_k"], 1, 100, where + ".top_k")
        derived.add(item["table"])

    for i, score in enumerate(plan["scores"] if isinstance(plan["scores"], list) else [None]):
        where = f"scores[{i}]"
        _keys(score, {"metric", "nodes", "edges"}, {"metric", "nodes", "edges"}, where)
        if score["metric"] not in METRICS:
            raise PlanError("plan_algorithm", where + ".metric")
        if (not isinstance(score["nodes"], list) or not score["nodes"] or not all(n in nodes for n in score["nodes"])
                or not isinstance(score["edges"], list) or not score["edges"]
                or not all(e in edges for e in score["edges"])):
            raise PlanError("plan_shape", where)

    profiles = set()
    for i, chunk in enumerate(plan["chunks"] if isinstance(plan["chunks"], list) else [None]):
        where = f"chunks[{i}]"
        _keys(chunk, {"profile", "subject", "text", "refs"}, {"profile", "subject", "text", "refs"}, where)
        profile = _ident(chunk["profile"], where + ".profile")
        if profile in profiles or chunk["subject"] not in nodes:
            raise PlanError("chunk_rule", where)
        profiles.add(profile)
        if not isinstance(chunk["text"], str) or not chunk["text"].strip() or len(chunk["text"]) > 2000:
            raise PlanError("chunk_rule", where + ".text")
        subject = chunk["subject"]
        own = {c["name"] for c in nodes[subject]["columns"]}
        for match in PLACEHOLDER.finditer(chunk["text"]):
            reverse, first, second = match.group(1), match.group(2), match.group(3)
            if second is None:
                if reverse or snake(first) not in own:
                    raise PlanError("chunk_rule", where + ".text")
                continue
            edge = relation_edge(plan, subject, first, bool(reverse))
            if edge is None:
                raise PlanError("chunk_rule", where + ".text")
            target = edge["from"] if reverse else edge["to"]
            if snake(second) not in {c["name"] for c in nodes[target]["columns"]}:
                raise PlanError("chunk_rule", where + ".text")
        if not isinstance(chunk["refs"], list):
            raise PlanError("chunk_rule", where + ".refs")
        for k, path in enumerate(chunk["refs"]):
            check_path(path, f"{where}.refs[{k}]", start=subject)

    for i, series in enumerate(plan["series"] if isinstance(plan["series"], list) else [None]):
        where = f"series[{i}]"
        _keys(series, {"kind", "subject_table", "window_days"}, {"kind", "subject_table", "window_days"}, where)
        if series["kind"] not in SERIES_KINDS:
            raise PlanError("stream_source_in_plan" if series["kind"] in ("trade_price", "mandate_mark")
                            else "plan_shape", where + ".kind")
        if series["subject_table"] not in nodes:
            raise PlanError("plan_shape", where + ".subject_table")
        _int(series["window_days"], 1, 3660, where + ".window_days")

    extraction = plan["extraction"]
    _keys(extraction, {"enabled"}, {"enabled"}, "extraction")
    if not isinstance(extraction["enabled"], bool):
        raise PlanError("plan_shape", "extraction.enabled")
    return plan


def relation_edge(plan: dict, subject: str, relation_local: str, reverse: bool) -> dict | None:
    """The edge of the plan for `{relation.property}` (or `{^relation.property}`) of a chunk
    whose subject is the node table `subject`."""
    for edge in plan["edges"]:
        if local(edge["relation"]) != relation_local:
            continue
        if (edge["to"] if reverse else edge["from"]) == subject:
            return edge
    return None


@dataclass
class Generated:
    plans: dict = field(default_factory=dict)            # projection -> plan
    contracts: dict = field(default_factory=dict)        # contract -> compiled contract
    tests: dict = field(default_factory=dict)            # agent -> test form
    templates: dict = field(default_factory=dict)        # (contract, operation) -> template
    identity_probe: dict = field(default_factory=dict)
    policy: dict = field(default_factory=dict)           # data.json "ifp"
    release: dict = field(default_factory=dict)

    def contract_of(self, projection: str) -> str:
        """The agent contract whose projection this is (caller.kind = agent)."""
        for name, contract in sorted(self.policy.get("contracts", {}).items()):
            if contract.get("projection") == projection and contract.get("caller", {}).get("kind") == "agent":
                return name
        raise KeyError(projection)

    def scope(self, wall_scope: str) -> dict:
        return self.policy["wall_scopes"][wall_scope]

    def standing_builds(self, cell: str) -> list[tuple[str, str]]:
        """(projection, wall scope) of every standing build of the cell."""
        out = []
        for entry in self.policy.get("standing_builds", []):
            agent, slug = entry["agent"], entry["scope"]
            contract = self.policy["contracts"][agent]
            out.append((contract["projection"], f"{cell}-{slug}"))
        return out


def _read(path: pathlib.Path):
    return json.loads(path.read_text(encoding="utf-8"))


def load(root: str | None = None) -> Generated:
    """Read every generated file this image uses. Raises PlanError or ValueError on a defect.
    The folder is /app/generated; tests name another with IFP_GENERATED_DIR."""
    base = pathlib.Path(root or os.environ.get("IFP_GENERATED_DIR") or DEFAULT_ROOT)
    data = _read(base / "policy" / "data.json").get("ifp", {})
    caps = data.get("caps", {})
    out = Generated(policy=data, release=_read(base / "release.json"),
                    identity_probe=_read(base / "templates" / "_platform" / "identity_probe.json"))
    for path in sorted((base / "builder").glob("*.plan.json")):
        plan = check_plan(_read(path), chain_depth_cap=caps.get("chain_depth_cap", 4),
                          platform_row_cap=caps.get("build_row_cap", 50000))
        if path.name != plan["projection"] + ".plan.json":
            raise PlanError("plan_shape", path.name)
        out.plans[plan["projection"]] = plan
    for path in sorted((base / "contracts").glob("*.json")):
        out.contracts[path.stem] = _read(path)
    for path in sorted((base / "questions").glob("*.tests.json")):
        form = _read(path)
        out.tests[form["agent"]] = form
    for path in sorted((base / "templates").glob("*/*.json")):
        if path.parent.name == "_platform":
            continue
        out.templates[(path.parent.name, path.stem)] = _read(path)
    if not out.plans:
        raise ValueError("no builder plan in the image")
    return out
