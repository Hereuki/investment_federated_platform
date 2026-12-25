"""One compiled template (generated-layout.md 7.5) for each form of a team template:

- `.rq` + `.yaml`: the SPARQL template (until branch 54), `engines: ["ontop"]`;
- `.rq` + `.cypher` + `.yaml`: both forms, `engines: ["neo4j", "ontop"]`;
- `.cypher` + `.yaml` (kinds `graph`, `traversal`): `engines: ["neo4j"]`, no `sparql`;
- `.yaml` only, `kind: algorithm`: the compiler's Cypher in `algorithm`, `engines: ["neo4j"]`.

Every compiled template carries the members of the Neo4j engine (`engines`, `cypher`,
`cypher_parameters`, `deny`, `node_cap`, `size_rule`, `traversal`, `algorithm`,
`cypher_source_sha256`); the ones that do not apply are null (`[]` for `cypher_parameters`).
"""

from __future__ import annotations

from . import algorithms as alg
from . import cypher_check as cyp
from . import templates as tpl
from .common import sha256_hex, snake, term_name


def _parameters(spec: dict) -> list:
    out = []
    for parameter in spec.get("parameters") or []:
        item = {"name": parameter["name"], "encoder": parameter["type"], "required": bool(parameter.get("required", False))}
        if parameter["type"] == "entity":
            item["class"] = snake(term_name(parameter["class"]))
        for key in ("values", "max_length", "minimum", "maximum"):
            if key in parameter:
                item[key] = parameter[key]
        out.append(item)
    return out


def _neo4j_members(**given) -> dict:
    members = {"algorithm": None, "cypher": None, "cypher_parameters": [], "cypher_source_sha256": None,
               "deny": False, "engines": ["ontop"], "node_cap": None, "size_rule": None, "traversal": None}
    members.update(given)
    return members


def _base(contract: str, operation: str, spec: dict, source_bytes: bytes, columns: list, kind: str,
          subject_var: str | None, limit: int) -> dict:
    result = spec["result"]
    subject = result.get("subject") or {}
    total = bool(spec.get("aggregate"))
    stays = {"cross_region": False} if total and spec.get("cross_region") is False else {}
    return {
        **stays,
        "aggregate": total,
        "contract": contract,
        "identity_check": True,
        "kind": kind,
        "operation": operation,
        "parameters": _parameters(spec),
        "platform_slots": list(tpl.PLATFORM_SLOTS),
        "result": {
            "columns": columns,
            "limit": limit,
            "statement": result["statement"],
            "subject": {"class": None if total else subject.get("class"), "label": subject.get("label"),
                        "var": None if total else subject_var},
        },
        "source_sha256": "sha256:" + sha256_hex(source_bytes),
        "version": str(spec.get("version", "1.0.0")),
    }


def _spec_columns(spec: dict, scales: dict) -> list:
    columns = []
    for column in spec["result"].get("columns") or []:
        item = {"name": column["name"], "var": column["var"], "type": column["type"]}
        if column["type"] == "decimal":
            item["scale"] = scales.get(column["name"])
        if column["type"] == "enum" and "values" in column:
            item["values"] = list(column["values"])
        columns.append(item)
    return columns


def template_columns(template) -> list:
    """The result columns of a template as the caller sees them (the compiler's for an algorithm)."""
    spec = template.spec
    if template.rq is None and template.cypher is None and spec.get("kind") == "algorithm":
        name = (spec.get("algorithm") or {}).get("name")
        return alg.columns(name, spec.get("result") or {}) if name in alg.ALGORITHM_NAMES else []
    return list((spec.get("result") or {}).get("columns") or [])


def compile_one(view, contract: str, operation: str, template, contract_document: dict, caps: dict) -> dict:
    spec = template.spec
    cypher_sha = "sha256:" + sha256_hex(template.cypher_bytes)
    if template.cypher is not None:
        members = cyp.compile_cypher(view, operation, template.cypher, spec, caps)
        scales = members.pop("column_scales")
        neo4j = _neo4j_members(cypher=members["cypher"], cypher_parameters=members["cypher_parameters"],
                               cypher_source_sha256=cypher_sha, deny=members["deny"], node_cap=members["node_cap"],
                               traversal=members["traversal"])
    if template.rq is not None:
        item = tpl.compile_template(view, contract, operation, template.rq, spec, template.source_bytes)
        if template.cypher is not None:
            neo4j["engines"] = ["neo4j", "ontop"]
            item.update(neo4j)
        else:
            item.update(_neo4j_members())
        return item
    if template.cypher is not None:
        kind = spec.get("kind", "graph")
        limit = int(spec["node_cap"]) if kind == "traversal" else int(spec["result"]["limit"])
        item = _base(contract, operation, spec, template.source_bytes, _spec_columns(spec, scales), kind,
                     (spec["result"].get("subject") or {}).get("var"), limit)
        neo4j["engines"] = ["neo4j"]
        item.update(neo4j)
        return item
    members = alg.compile_algorithm(spec, contract_document, caps, view)
    item = _base(contract, operation, spec, template.source_bytes, members["columns"], "algorithm",
                 members["subject_var"], int(spec["result"]["limit"]))
    item.update(_neo4j_members(
        algorithm=members["algorithm"], cypher_source_sha256=cypher_sha, deny=True, engines=["neo4j"],
        node_cap=members["node_cap"], size_rule=members["size_rule"],
        cypher_parameters=[{"encoder": p["type"], "name": p["name"], "scale": None} for p in spec.get("parameters") or []]))
    return item


def engines_of(template) -> list:
    if template.rq is None:
        return ["neo4j"]
    return ["neo4j", "ontop"] if template.cypher is not None else ["ontop"]
