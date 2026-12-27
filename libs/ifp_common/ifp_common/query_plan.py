"""Query plans: the vocabulary, the checks and the compilation (docs/contracts/query-plans.md).

    vocab = vocabulary(label_map, terms_classes, terms_relations, projection_classes, contract="research")
    canonical = check(plan, vocab)             # PlanInvalid(reason) when refused
    template, bound = compile_plan(canonical, vocab)
    schema, description = tool_schema(vocab), tool_description(vocab)

A plan is data in the words of a contract; this module turns it into the text of one read-only
Cypher query whose labels, types and property names all come from the vocabulary, and whose
values are all parameters. The same plan and vocabulary always give the same text, in the query
API (before it calls a slot) and in the supervisor (which compiles it again and runs it).
It imports only the standard library and `ifp_common.cypher`, `ifp_common.decimals`.
"""

from __future__ import annotations

import copy
import datetime
import decimal
import hashlib
import json
import re

VERSION = 1
TEMPLATE_VERSION = "plan-1"
OPERATION = "query_plan"
LIMITS = {"max_follow": 3, "max_depth": 3, "max_filters": 4, "max_properties": 6, "max_ids": 20,
          "max_limit": 100, "default_limit": 50, "max_in_values": 20, "max_string": 200}
TYPES = ("string", "integer", "decimal", "date", "boolean")
OPS = {
    "eq": ("=", TYPES), "ne": ("<>", TYPES),
    "lt": ("<", ("integer", "decimal", "date")), "lte": ("<=", ("integer", "decimal", "date")),
    "gt": (">", ("integer", "decimal", "date")), "gte": (">=", ("integer", "decimal", "date")),
    "contains": ("CONTAINS", ("string",)), "starts_with": ("STARTS WITH", ("string",)),
    "in": ("IN", ("string", "integer")),
}
# The functions a compiled plan may hold (checked on the parsed text, section 5.6).
PLAN_FUNCTIONS = frozenset({"count", "tolower", "date"})
PLAN_CLAUSES = ("MATCH", "WHERE", "RETURN", "ORDER BY", "LIMIT")
REASONS = ("shape", "unknown_class", "unknown_relation", "relation_does_not_join", "direction_needed",
           "direction_wrong", "depth_not_allowed", "unknown_property", "ambiguous_class", "op_not_allowed",
           "value_type", "too_many_follows", "too_many_filters", "too_many_properties", "too_many_ids",
           "too_many_values", "group_needs_count", "sort_not_returned", "limit")
PROVENANCE = (("_prov_source", "source"), ("_prov_valid_from", "validFrom"), ("_prov_valid_to", "validTo"),
              ("_prov_known_at", "knownAt"))

_ENTITY_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_LOCAL = re.compile(r"^[A-Za-z][A-Za-z0-9]{0,62}$")
_LABEL = re.compile(r"^[A-Z][A-Za-z0-9]{0,62}$")
_TYPE = re.compile(r"^[A-Z][A-Z0-9_]{0,62}$")
_PROP = re.compile(r"^[a-z][A-Za-z0-9]{0,62}$")
_DECIMAL = re.compile(r"^-?\d{1,18}(\.\d{1,8})?$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_PLAN_KEYS = {"start", "follow", "return", "properties", "count", "group_by", "sort", "limit"}
_START_KEYS = {"class", "ids", "where"}
_FOLLOW_KEYS = {"relation", "class", "direction", "depth", "where"}
_FILTER_KEYS = {"property", "op", "value"}
_SORT_KEYS = {"property", "order"}


class PlanInvalid(ValueError):
    """A plan the checks refuse; `reason` is one word of REASONS, never caller text."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason if reason in REASONS else "shape"


# ------------------------------------------------------------------ vocabulary (section 2)

def _local(term: str) -> str:
    return term.split(":", 1)[1] if ":" in term else term


def vocabulary(label_map: dict, classes: list, relations: list, projection_classes: list, *,
               contract: str) -> dict:
    """The vocabulary of one contract: its classes the projection holds and its relations whose
    two ends are both among them, with labels, types and property types from the label map."""
    held = set(projection_classes)
    out_classes: dict[str, dict] = {}
    for term in sorted(set(classes) & held):
        entry = label_map["classes"].get(term)
        if entry is None:
            continue
        props: dict[str, dict] = {}
        for prop_term, spec in sorted(entry.get("properties", {}).items()):
            kind = spec.get("type")
            if kind not in TYPES:
                continue
            item = {"type": kind}
            if kind == "decimal":
                item["scale"] = int(spec.get("scale", 0))
            props[spec["property"]] = item
        name = "name" if "name" in props else None
        out_classes[_local(term)] = {"term": term, "label": entry["label"], "name": name, "properties": props}
    out_relations: dict[str, dict] = {}
    for term in sorted(relations):
        entry = label_map["relations"].get(term)
        if entry is None:
            continue
        src, dst = _local(entry["from"]), _local(entry["to"])
        if src in out_classes and dst in out_classes:
            out_relations[_local(term)] = {"term": term, "type": entry["type"], "from": src, "to": dst}
    return {"contract": contract, "version": VERSION, "classes": out_classes, "relations": out_relations,
            "limits": dict(LIMITS)}


def check_vocabulary(vocab: dict, label_map: dict) -> None:
    """ValueError when a vocabulary file does not agree with the label map (a start check)."""
    if vocab.get("version") != VERSION or not isinstance(vocab.get("classes"), dict):
        raise ValueError("plans: version or classes")
    for name, spec in vocab["classes"].items():
        entry = label_map["classes"].get(spec.get("term"))
        if entry is None or entry["label"] != spec.get("label") or not _LABEL.fullmatch(spec["label"]) \
                or _local(spec["term"]) != name:
            raise ValueError(f"plans: class {name}")
        known = {p["property"] for p in entry.get("properties", {}).values()}
        for prop in spec.get("properties", {}):
            if prop not in known or not _PROP.fullmatch(prop):
                raise ValueError(f"plans: property {name}.{prop}")
    for name, spec in (vocab.get("relations") or {}).items():
        entry = label_map["relations"].get(spec.get("term"))
        if entry is None or entry["type"] != spec.get("type") or not _TYPE.fullmatch(spec["type"]):
            raise ValueError(f"plans: relation {name}")
        if spec.get("from") not in vocab["classes"] or spec.get("to") not in vocab["classes"]:
            raise ValueError(f"plans: relation {name} ends")


# ------------------------------------------------------------------ the tool (section 6)

def _property_names(vocab: dict) -> list[str]:
    return sorted({"id"} | {p for c in vocab["classes"].values() for p in c["properties"]})


def tool_schema(vocab: dict) -> dict:
    """The input schema of the tool `query_plan` for this vocabulary (the plan's shapes)."""
    limits = vocab["limits"]
    classes = sorted(vocab["classes"])
    relations = sorted(vocab["relations"])
    value = {"anyOf": [{"type": "string", "maxLength": limits["max_string"]}, {"type": "number"},
                       {"type": "boolean"},
                       {"type": "array", "maxItems": limits["max_in_values"], "minItems": 1,
                        "items": {"anyOf": [{"type": "string", "maxLength": limits["max_string"]},
                                            {"type": "integer"}]}}]}
    prop_ref = {"type": "string", "pattern": r"^([A-Z][A-Za-z0-9]*\.)?[a-z][A-Za-z0-9]*$", "maxLength": 130}
    where = {"type": "array", "maxItems": limits["max_filters"], "items": {
        "type": "object", "additionalProperties": False, "required": ["property", "op", "value"],
        "properties": {"property": {"type": "string", "pattern": r"^[a-z][A-Za-z0-9]*$", "maxLength": 63},
                       "op": {"type": "string", "enum": list(OPS)}, "value": value}}}
    return {
        "type": "object", "additionalProperties": False, "required": ["start"],
        "properties": {
            "start": {"type": "object", "additionalProperties": False, "required": ["class"], "properties": {
                "class": {"type": "string", "enum": classes},
                "ids": {"type": "array", "minItems": 1, "maxItems": limits["max_ids"],
                        "items": {"type": "string", "pattern": _ENTITY_ID.pattern}},
                "where": where}},
            "follow": {"type": "array", "maxItems": limits["max_follow"], "items": {
                "type": "object", "additionalProperties": False, "required": ["relation", "class"], "properties": {
                    "relation": {"type": "string", "enum": relations},
                    "class": {"type": "string", "enum": classes},
                    "direction": {"type": "string", "enum": ["out", "in"]},
                    "depth": {"type": "integer", "minimum": 1, "maximum": limits["max_depth"]},
                    "where": where}}},
            "return": {"type": "string", "enum": ["start", "last"]},
            "properties": {"type": "array", "maxItems": limits["max_properties"], "items": prop_ref},
            "count": {"type": "boolean"},
            "group_by": {"anyOf": [prop_ref, {"type": "null"}]},
            "sort": {"type": "object", "additionalProperties": False, "required": ["property"], "properties": {
                "property": prop_ref, "order": {"type": "string", "enum": ["asc", "desc"]}}},
            "limit": {"type": "integer", "minimum": 1, "maximum": limits["max_limit"]},
        },
    }


def _examples(vocab: dict) -> str:
    """Two or three worked examples in the contract's own words (small models copy examples well):
    every thing of the class with the most relations; those linked to a named thing; a count."""
    classes, relations = vocab["classes"], vocab["relations"]
    if not classes:
        return ""
    degree = {name: sum(1 for r in relations.values() if name in (r["from"], r["to"])) for name in classes}
    main = sorted(classes, key=lambda c: (-degree[c], c))[0]
    out = [f' All {main} things: {{"start": {{"class": "{main}"}}}}.']
    for rel_name, rel in sorted(relations.items()):
        if rel["from"] == rel["to"]:
            continue
        other = rel["to"] if rel["from"] == main else rel["from"] if rel["to"] == main else None
        if other and classes[other].get("name"):
            out.append(f' {main} things linked to a {other} whose name contains a word: {{"start": {{"class": '
                       f'"{main}"}}, "follow": [{{"relation": "{rel_name}", "class": "{other}", "where": '
                       f'[{{"property": "name", "op": "contains", "value": "<word>"}}]}}], "return": "start"}}.')
            break
    out.append(f' How many {main} things: {{"start": {{"class": "{main}"}}, "count": true}}.')
    return " Examples:" + "".join(out)


def tool_description(vocab: dict) -> str:
    """One compact text: what the tool does, worked examples, then the words a plan may use."""
    parts = ["Build a read-only query of this view when no other operation answers the question. Start at a "
             "class (with filters; with ids only when an earlier fact gave them, never invented), follow "
             "relations, return the start or last node with properties (Class.property for another node of the "
             "plan), optionally count, sort, limit." + _examples(vocab) + " Classes:"]
    for name, spec in sorted(vocab["classes"].items()):
        parts.append(f" {name}({', '.join(['id'] + sorted(spec['properties']))});")
    parts.append(" Relations (from -> to; follow it 'out' from 'from', 'in' from 'to'):")
    for name, spec in sorted(vocab["relations"].items()):
        parts.append(f" {name}: {spec['from']} -> {spec['to']};")
    return "".join(parts).rstrip(";") + "."


# ------------------------------------------------------------------ the checks (section 4)

def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _value(kind: str, value, scale: int, max_string: int):
    """The value in canonical form for a property type; PlanInvalid('value_type') otherwise."""
    if kind == "string":
        if isinstance(value, str) and 0 < len(value) <= max_string:
            return value
    elif kind == "integer":
        if _is_int(value) and abs(value) < 10 ** 18:
            return value
    elif kind == "decimal":
        text = None
        if _is_int(value):
            text = str(value)
        elif isinstance(value, decimal.Decimal) and value.is_finite() and abs(value) < 10 ** 18:
            text = format(value, "f")   # the query API parses JSON numbers with a fraction as Decimal
        elif isinstance(value, float) and value == value and abs(value) < 1e18:
            text = repr(value)
            if text.endswith(".0"):
                text = text[:-2]
        elif isinstance(value, str):
            text = value.strip()
        if text is not None and _DECIMAL.fullmatch(text):
            decimals = len(text.split(".")[1]) if "." in text else 0
            if decimals <= scale:
                return text
    elif kind == "date":
        if isinstance(value, str) and _DATE.fullmatch(value):
            try:
                datetime.date.fromisoformat(value)
                return value
            except ValueError:
                pass
    elif kind == "boolean":
        if isinstance(value, bool):
            return value
    raise PlanInvalid("value_type")


def _filters(raw, cls: dict, vocab: dict) -> list[dict]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise PlanInvalid("shape")
    out = []
    limits = vocab["limits"]
    for item in raw:
        if not isinstance(item, dict) or set(item) != _FILTER_KEYS:
            raise PlanInvalid("shape")
        prop, op, value = item["property"], item["op"], item["value"]
        if not isinstance(prop, str) or not isinstance(op, str):
            raise PlanInvalid("shape")
        spec = {"type": "string"} if prop == "id" else cls["properties"].get(prop)
        if spec is None:
            raise PlanInvalid("unknown_property")
        if op not in OPS:
            raise PlanInvalid("op_not_allowed")
        if spec["type"] not in OPS[op][1]:
            raise PlanInvalid("op_not_allowed")
        scale = spec.get("scale", 0)
        if op == "in":
            if not isinstance(value, list) or not value:
                raise PlanInvalid("value_type")
            if len(value) > limits["max_in_values"]:
                raise PlanInvalid("too_many_values")
            value = [_value(spec["type"], v, scale, limits["max_string"]) for v in value]
        else:
            value = _value(spec["type"], value, scale, limits["max_string"])
        out.append({"property": prop, "op": op, "value": value})
    return out


def _class(vocab: dict, name) -> dict:
    if not isinstance(name, str) or name not in vocab["classes"]:
        raise PlanInvalid("unknown_class")
    return vocab["classes"][name]


def check(plan, vocab: dict) -> dict:
    """The plan in canonical form (defaults filled, directions inferred); PlanInvalid otherwise."""
    limits = vocab["limits"]
    if not isinstance(plan, dict) or not set(plan) <= _PLAN_KEYS or "start" not in plan:
        raise PlanInvalid("shape")
    start = plan["start"]
    if not isinstance(start, dict) or not set(start) <= _START_KEYS or "class" not in start:
        raise PlanInvalid("shape")
    start_cls = _class(vocab, start["class"])
    out_start: dict = {"class": start["class"]}
    ids = start.get("ids")
    if ids is not None:
        if not isinstance(ids, list) or not ids:
            raise PlanInvalid("shape")
        if len(ids) > limits["max_ids"]:
            raise PlanInvalid("too_many_ids")
        if not all(isinstance(i, str) and _ENTITY_ID.fullmatch(i) for i in ids):
            raise PlanInvalid("value_type")
        out_start["ids"] = list(dict.fromkeys(ids))
    out_start["where"] = _filters(start.get("where"), start_cls, vocab)
    nodes = [start["class"]]
    follows = plan.get("follow") or []
    if not isinstance(follows, list):
        raise PlanInvalid("shape")
    if len(follows) > limits["max_follow"]:
        raise PlanInvalid("too_many_follows")
    out_follow = []
    for step in follows:
        if not isinstance(step, dict) or not set(step) <= _FOLLOW_KEYS or not {"relation", "class"} <= set(step):
            raise PlanInvalid("shape")
        rel_name = step["relation"]
        if not isinstance(rel_name, str) or rel_name not in vocab["relations"]:
            raise PlanInvalid("unknown_relation")
        rel = vocab["relations"][rel_name]
        target_cls = _class(vocab, step["class"])
        before, target = nodes[-1], step["class"]
        possible = []
        if rel["from"] == before and rel["to"] == target:
            possible.append("out")
        if rel["to"] == before and rel["from"] == target:
            possible.append("in")
        if not possible:
            raise PlanInvalid("relation_does_not_join")
        direction = step.get("direction")
        if direction is not None and direction not in ("out", "in"):
            raise PlanInvalid("shape")
        if direction is None:
            if len(possible) > 1:
                raise PlanInvalid("direction_needed")
            direction = possible[0]
        elif direction not in possible:
            raise PlanInvalid("direction_wrong")
        depth = step.get("depth", 1)
        if not _is_int(depth) or not 1 <= depth <= limits["max_depth"]:
            raise PlanInvalid("depth_not_allowed")
        if depth > 1 and rel["from"] != rel["to"]:
            raise PlanInvalid("depth_not_allowed")
        out_follow.append({"relation": rel_name, "class": target, "direction": direction, "depth": depth,
                           "where": _filters(step.get("where"), target_cls, vocab)})
        nodes.append(target)
    if sum(len(f["where"]) for f in [out_start] + out_follow) > limits["max_filters"]:
        raise PlanInvalid("too_many_filters")
    returned = plan.get("return", "last")
    if returned not in ("start", "last"):
        raise PlanInvalid("shape")
    r_index = 0 if returned == "start" else len(nodes) - 1

    def ref(name) -> list:
        """[node index, property] of a property reference."""
        if not isinstance(name, str) or len(name) > 130:
            raise PlanInvalid("shape")
        if "." in name:
            cls_name, prop = name.split(".", 1)
            if cls_name not in vocab["classes"] or cls_name not in nodes:
                raise PlanInvalid("unknown_class")
            if nodes.count(cls_name) > 1:
                raise PlanInvalid("ambiguous_class")
            index = nodes.index(cls_name)
        else:
            index, prop = r_index, name
        cls = vocab["classes"][nodes[index]]
        if prop != "id" and prop not in cls["properties"]:
            raise PlanInvalid("unknown_property")
        return [index, prop]

    props = plan.get("properties") or []
    if not isinstance(props, list):
        raise PlanInvalid("shape")
    if len(props) > limits["max_properties"]:
        raise PlanInvalid("too_many_properties")
    refs = []
    for name in props:
        item = ref(name)
        if item not in refs and not (item[0] == r_index and item[1] in ("id", vocab["classes"][nodes[r_index]]["name"])):
            refs.append(item)
    count = plan.get("count", False)
    if not isinstance(count, bool):
        raise PlanInvalid("shape")
    group = plan.get("group_by")
    if group is not None and not count:
        raise PlanInvalid("group_needs_count")
    group_ref = ref(group) if group is not None else None
    sort = plan.get("sort")
    out_sort = None
    if sort is not None:
        if not isinstance(sort, dict) or not set(sort) <= _SORT_KEYS or "property" not in sort:
            raise PlanInvalid("shape")
        order = sort.get("order", "asc")
        if order not in ("asc", "desc"):
            raise PlanInvalid("shape")
        if count:
            if sort["property"] == "count":
                out_sort = {"property": "count", "order": order}
            elif group_ref is not None and ref(sort["property"]) == group_ref:
                out_sort = {"property": "group", "order": order}
            else:
                raise PlanInvalid("sort_not_returned")
        else:
            item = ref(sort["property"])
            if item not in refs and not (item[0] == r_index and item[1] in ("id", vocab["classes"][nodes[r_index]]["name"])):
                if len(refs) >= limits["max_properties"]:
                    raise PlanInvalid("too_many_properties")
                refs.append(item)
            out_sort = {"property": item, "order": order}
    limit = plan.get("limit", limits["default_limit"])
    if not _is_int(limit) or not 1 <= limit <= limits["max_limit"]:
        raise PlanInvalid("limit")
    return {"version": VERSION, "start": out_start, "follow": out_follow, "return": returned,
            "properties": [] if count else refs, "count": count, "group_by": group_ref,
            "sort": out_sort, "limit": limit}


def canonical_sha256(canonical: dict) -> str:
    text = json.dumps(canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def text_sha256(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ the compilation (section 5)

def _bind(kind: str, value, scale: int):
    if kind == "decimal":
        from ifp_common.decimals import to_scaled

        return to_scaled(value, scale)
    return value


def _column_name(nodes: list[str], index: int, prop: str, r_index: int) -> str:
    return prop if index == r_index else f"{nodes[index]}.{prop}"


def compile_plan(canonical: dict, vocab: dict) -> tuple[dict, dict]:
    """(template dict, bound parameters) of a checked plan; the text is checked by the shared
    Cypher parser (closed clause and function lists) before it is returned."""
    classes = vocab["classes"]
    nodes = [canonical["start"]["class"]] + [f["class"] for f in canonical["follow"]]
    r_index = 0 if canonical["return"] == "start" else len(nodes) - 1
    bound: dict = {}
    where: list[str] = []
    counter = [0]

    def param(value) -> str:
        counter[0] += 1
        name = f"p{counter[0]}"
        bound[name] = value
        return "$" + name

    def filters(index: int, items: list[dict]) -> None:
        cls = classes[nodes[index]]
        for item in items:
            prop, op, value = item["property"], item["op"], item["value"]
            spec = {"type": "string"} if prop == "id" else cls["properties"][prop]
            scale = spec.get("scale", 0)
            symbol = OPS[op][0]
            left = f"n{index}.{prop}"
            if op == "in":
                where.append(f"{left} IN {param([_bind(spec['type'], v, scale) for v in value])}")
            elif op in ("contains", "starts_with"):
                where.append(f"toLower({left}) {symbol} toLower({param(value)})")
            elif spec["type"] == "date":
                where.append(f"{left} {symbol} date({param(value)})")
            else:
                where.append(f"{left} {symbol} {param(_bind(spec['type'], value, scale))}")

    path = f"(n0:{classes[nodes[0]]['label']})"
    for k, step in enumerate(canonical["follow"], start=1):
        rel = vocab["relations"][step["relation"]]
        hops = f"*1..{step['depth']}" if step["depth"] > 1 else ""
        target = f"(n{k}:{classes[step['class']]['label']})"
        if step["direction"] == "out":
            path += f"-[r{k}:{rel['type']}{hops}]->{target}"
        else:
            path += f"<-[r{k}:{rel['type']}{hops}]-{target}"
    if canonical["start"].get("ids"):
        where.append(f"n0.id IN {param(list(canonical['start']['ids']))}")
    filters(0, canonical["start"]["where"])
    for k, step in enumerate(canonical["follow"], start=1):
        filters(k, step["where"])
    for k in range(len(nodes)):
        where.append(f"NOT n{k}.id IN $deny")
    r_cls = classes[nodes[r_index]]
    lines = ["MATCH (_b:Build {buildId: $_build_id, projection: $_projection, wallScope: $_wall_scope, region: $_region})",
             f"MATCH {path}", "WHERE " + " AND ".join(where)]
    limit = canonical["limit"]
    if canonical["count"]:
        group = canonical["group_by"]
        if group is None:
            lines.append(f"RETURN 'view' AS counted_in, count(DISTINCT n{r_index}) AS number, "
                         f"count(DISTINCT n{r_index}) AS group_size")
            lines.append("ORDER BY counted_in")
            columns = [{"name": "counted_in", "type": "enum", "values": ["view"], "var": "counted_in"},
                       {"name": "number", "type": "integer", "var": "number"},
                       {"name": "group_size", "type": "integer", "var": "group_size"}]
            statement = f"{{number}} {nodes[r_index]} in this view."
            label = f"{nodes[r_index]} in this view"
        else:
            g_index, g_prop = group
            g_spec = {"type": "string"} if g_prop == "id" else classes[nodes[g_index]]["properties"][g_prop]
            lines.append(f"RETURN n{g_index}.{g_prop} AS grp, count(DISTINCT n{r_index}) AS number, "
                         f"count(DISTINCT n{r_index}) AS group_size")
            sort = canonical["sort"] or {"property": "count", "order": "desc"}
            key = "number" if sort["property"] == "count" else "grp"
            lines.append(f"ORDER BY {key} {sort['order'].upper()}, grp")
            columns = [{"name": "grp", "type": "string" if g_spec["type"] != "integer" else "integer", "var": "grp"},
                       {"name": "number", "type": "integer", "var": "number"},
                       {"name": "group_size", "type": "integer", "var": "group_size"}]
            statement = f"{{grp}}: {{number}} {nodes[r_index]}."
            label = "{grp}"
        lines.append(f"LIMIT {limit + 1}")
        result = {"columns": columns, "limit": limit, "statement": statement, "subject": {"label": label}}
        aggregate = True
    else:
        r_var = f"n{r_index}"
        returns = [f"{r_var}.id AS subject"]
        columns = [{"name": "subject", "type": "entity", "var": "subject"}]
        if r_cls["name"]:
            returns.append(f"{r_var}.{r_cls['name']} AS subject_label")
            columns.append({"name": "subject_label", "type": "string", "var": "subject_label"})
        statement_parts = []
        sort_column = None
        for j, (index, prop) in enumerate(canonical["properties"], start=1):
            spec = {"type": "string"} if prop == "id" else classes[nodes[index]]["properties"][prop]
            column = {"name": _column_name(nodes, index, prop, r_index), "type": spec["type"], "var": f"c{j}"}
            if spec["type"] == "decimal":
                column["scale"] = spec["scale"]
            if spec["type"] == "string" and prop == "id":
                column["type"] = "entity"
            columns.append(column)
            returns.append(f"n{index}.{prop} AS c{j}")
            statement_parts.append(f"{column['name']} {{c{j}}}")
            if canonical["sort"] and canonical["sort"]["property"] == [index, prop]:
                sort_column = f"c{j}"
        if canonical["sort"] and sort_column is None:
            index, prop = canonical["sort"]["property"]
            sort_column = "subject_label" if prop == r_cls["name"] and index == r_index else "subject"
        returns += [f"{r_var}.{tag} AS {alias}" for alias, tag in PROVENANCE]
        lines.append("RETURN DISTINCT " + ", ".join(returns))
        order = f"{sort_column} {canonical['sort']['order'].upper()}, subject" if sort_column else "subject"
        lines.append(f"ORDER BY {order}")
        lines.append(f"LIMIT {limit + 1}")
        label = "{subject_label}" if r_cls["name"] else "{subject}"
        statement = f"{label} ({nodes[r_index]})" + ("; " + ", ".join(statement_parts) if statement_parts else "") + "."
        result = {"columns": columns, "limit": limit, "statement": statement,
                  "subject": {"class": r_cls["term"], "label": label, "var": "subject"}}
        aggregate = False
    text = "\n".join(lines)
    guard(text)
    template = {
        "aggregate": aggregate, "algorithm": None, "contract": vocab["contract"], "cypher": text,
        "cypher_parameters": [{"encoder": "plan", "name": name, "scale": None} for name in sorted(bound)],
        "deny": True, "engines": ["neo4j"], "identity_check": True, "kind": "graph", "node_cap": None,
        "operation": OPERATION, "parameters": [], "platform_slots": ["_build_id", "_projection", "_wall_scope",
                                                                     "_region"],
        "result": result, "size_rule": None, "traversal": None, "version": TEMPLATE_VERSION,
        "plan_sha256": canonical_sha256(canonical), "cypher_sha256": text_sha256(text),
    }
    return template, bound


def guard(text: str) -> None:
    """The compiled text must parse in the shared read-only grammar, hold only PLAN_CLAUSES and
    PLAN_FUNCTIONS (section 5.6); ValueError otherwise."""
    from ifp_common.cypher import CypherError, clauses, functions_used, parse

    try:
        tree = parse(text)
        names = clauses(text)
    except CypherError as error:
        raise ValueError(f"plan_not_compiled: {type(error).__name__}") from None
    if any(name not in PLAN_CLAUSES for name in names):
        raise ValueError("plan_not_compiled: clause")
    for call in functions_used(tree):
        if getattr(call, "key", "").lower() not in PLAN_FUNCTIONS:
            raise ValueError("plan_not_compiled: function")


def readable(canonical: dict) -> dict:
    """A deep copy of the canonical plan, for an envelope or a log."""
    return copy.deepcopy(canonical)
