"""Data products: ingest plans (7.6), data checks (7.7), catalog products list (7.11)."""

from __future__ import annotations

from .model import CompileError, Ontology, Product, local, snake

STRENGTH = {"none": 0, "constant": 1, "column": 2, "rows": 3}


def _resolve(end: dict) -> dict | None:
    if end.get("resolve") == "must_exist":
        return {"table": f"rec.{snake(local(end['class']))}", "mode": "must_exist"}
    return None


def check_wall_rules(products: list) -> None:
    by_id = {p.id: p for p in products}
    for p in products:
        rule = p.product["walls"]
        for ident in (p.product.get("lineage") or {}).get("inputs") or []:
            if ident not in by_id:
                raise CompileError(f"{p.folder}/product.yaml", "unknown_term", f"lineage input {ident} is unknown")
            other = by_id[ident].product["walls"]
            mine, theirs = STRENGTH[rule["kind"]], STRENGTH[other["kind"]]
            ok = (theirs == 0 or
                  (theirs == 1 and (mine in (2, 3) or (mine == 1 and set(other["walls"]) <= set(rule["walls"])))) or
                  (theirs == 2 and (mine == 3 or (mine == 2 and rule.get("wall_key") == other.get("wall_key")))) or
                  (theirs == 3 and mine == 3))
            if not ok:
                raise CompileError(f"{p.folder}/product.yaml", "weaker_wall_rule",
                                   f"{p.id} is weaker than its input {ident}")
        if p.product["family"] == "internal" and rule["kind"] == "none" and not p.product.get("public_approved_by"):
            raise CompileError(f"{p.folder}/product.yaml", "missing_public_approval",
                               f"{p.id} is internal, behind no wall, and has no public_approved_by")


def ingest_plan(onto: Ontology, p: Product) -> dict:
    objects = {}
    schema = {s["name"]: s for s in p.contract["schema"]}
    for name, obj in sorted((p.mapping.get("objects") or {}).items()):
        if name not in schema:
            raise CompileError(f"{p.folder}/mapping.yaml", "unknown_term", f"object {name} is not in the contract")
        writes = []
        for ent in obj.get("entities") or []:
            cls = local(ent["class"])
            if cls not in onto.classes:
                raise CompileError(f"{p.folder}/mapping.yaml", "unknown_term", f"ifp:{cls} is not a class")
            known = {sp.name for sp in onto.class_props(cls)}
            for prop in ent.get("properties") or {}:
                if prop not in known:
                    raise CompileError(f"{p.folder}/mapping.yaml", "unknown_term",
                                       f"ifp:{prop} is not a property of ifp:{cls}")
            writes.append({"table": f"rec.{snake(cls)}", "id": ent["id"],
                           "columns": {snake(k): v for k, v in sorted((ent.get("properties") or {}).items())}})
        for rel in obj.get("relations") or []:
            name_r = local(rel["relation"])
            if name_r not in onto.relations:
                raise CompileError(f"{p.folder}/mapping.yaml", "unknown_term", f"ifp:{name_r} is not a relation")
            write = {"table": f"rec.rel_{snake(name_r)}", "src_id": rel["from"]["id"], "dst_id": rel["to"]["id"]}
            if _resolve(rel["to"]):
                write["resolve"] = _resolve(rel["to"])
            if _resolve(rel["from"]):
                write["src_resolve"] = _resolve(rel["from"])
            if rel.get("attributes"):
                write["columns"] = {snake(k): v for k, v in sorted(rel["attributes"].items())}
            writes.append(write)
        for s in obj.get("series") or []:
            subject = {"class": s["subject"]["class"], "table": f"rec.{snake(local(s['subject']['class']))}",
                       "id": s["subject"]["id"]}
            if _resolve(s["subject"]):
                subject["resolve"] = _resolve(s["subject"])
            write = {"table": "ts.tick" if s["kind"] in ("trade_price", "mandate_mark") else "ts.series_value",
                     "series_id": s["series_id"], "subject": subject, "kind": s["kind"], "ts": s["ts"],
                     "value": s["value"], "unit": s.get("unit")}
            if s.get("when"):
                write["when"] = s["when"]
            writes.append(write)
        time = obj.get("time") or {}
        objects[name] = {"file": schema[name].get("physicalName", f"{name}.jsonl"),
                         "time": {"valid_from": time.get("valid_from"), "valid_to": time.get("valid_to"),
                                  "known_at": time.get("known_at")},
                         "writes": writes}
    pr = p.product
    return {"product": p.id, "contract_version": str(p.contract["version"]), "family": pr["family"],
            "synthetic": bool(pr["synthetic"]), "records_availability": bool(pr["records_availability"]),
            "residency": pr["residency"], "walls": pr["walls"],
            "lineage_inputs": sorted((pr.get("lineage") or {}).get("inputs") or []), "objects": objects}


def _shape_checks(obj: str, column: str, datatype: str, scale, pattern=None, lo=None, hi=None, values=None) -> list:
    out = [{"id": f"{obj}.{column}.type", "object": obj, "kind": "datatype", "column": column,
            "datatype": f"xsd:{datatype}", "severity": "reject"}]
    if datatype == "decimal" and scale is not None:
        out.append({"id": f"{obj}.{column}.scale", "object": obj, "kind": "scale", "column": column,
                    "scale": scale, "severity": "reject"})
    if pattern:
        out.append({"id": f"{obj}.{column}.pattern", "object": obj, "kind": "pattern", "column": column,
                    "pattern": pattern, "severity": "reject"})
    if lo is not None or hi is not None:
        item = {"id": f"{obj}.{column}.range", "object": obj, "kind": "range", "column": column, "severity": "reject"}
        if lo is not None:
            item["min"] = lo
        if hi is not None:
            item["max"] = hi
        out.append(item)
    if values:
        out.append({"id": f"{obj}.{column}.in", "object": obj, "kind": "in", "column": column,
                    "values": values, "severity": "reject"})
    return out


def checks(onto: Ontology, p: Product) -> dict:
    out = []
    schema = {s["name"]: s for s in p.contract["schema"]}
    for name, obj in sorted((p.mapping.get("objects") or {}).items()):
        props = schema[name].get("properties") or []
        for col in props:
            if col.get("required"):
                out.append({"id": f"{name}.{col['name']}.required", "object": name, "kind": "required",
                            "column": col["name"], "severity": "reject"})
            for rule in col.get("quality") or []:
                if rule.get("type") == "custom" and rule.get("engine") == "ifp":
                    out.append({"id": f"{name}.{col['name']}.{rule['implementation']}", "object": name,
                                "kind": rule["implementation"], "column": col["name"],
                                "severity": rule.get("severity", "reject")})
        keys = [c["name"] for c in sorted((c for c in props if c.get("primaryKey")),
                                          key=lambda c: c.get("primaryKeyPosition", 0))]
        if keys:
            out.append({"id": f"{name}.primary_key.unique", "object": name, "kind": "unique", "columns": keys,
                        "severity": "reject"})
        for ent in obj.get("entities") or []:
            shape = {sp.name: sp for sp in onto.class_props(local(ent["class"]))}
            for prop, column in sorted((ent.get("properties") or {}).items()):
                sp = shape[prop]
                if sp.required:
                    out.append({"id": f"{name}.{column}.required", "object": name, "kind": "required",
                                "column": column, "severity": "reject"})
                out += _shape_checks(name, column, sp.datatype, onto.properties[prop].scale, sp.pattern,
                                     sp.min, sp.max, sp.values)
        for rel in obj.get("relations") or []:
            attrs = {a.name: a for a in onto.relations[local(rel["relation"])].attributes}
            for attr, column in sorted((rel.get("attributes") or {}).items()):
                a = attrs[attr]
                out += _shape_checks(name, column, a.datatype, a.scale, None, a.min, a.max, a.values)
    unique = {}
    for item in out:
        unique.setdefault(item["id"], item)
    return {"product": p.id, "checks": sorted(unique.values(), key=lambda c: c["id"])}


def _seconds(sla: list, name: str) -> int | None:
    for item in sla or []:
        if item.get("property") == name:
            factor = {"s": 1, "m": 60, "h": 3600, "d": 86400}[item["unit"]]
            return int(item["value"]) * factor
    return None


def catalog_products(products: list) -> dict:
    owners = sorted({p.product["owner"] for p in products})
    items = []
    for p in products:
        pr = p.product
        items.append({
            "product": p.id, "family": pr["family"], "name": p.contract.get("name"), "owner": pr["owner"],
            "contract_version": str(p.contract["version"]), "contract": p.contract,
            "residency": pr["residency"], "synthetic": bool(pr["synthetic"]),
            "records_availability": bool(pr["records_availability"]), "wall_rule": pr["walls"],
            "core_graphs": sorted(pr.get("core_graphs") or []),
            "lineage_inputs": sorted((pr.get("lineage") or {}).get("inputs") or []),
            "public_approved_by": pr.get("public_approved_by"),
            "freshness_target_seconds": int(pr["freshness_target_seconds"]),
            "quality_target": str(pr["quality_target"]), "ingest_mode": pr["ingest"]["mode"]})
    return {"owners": [{"kind": "data-domain", "name": o, "owner": o} for o in owners], "products": items}
