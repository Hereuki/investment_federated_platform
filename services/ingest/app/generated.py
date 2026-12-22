"""The generated files ingest-batch reads, and the load order (api/ingest.md, A4 and A7)."""

from __future__ import annotations

import json
import pathlib
from dataclasses import dataclass


class PlanError(Exception):
    """The generated files are faulty: exit code 2."""


@dataclass
class Generated:
    plans: dict          # product id -> plan
    checks: dict         # product id -> [check]
    catalog: dict        # products.json
    walls: dict          # this cell's walls: wall id -> {kind, label}
    release: dict
    migrations: str      # folder

    @classmethod
    def load(cls, folder: str, cell: str) -> "Generated":
        root = pathlib.Path(folder)
        try:
            plans = {}
            for path in sorted((root / "ingest").glob("*.plan.json")):
                plan = json.loads(path.read_text(encoding="utf-8"))
                plans[plan["product"]] = plan
            checks = {}
            for path in sorted((root / "checks").glob("*.checks.json")):
                data = json.loads(path.read_text(encoding="utf-8"))
                checks[data["product"]] = data["checks"]
            catalog = json.loads((root / "catalog" / "products.json").read_text(encoding="utf-8"))
            policy = json.loads((root / "policy" / "data.json").read_text(encoding="utf-8"))["ifp"]
            release = json.loads((root / "release.json").read_text(encoding="utf-8"))
        except (OSError, ValueError, KeyError) as exc:
            raise PlanError(f"the generated files cannot be read ({type(exc).__name__})") from None
        walls = {wid: w for wid, w in policy["walls"].items() if w["cell"] == cell}
        return cls(plans, checks, catalog, walls, release, str(root / "db" / "record"))


def entity_tables(plan: dict) -> set:
    return {w["table"] for obj in plan["objects"].values() for w in obj["writes"] if "id" in w}


def needed_tables(writes: list) -> set:
    out = set()
    for w in writes:
        for key in ("resolve", "src_resolve"):
            if w.get(key):
                out.add(w[key]["table"])
        if (w.get("subject") or {}).get("resolve"):
            out.add(w["subject"]["resolve"]["table"])
    return out


def _toposort(names: list, deps: dict, what: str) -> list:
    order, done, active = [], set(), set()

    def visit(name):
        if name in done:
            return
        if name in active:
            raise PlanError(f"the {what} depend on each other in a cycle ({name})")
        active.add(name)
        for dep in sorted(deps.get(name, ())):
            visit(dep)
        active.discard(name)
        done.add(name)
        order.append(name)

    for name in sorted(names):
        visit(name)
    return order


def product_order(plans: dict) -> list:
    writers = {}
    for pid, plan in plans.items():
        for table in entity_tables(plan):
            writers.setdefault(table, set()).add(pid)
    deps = {}
    for pid, plan in plans.items():
        need = set(plan.get("lineage_inputs") or []) & set(plans)
        for obj in plan["objects"].values():
            for table in needed_tables(obj["writes"]):
                need |= writers.get(table, set())
        need.discard(pid)
        deps[pid] = need
    return _toposort(list(plans), deps, "data products")


def object_order(plan: dict) -> list:
    objects = plan["objects"]
    deps = {}
    for name, obj in objects.items():
        need = needed_tables(obj["writes"])
        deps[name] = {other for other, o in objects.items() if other != name and
                      need & {w["table"] for w in o["writes"] if "id" in w}}
    return _toposort(list(objects), deps, "objects of " + plan["product"])
