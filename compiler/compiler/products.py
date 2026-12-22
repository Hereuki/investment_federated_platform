"""Data products: check them (generated-layout.md, section 3) and write the ingest plans (7.6),
the data checks (7.7) and the catalog list of products (7.11).
"""

from __future__ import annotations

import re

from .agents import code_findings
from .common import CORE_GRAPHS, FAMILIES, jsonable, local, snake, term_name

STRENGTH = {"none": 0, "constant": 1, "column": 2, "rows": 3}
SERIES_KINDS = ("eod_close", "factor_return", "macro_value", "trade_price", "mandate_mark")
COLUMN_RE = re.compile(r"\{([A-Za-z0-9_]+)\}")
SLA_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def _columns(product) -> dict:
    """Schema object name -> {property name: property} of the data contract."""
    out = {}
    for obj in (product.contract.get("schema") or []):
        out[obj.get("name")] = {p.get("name"): p for p in obj.get("properties") or []}
    return out


def _walls(sources) -> set:
    return {w.get("id") for w in sources.policy.documents["walls.yaml"].get("walls") or []}


def check(sources, product) -> list[tuple[str, str, str]]:
    """(file name, code, sentence) for every problem of one product."""
    out = []
    p, ident = product.product, product.id
    family = ident.split(".", 1)[0]

    def add(file, code, message):
        out.append((file, code, message))

    for file, document in (("product.yaml", p), ("mapping.yaml", product.mapping)):
        for code, message in code_findings(document):
            add(file, code, message)
    if p.get("product") != ident:
        add("product.yaml", "wrong_name", f"product is {p.get('product')!r}; the folder makes it {ident}")
    if p.get("family") != family or family not in FAMILIES:
        add("product.yaml", "wrong_name", f"family must be {family}")
    if not isinstance(p.get("walls"), dict) or p["walls"].get("kind") not in STRENGTH:
        add("product.yaml", "missing_wall_rule", f"{ident} has no wall rule (walls: none, constant, column or rows); "
                                                 "there is no default")
    if not isinstance(p.get("residency"), dict) or p["residency"].get("kind") not in ("global", "cell", "column"):
        add("product.yaml", "missing_wall_rule", f"{ident} has no residency rule (residency: global, cell or column)")
    for key in ("synthetic", "records_availability"):
        if not isinstance(p.get(key), bool):
            add("product.yaml", "syntax", f"{key} is true or false")
    if (p.get("ingest") or {}).get("mode") not in ("batch", "stream"):
        add("product.yaml", "syntax", "ingest.mode is batch or stream")
    if not isinstance(p.get("freshness_target_seconds"), int) or not re.match(r"^[01]\.\d{3}$", str(p.get("quality_target", ""))):
        add("product.yaml", "syntax", "freshness_target_seconds is a whole number; quality_target a text like \"0.980\"")
    for graph in p.get("core_graphs") or []:
        if graph not in CORE_GRAPHS:
            add("product.yaml", "unknown_term", f"core_graphs: {graph} is not one of the eight core graphs")
    if not isinstance(p.get("owner"), str) or not p.get("owner"):
        add("product.yaml", "syntax", "owner names the team that owns the product")

    columns = _columns(product)
    all_columns = {name for props in columns.values() for name in props}
    walls = p.get("walls") if isinstance(p.get("walls"), dict) else {}
    if walls.get("kind") in ("column", "rows") and walls.get("column") not in all_columns:
        add("product.yaml", "unknown_column", f"walls.column {walls.get('column')} is not a column of the data contract")
    if walls.get("kind") == "column" and walls.get("wall_key") not in ("mandate", "restricted_list"):
        add("product.yaml", "missing_wall_rule", "walls.wall_key is mandate or restricted_list")
    if walls.get("kind") == "constant":
        for wall in walls.get("walls") or []:
            if wall not in _walls(sources):
                add("product.yaml", "unknown_scope", f"walls: {wall} is not a registered wall (policy/walls.yaml)")
        if not walls.get("walls"):
            add("product.yaml", "missing_wall_rule", "a constant wall rule names at least one wall")
    residency = p.get("residency") if isinstance(p.get("residency"), dict) else {}
    if residency.get("kind") == "column" and residency.get("column") not in all_columns:
        add("product.yaml", "unknown_column", f"residency.column {residency.get('column')} is not a column of the data contract")

    contract = product.contract
    if contract.get("id") != ident or contract.get("dataProduct") != ident:
        add("contract.odcs.yaml", "wrong_name", f"id and dataProduct must be {ident}")
    if contract.get("apiVersion") != "v3.2.0" or contract.get("kind") != "DataContract":
        add("contract.odcs.yaml", "syntax", "apiVersion v3.2.0 and kind DataContract (ODCS 3.2.0)")
    for obj, props in columns.items():
        for name, prop in props.items():
            for rule in prop.get("quality") or []:
                if rule.get("type") == "custom" and (rule.get("engine") != "ifp" or rule.get("implementation") != "not_future"
                                                     or rule.get("severity") not in ("score", "reject")):
                    add("contract.odcs.yaml", "unsupported_shape",
                        f"{obj}.{name}: a custom quality rule has engine ifp, implementation not_future and severity "
                        "score or reject")
    out += [("mapping.yaml", code, message) for code, message in _mapping_problems(sources, product, columns)]
    return out


def _mapping_problems(sources, product, columns) -> list:
    onto = sources.ontology
    mapping = product.mapping
    out = []
    if mapping.get("product") != product.id:
        out.append(("wrong_name", f"product is {mapping.get('product')!r}, must be {product.id}"))
    records = bool(product.product.get("records_availability"))
    for name, obj in sorted((mapping.get("objects") or {}).items()):
        if name not in columns:
            out.append(("unknown_column", f"objects.{name} is not a schema object of the data contract"))
            continue
        known = columns[name]

        def need(text, where, template=False):
            """A column name, or (template) a text whose {column} parts name columns."""
            if text is None:
                return
            for column in COLUMN_RE.findall(str(text)) if template else [text]:
                if column not in known:
                    out.append(("unknown_column", f"objects.{name}.{where}: {column} is not a column of {name}"))

        time = obj.get("time") or {}
        if not time.get("valid_from"):
            out.append(("syntax", f"objects.{name}.time.valid_from names a column"))
        for key in ("valid_from", "valid_to", "known_at"):
            if time.get(key):
                need(time[key], f"time.{key}")
        if records and not time.get("known_at"):
            out.append(("syntax", f"objects.{name}.time.known_at is required: records_availability is true"))
        for index, entity in enumerate(obj.get("entities") or []):
            cls = term_name(entity.get("class"))
            if cls not in onto.classes:
                out.append(("unknown_term", f"objects.{name}.entities.{index}: {entity.get('class')} is not a class of the ontology"))
                continue
            need(entity.get("id"), f"entities.{index}.id", template=True)
            for prop, column in sorted((entity.get("properties") or {}).items()):
                if onto.prop(cls, prop) is None:
                    out.append(("unknown_term", f"objects.{name}.entities.{index}: ifp:{prop} is not a property of ifp:{cls}"))
                need(column, f"entities.{index}.properties.{prop}")
        for index, relation in enumerate(obj.get("relations") or []):
            rname = term_name(relation.get("relation"))
            rel_ = onto.relations.get(rname)
            if rel_ is None:
                out.append(("unknown_term", f"objects.{name}.relations.{index}: {relation.get('relation')} is not a relation"))
                continue
            for end, wanted in (("from", rel_.domain), ("to", rel_.range)):
                item = relation.get(end) or {}
                if term_name(item.get("class")) != wanted:
                    out.append(("unknown_term", f"objects.{name}.relations.{index}.{end}: ifp:{rname} has ifp:{wanted} "
                                                f"at this end, not {item.get('class')}"))
                if item.get("resolve") not in (None, "none", "must_exist"):
                    out.append(("syntax", f"objects.{name}.relations.{index}.{end}.resolve is must_exist or none"))
                need(item.get("id"), f"relations.{index}.{end}.id", template=True)
            for attribute, column in sorted((relation.get("attributes") or {}).items()):
                if onto.attribute(rname, attribute) is None:
                    out.append(("unknown_term", f"objects.{name}.relations.{index}: {attribute} is not an attribute of ifp:{rname}"))
                need(column, f"relations.{index}.attributes.{attribute}")
        for index, series in enumerate(obj.get("series") or []):
            if series.get("kind") not in SERIES_KINDS:
                out.append(("syntax", f"objects.{name}.series.{index}: kind is one of {', '.join(SERIES_KINDS)}"))
            subject = series.get("subject") or {}
            if term_name(subject.get("class")) not in onto.classes:
                out.append(("unknown_term", f"objects.{name}.series.{index}: {subject.get('class')} is not a class"))
            for key in ("ts", "value"):
                need(series.get(key), f"series.{index}.{key}")
            for key in ("series_id", "unit"):
                need(series.get(key), f"series.{index}.{key}", template=True)
            need(subject.get("id"), f"series.{index}.subject.id", template=True)
            when = series.get("when")
            if when:
                need(when.get("column"), f"series.{index}.when.column")
    return out


def check_lineage(products) -> list[tuple[object, str, str]]:
    """Rules 1 and 2 of section 3.4, over all products: (product, code, sentence)."""
    out = []
    by_id = {p.id: p for p in products}
    for p in products:
        rule = p.product.get("walls") or {}
        mine = STRENGTH.get(rule.get("kind"))
        for ident in (p.product.get("lineage") or {}).get("inputs") or []:
            if ident not in by_id:
                out.append((p, "unknown_term", f"lineage input {ident} is not a data product"))
                continue
            other = by_id[ident].product.get("walls") or {}
            theirs = STRENGTH.get(other.get("kind"))
            if mine is None or theirs is None:
                continue
            ok = (theirs == 0 or
                  (theirs == 1 and (mine in (2, 3) or (mine == 1 and set(other.get("walls") or []) <= set(rule.get("walls") or [])))) or
                  (theirs == 2 and (mine == 3 or (mine == 2 and rule.get("wall_key") == other.get("wall_key")))) or
                  (theirs == 3 and mine == 3))
            if not ok:
                out.append((p, "weaker_wall_rule", f"{p.id} has a weaker wall rule than its input {ident}"))
        if p.product.get("family") == "internal" and rule.get("kind") == "none" and not p.product.get("public_approved_by"):
            out.append((p, "missing_public_approval", f"{p.id} is internal and behind no wall; it needs public_approved_by"))
    return out


def _resolve(end: dict) -> dict | None:
    if end.get("resolve") == "must_exist":
        return {"mode": "must_exist", "table": f"rec.{snake(local(end['class']))}"}
    return None


def ingest_plan(onto, product) -> dict:
    schema = {s["name"]: s for s in product.contract.get("schema") or []}
    objects = {}
    for name, obj in sorted((product.mapping.get("objects") or {}).items()):
        writes = []
        for entity in obj.get("entities") or []:
            cls = term_name(entity["class"])
            writes.append({"columns": {snake(k): v for k, v in sorted((entity.get("properties") or {}).items())},
                           "id": entity["id"], "table": f"rec.{snake(cls)}"})
        for relation in obj.get("relations") or []:
            rname = term_name(relation["relation"])
            write = {"dst_id": relation["to"]["id"], "src_id": relation["from"]["id"], "table": f"rec.rel_{snake(rname)}"}
            if _resolve(relation["to"]):
                write["resolve"] = _resolve(relation["to"])
            if _resolve(relation["from"]):
                write["src_resolve"] = _resolve(relation["from"])
            if relation.get("attributes"):
                write["columns"] = {snake(k): v for k, v in sorted(relation["attributes"].items())}
            writes.append(write)
        for series in obj.get("series") or []:
            subject = {"id": series["subject"]["id"], "table": f"rec.{snake(term_name(series['subject']['class']))}"}
            if _resolve(series["subject"]):
                subject["resolve"] = _resolve(series["subject"])
            write = {"kind": series["kind"], "series_id": series["series_id"], "subject": subject,
                     "table": "ts.tick" if series["kind"] in ("trade_price", "mandate_mark") else "ts.series_value",
                     "ts": series["ts"], "unit": series.get("unit"), "value": series["value"]}
            if series.get("when"):
                write["when"] = series["when"]
            writes.append(write)
        time = obj.get("time") or {}
        objects[name] = {"file": schema[name].get("physicalName", f"{name}.jsonl"),
                         "time": {"known_at": time.get("known_at"), "valid_from": time.get("valid_from"),
                                  "valid_to": time.get("valid_to")},
                         "writes": writes}
    p = product.product
    return {"contract_version": str(product.contract.get("version")), "family": p["family"],
            "lineage_inputs": sorted((p.get("lineage") or {}).get("inputs") or []), "objects": objects,
            "product": product.id, "records_availability": bool(p["records_availability"]), "residency": p["residency"],
            "synthetic": bool(p["synthetic"]), "walls": p["walls"]}


def _shape_checks(obj: str, column: str, datatype: str, scale, pattern=None, lo=None, hi=None, values=None) -> list:
    out = [{"column": column, "datatype": f"xsd:{datatype}", "id": f"{obj}.{column}.type", "kind": "datatype",
            "object": obj, "severity": "reject"}]
    if datatype == "decimal" and scale is not None:
        out.append({"column": column, "id": f"{obj}.{column}.scale", "kind": "scale", "object": obj, "scale": scale,
                    "severity": "reject"})
    if pattern:
        out.append({"column": column, "id": f"{obj}.{column}.pattern", "kind": "pattern", "object": obj,
                    "pattern": pattern, "severity": "reject"})
    if lo is not None or hi is not None:
        item = {"column": column, "id": f"{obj}.{column}.range", "kind": "range", "object": obj, "severity": "reject"}
        if lo is not None:
            item["min"] = lo
        if hi is not None:
            item["max"] = hi
        out.append(item)
    if values:
        out.append({"column": column, "id": f"{obj}.{column}.in", "kind": "in", "object": obj, "severity": "reject",
                    "values": list(values)})
    return out


def checks(onto, product) -> dict:
    """The data checks of one product, from the shapes of the mapped classes and the contract (7.7)."""
    out = []
    schema = {s["name"]: s for s in product.contract.get("schema") or []}
    for name, obj in sorted((product.mapping.get("objects") or {}).items()):
        props = schema[name].get("properties") or []
        for column in props:
            if column.get("required"):
                out.append({"column": column["name"], "id": f"{name}.{column['name']}.required", "kind": "required",
                            "object": name, "severity": "reject"})
            for rule in column.get("quality") or []:
                if rule.get("type") == "custom" and rule.get("engine") == "ifp":
                    out.append({"column": column["name"], "id": f"{name}.{column['name']}.{rule['implementation']}",
                                "kind": rule["implementation"], "object": name, "severity": rule.get("severity", "reject")})
        keys = [c["name"] for c in sorted((c for c in props if c.get("primaryKey")),
                                          key=lambda c: c.get("primaryKeyPosition", 0))]
        if keys:
            out.append({"columns": keys, "id": f"{name}.primary_key.unique", "kind": "unique", "object": name,
                        "severity": "reject"})
        for entity in obj.get("entities") or []:
            cls = term_name(entity["class"])
            for prop, column in sorted((entity.get("properties") or {}).items()):
                shape = onto.prop(cls, prop)
                if shape.required:
                    out.append({"column": column, "id": f"{name}.{column}.required", "kind": "required", "object": name,
                                "severity": "reject"})
                out += _shape_checks(name, column, shape.datatype, onto.properties[prop].scale, shape.pattern,
                                     shape.min, shape.max, shape.values)
        for relation in obj.get("relations") or []:
            rname = term_name(relation["relation"])
            for attribute, column in sorted((relation.get("attributes") or {}).items()):
                item = onto.attribute(rname, attribute)
                out += _shape_checks(name, column, item.datatype, item.scale, None, item.min, item.max, item.values)
    unique = {}
    for item in out:
        # The same check from two sources (required in the contract and in the shape) is written once.
        unique.setdefault(item["id"], item)
    return {"checks": sorted(unique.values(), key=lambda c: c["id"]), "product": product.id}


def _seconds(sla: list, name: str) -> int | None:
    for item in sla or []:
        if item.get("property") == name:
            return int(item["value"]) * SLA_UNITS[item["unit"]]
    return None


def owner_entry(owner: str) -> dict:
    """An owner of a product or a contract, as PUT /v1/owners takes it (api/catalog-api.md, 5.1)."""
    if owner == "platform":
        kind = "platform"
    elif owner.endswith("-team"):
        kind = "agent-team"
    else:
        kind = "data-domain"
    name = owner.replace("-", " ")
    return {"kind": kind, "name": name[:1].upper() + name[1:], "owner": owner}


def catalog_products(sources) -> dict:
    owners = {p.product["owner"] for p in sources.products}
    owners |= {document.get("owner") for document, _ in sources.contracts.values() if document.get("owner")}
    items = []
    for product in sources.products:
        p = product.product
        items.append({
            "contract": jsonable(product.contract), "contract_version": str(product.contract.get("version")),
            "core_graphs": sorted(p.get("core_graphs") or []), "family": p["family"],
            "freshness_target_seconds": int(p["freshness_target_seconds"]), "ingest_mode": p["ingest"]["mode"],
            "lineage_inputs": sorted((p.get("lineage") or {}).get("inputs") or []), "name": product.contract.get("name"),
            "owner": p["owner"], "product": product.id, "public_approved_by": p.get("public_approved_by"),
            "quality_target": str(p["quality_target"]), "records_availability": bool(p["records_availability"]),
            "residency": p["residency"], "synthetic": bool(p["synthetic"]), "wall_rule": p["walls"],
        })
    return {"owners": [owner_entry(o) for o in sorted(owners)], "products": items}


def freshness_problems(product) -> list:
    """freshness_target_seconds equals frequency (batch) or latency (stream) of slaProperties (3.4)."""
    p = product.product
    mode = (p.get("ingest") or {}).get("mode")
    wanted = _seconds(product.contract.get("slaProperties"), "frequency" if mode == "batch" else "latency")
    if wanted is not None and wanted != p.get("freshness_target_seconds"):
        return [("product.yaml", "syntax", f"freshness_target_seconds is {p.get('freshness_target_seconds')}; the "
                                           f"contract's {'frequency' if mode == 'batch' else 'latency'} gives {wanted}")]
    return []
