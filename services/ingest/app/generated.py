"""The generated files ingestion reads (docs/contracts/api/ingest.md, A2 and A4).

    files = load(GENERATED_DIR, cell="eu")

Everything is read and checked once, before anything is loaded. A file that is missing or
does not have the shape of docs/contracts/generated-layout.md (7.2, 7.6, 7.7, 7.9, 7.11) is
a defect of the generated files: GeneratedError, exit code 2, nothing loaded.

What is held:
- plans: generated/ingest/<product>.plan.json, by product id;
- checks: generated/checks/<product>.checks.json, by product id;
- catalog: generated/catalog/products.json (entries by product id, owners) and glossary.json;
- walls: the walls of this cell from generated/policy/data.json (id -> kind, label);
- release: generated/release.json;
- migrations: the folder generated/db/record, checked against its manifest.json.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field

from ifp_common.release import load_release

GENERATED_DIR = "/app/generated"

FAMILIES = ("market", "reference", "alternative", "internal", "derived")
WALL_KINDS = ("mandate", "restricted_list")
STRENGTH = {"none": 0, "constant": 1, "column": 2, "rows": 3}
CHECK_KINDS = ("required", "datatype", "scale", "pattern", "range", "in", "unique", "not_future")
_TABLE = re.compile(r"^(rec|ts)\.[a-z][a-z0-9_]*$")
_PRODUCT = re.compile(r"^[a-z]+\.[a-z][a-z0-9_]*$")
_COLUMN = re.compile(r"^[a-z][a-z0-9_]*$")
_TEMPLATE_PART = re.compile(r"\{([a-z][a-z0-9_]*)\}")


class GeneratedError(Exception):
    """The generated files are faulty. One plain sentence naming the file."""


@dataclass(frozen=True)
class Plan:
    product: str
    contract_version: str
    family: str
    synthetic: bool
    records_availability: bool
    residency: dict
    walls: dict
    lineage_inputs: tuple
    objects: dict  # object name -> {"file", "time", "writes"}
    ingest_mode: str  # batch | stream (from products.json)

    def object_order(self) -> list[str]:
        """Objects so that one that resolves a class table another object writes comes after it
        (A7, "inside one product"); ties by name."""
        writes = {name: class_tables(obj) for name, obj in self.objects.items()}
        needs = {name: {other for other in self.objects if other != name and resolved_tables(obj) & writes[other]}
                 for name, obj in self.objects.items()}
        return topological(needs, f"the objects of {self.product}")


@dataclass
class Generated:
    plans: dict[str, Plan]
    checks: dict[str, list]
    products: dict[str, dict]
    owners: list
    glossary: dict
    walls: dict[str, dict]  # this cell's walls: id -> {"kind", "label"}
    release: dict
    migrations_dir: str
    class_of_table: dict[str, str] = field(default_factory=dict)  # rec.instrument -> Instrument


def _read_json(path: str):
    try:
        with open(path, "rb") as handle:
            return json.loads(handle.read().decode("utf-8"))
    except FileNotFoundError:
        raise GeneratedError(f"The generated file {path} is missing.") from None
    except (UnicodeDecodeError, ValueError):
        raise GeneratedError(f"The generated file {path} is not JSON.") from None


def template_columns(template: str) -> list[str]:
    return _TEMPLATE_PART.findall(template)


def class_tables(obj: dict) -> set[str]:
    """The class tables an object writes (entity writes: those with an "id")."""
    return {write["table"] for write in obj["writes"] if "id" in write}


def resolved_tables(obj: dict) -> set[str]:
    """The class tables an object's rows must point into (resolve, src_resolve, subject.resolve)."""
    found = set()
    for write in obj["writes"]:
        for rule in (write.get("resolve"), write.get("src_resolve"), (write.get("subject") or {}).get("resolve")):
            if rule and rule.get("mode") == "must_exist":
                found.add(rule["table"])
    return found


def topological(needs: dict[str, set], what: str) -> list[str]:
    """Kahn's order, ties by name. A cycle is a defect of the generated files."""
    left = {name: set(deps) for name, deps in needs.items()}
    order: list[str] = []
    while left:
        ready = sorted(name for name, deps in left.items() if not deps - set(order))
        if not ready:
            raise GeneratedError(f"The generated plans have a dependency cycle among {what}: "
                                 + ", ".join(sorted(left)) + ".")
        name = ready[0]
        order.append(name)
        del left[name]
    return order


def load_order(plans: dict[str, Plan]) -> list[str]:
    """Products in dependency order (A7): X after Y if X resolves a class table Y writes, or Y is
    one of X's lineage inputs. Ties by product id."""
    writes = {pid: set().union(*[class_tables(obj) for obj in plan.objects.values()] or [set()])
              for pid, plan in plans.items()}
    needs = {}
    for pid, plan in plans.items():
        wanted = set().union(*[resolved_tables(obj) for obj in plan.objects.values()] or [set()])
        deps = {other for other in plans if other != pid and wanted & writes[other]}
        deps |= {name for name in plan.lineage_inputs if name in plans}
        needs[pid] = deps
    return topological(needs, "the data products")


def dependants(plans: dict[str, Plan], failed: str) -> set[str]:
    """Every product that depends on `failed`, directly or not."""
    order_needs = {}
    writes = {pid: set().union(*[class_tables(obj) for obj in plan.objects.values()] or [set()])
              for pid, plan in plans.items()}
    for pid, plan in plans.items():
        wanted = set().union(*[resolved_tables(obj) for obj in plan.objects.values()] or [set()])
        order_needs[pid] = {o for o in plans if o != pid and wanted & writes[o]} | set(plan.lineage_inputs)
    found: set[str] = set()
    grew = True
    while grew:
        grew = False
        for pid, deps in order_needs.items():
            if pid not in found and (failed in deps or deps & found):
                found.add(pid)
                grew = True
    return found


# ---------------------------------------------------------------- wall rules (generated-layout.md 3.4)


def wall_rule_problem(rule: object) -> str | None:
    """None if `rule` is one of the four forms; else what is wrong. There is no default."""
    if not isinstance(rule, dict) or rule.get("kind") not in STRENGTH:
        return "the wall rule is missing or not one of none, constant, column, rows"
    kind = rule["kind"]
    allowed = {"none": {"kind"}, "constant": {"kind", "walls"}, "column": {"kind", "column", "wall_key"},
               "rows": {"kind", "column"}}[kind]
    if set(rule) != allowed:
        return f"a wall rule of kind {kind} has exactly the keys " + ", ".join(sorted(allowed))
    if kind == "constant" and (not isinstance(rule["walls"], list) or not rule["walls"]
                               or not all(isinstance(w, str) and w for w in rule["walls"])):
        return "a constant wall rule names at least one wall"
    if kind in ("column", "rows") and not (isinstance(rule["column"], str) and _COLUMN.fullmatch(rule["column"])):
        return "a wall rule names its source column"
    if kind == "column" and rule["wall_key"] not in WALL_KINDS:
        return "the wall_key of a column wall rule is mandate or restricted_list"
    return None


def not_weaker(rule: dict, input_rule: dict) -> bool:
    """Rule 1 of generated-layout.md 3.4: may a product with `rule` be derived from an input
    with `input_rule`?"""
    have, need = STRENGTH[rule["kind"]], STRENGTH[input_rule["kind"]]
    if need == 0:
        return True
    if need == 1:
        return (have == 1 and set(rule["walls"]) >= set(input_rule["walls"])) or have in (2, 3)
    if need == 2:
        return (have == 2 and rule["wall_key"] == input_rule["wall_key"]) or have == 3
    return have == 3


# ---------------------------------------------------------------- reading


def _plan(path: str, data: object, ingest_mode: str) -> Plan:
    name = os.path.basename(path)

    def bad(why: str) -> GeneratedError:
        return GeneratedError(f"The ingest plan {name} is faulty: {why}.")

    if not isinstance(data, dict):
        raise bad("it is not an object")
    for key in ("product", "contract_version", "family", "synthetic", "records_availability", "residency",
                "lineage_inputs", "objects"):
        if key not in data:
            raise bad(f"{key} is missing")
    if "walls" not in data:
        raise bad("it has no wall rule (there is no default)")
    problem = wall_rule_problem(data["walls"])
    if problem:
        raise bad(problem)
    product = data["product"]
    if not isinstance(product, str) or not _PRODUCT.fullmatch(product) or name != f"{product}.plan.json":
        raise bad("the product id does not match the file name")
    if data["family"] not in FAMILIES or not product.startswith(data["family"] + "."):
        raise bad("the family is not one of the five, or not the prefix of the product id")
    if not isinstance(data["synthetic"], bool) or not isinstance(data["records_availability"], bool):
        raise bad("synthetic and records_availability are true or false")
    residency = data["residency"]
    if not isinstance(residency, dict) or residency.get("kind") not in ("global", "cell", "column") or (
            residency["kind"] == "column" and not isinstance(residency.get("column"), str)):
        raise bad("the residency rule is not global, cell or column")
    inputs = data["lineage_inputs"]
    if not isinstance(inputs, list) or not all(isinstance(i, str) and _PRODUCT.fullmatch(i) for i in inputs):
        raise bad("lineage_inputs is a list of product ids")
    objects = data["objects"]
    if not isinstance(objects, dict) or not objects:
        raise bad("it has no object")
    for obj_name, obj in objects.items():
        if not isinstance(obj, dict) or not isinstance(obj.get("file"), str) or not isinstance(obj.get("time"), dict):
            raise bad(f"object {obj_name} has no file or no time")
        if not isinstance(obj["time"].get("valid_from"), str):
            raise bad(f"object {obj_name} names no valid_from column")
        writes = obj.get("writes")
        if not isinstance(writes, list) or not writes:
            raise bad(f"object {obj_name} writes nothing")
        for write in writes:
            table = write.get("table") if isinstance(write, dict) else None
            if not isinstance(table, str) or not _TABLE.fullmatch(table):
                raise bad(f"object {obj_name} has a write without a record table")
            if table.startswith("ts."):
                for key in ("series_id", "subject", "kind", "ts", "value"):
                    if key not in write:
                        raise bad(f"a series write of object {obj_name} has no {key}")
            elif "id" not in write and not ("src_id" in write and "dst_id" in write):
                raise bad(f"a write of object {obj_name} into {table} has neither an id nor both ends")
            for rule in (write.get("resolve"), write.get("src_resolve"), (write.get("subject") or {}).get("resolve")):
                if rule is not None and (not isinstance(rule, dict) or rule.get("mode") != "must_exist"
                                         or not isinstance(rule.get("table"), str)):
                    raise bad(f"a resolve rule of object {obj_name} is not must_exist with a table")
    return Plan(product=product, contract_version=data["contract_version"], family=data["family"],
                synthetic=data["synthetic"], records_availability=data["records_availability"],
                residency=residency, walls=data["walls"], lineage_inputs=tuple(inputs), objects=objects,
                ingest_mode=ingest_mode)


def _checks(path: str, product: str) -> list:
    data = _read_json(path)
    if not isinstance(data, dict) or data.get("product") != product or not isinstance(data.get("checks"), list):
        raise GeneratedError(f"The data checks {os.path.basename(path)} are faulty.")
    for check in data["checks"]:
        if (not isinstance(check, dict) or check.get("kind") not in CHECK_KINDS
                or check.get("severity") not in ("reject", "score") or not isinstance(check.get("id"), str)
                or not isinstance(check.get("object"), str)):
            raise GeneratedError(f"The data checks {os.path.basename(path)} hold a check that is not understood.")
    return data["checks"]


def check_migrations(folder: str) -> None:
    """The record migrations agree with their manifest (generated-layout.md 7.2)."""
    manifest = _read_json(os.path.join(folder, "manifest.json"))
    entries = manifest.get("migrations") if isinstance(manifest, dict) else None
    if not isinstance(entries, list):
        raise GeneratedError("generated/db/record/manifest.json has no list of migrations.")
    listed = {}
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("file"), str):
            raise GeneratedError("generated/db/record/manifest.json has an entry without a file.")
        listed[entry["file"]] = entry.get("sha256")
    present = sorted(name for name in os.listdir(folder) if name.endswith(".sql"))
    if sorted(listed) != present:
        raise GeneratedError("The record migrations and generated/db/record/manifest.json do not list the same files.")
    for name in present:
        with open(os.path.join(folder, name), "rb") as handle:
            if hashlib.sha256(handle.read()).hexdigest() != listed[name]:
                raise GeneratedError(f"The record migration {name} differs from its hash in manifest.json.")


def _class_of_table(folder: str) -> dict[str, str]:
    """rec.<snake case> -> class name, from the terms the migrations created (manifest.json)."""
    manifest = _read_json(os.path.join(folder, "manifest.json"))
    out = {}
    for entry in manifest["migrations"]:
        for term in entry.get("creates") or []:
            if isinstance(term, str) and term.startswith("ifp:") and "." not in term and term[4:5].isupper():
                name = term[4:]
                out["rec." + re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()] = name
    return out


def load(root: str = GENERATED_DIR, *, cell: str) -> Generated:
    catalog = _read_json(os.path.join(root, "catalog", "products.json"))
    if not isinstance(catalog, dict) or not isinstance(catalog.get("products"), list) \
            or not isinstance(catalog.get("owners"), list):
        raise GeneratedError("generated/catalog/products.json is faulty.")
    entries = {}
    for entry in catalog["products"]:
        if not isinstance(entry, dict) or not isinstance(entry.get("product"), str):
            raise GeneratedError("generated/catalog/products.json holds an entry without a product id.")
        entries[entry["product"]] = entry
    glossary = _read_json(os.path.join(root, "catalog", "glossary.json"))
    if not isinstance(glossary, dict) or not isinstance(glossary.get("terms"), list):
        raise GeneratedError("generated/catalog/glossary.json is faulty.")

    plans_dir = os.path.join(root, "ingest")
    if not os.path.isdir(plans_dir):
        raise GeneratedError("The folder generated/ingest is missing.")
    plans: dict[str, Plan] = {}
    checks: dict[str, list] = {}
    for name in sorted(os.listdir(plans_dir)):
        if not name.endswith(".plan.json"):
            continue
        product = name[: -len(".plan.json")]
        if product not in entries:
            raise GeneratedError(f"The ingest plan {name} has no entry in generated/catalog/products.json.")
        mode = entries[product].get("ingest_mode", "batch")
        plan = _plan(os.path.join(plans_dir, name), _read_json(os.path.join(plans_dir, name)), mode)
        plans[product] = plan
        checks[product] = _checks(os.path.join(root, "checks", f"{product}.checks.json"), product)
    if not plans:
        raise GeneratedError("The folder generated/ingest holds no plan.")
    for plan in plans.values():
        unknown = [name for name in plan.lineage_inputs if name not in plans]
        if unknown:
            raise GeneratedError(f"The ingest plan of {plan.product} names an unknown lineage input {unknown[0]}.")
    load_order(plans)  # a cycle stops here
    for plan in plans.values():
        plan.object_order()

    policy = _read_json(os.path.join(root, "policy", "data.json"))
    policy = policy.get("ifp", policy) if isinstance(policy, dict) else None
    if not isinstance(policy, dict) or not isinstance(policy.get("walls"), dict):
        raise GeneratedError("generated/policy/data.json has no walls.")
    walls = {}
    for wall_id, wall in policy["walls"].items():
        if not isinstance(wall, dict) or wall.get("kind") not in WALL_KINDS or not isinstance(wall.get("label"), str):
            raise GeneratedError(f"generated/policy/data.json: the wall {wall_id} is faulty.")
        if wall.get("cell") == cell:
            walls[wall_id] = {"kind": wall["kind"], "label": wall["label"]}

    try:
        release = load_release(os.path.join(root, "release.json"))
    except (OSError, ValueError) as exc:
        raise GeneratedError(f"generated/release.json is faulty ({type(exc).__name__}).") from None

    migrations_dir = os.path.join(root, "db", "record")
    if not os.path.isdir(migrations_dir):
        raise GeneratedError("The folder generated/db/record is missing.")
    check_migrations(migrations_dir)
    return Generated(plans=plans, checks=checks, products=entries, owners=catalog["owners"], glossary=glossary,
                     walls=walls, release=release, migrations_dir=migrations_dir,
                     class_of_table=_class_of_table(migrations_dir))
