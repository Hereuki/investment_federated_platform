"""A stand-in for app.store.PgStore in the unit tests: the same methods, the tables as Python
lists. It keeps the rules the tables keep (a known owner, one row per key, scores and events
never changed) and uses the rules of app.rules where PgStore does, so the routes behave alike.

The database tests (l2/) run the same routes against PgStore and a real PostgreSQL.
"""

from __future__ import annotations

import copy

from ifp_common import clock
from ifp_common.errors import IfpError
from ifp_common.walls import visible

from app import rules


class MemoryStore:
    def __init__(self):
        self.owner_rows: dict[str, dict] = {}
        self.term_rows: dict[str, dict] = {}
        self.product_rows: dict[str, dict] = {}
        self.fresh_rows: dict[str, dict] = {}
        self.score_rows: list[dict] = []
        self.event_rows: dict[str, dict] = {}
        self.up = True
        self.calls: list[str] = []
        self.closed = False

    def _available(self, name: str) -> None:
        self.calls.append(name)
        if not self.up:
            raise IfpError(503, "catalog_api_unavailable", "The catalog cannot be used at the moment. Try again later.")

    async def ping(self) -> bool:
        return self.up

    async def close(self) -> None:
        self.closed = True

    # ---- 5.1

    async def replace_owners(self, owners):
        self._available("replace_owners")
        names = {owner["owner"] for owner in owners}
        if any(product["owner"] not in names for product in self.product_rows.values()):
            return "owner_in_use"
        self.owner_rows = {owner["owner"]: dict(owner) for owner in owners}
        return len(owners)

    async def replace_glossary(self, terms):
        self._available("replace_glossary")
        self.term_rows = {term["term"]: copy.deepcopy(term) for term in terms}
        return len(terms)

    async def owners(self):
        self._available("owners")
        return [dict(self.owner_rows[name]) for name in sorted(self.owner_rows)]

    async def glossary(self):
        self._available("glossary")
        return [copy.deepcopy(self.term_rows[name]) for name in sorted(self.term_rows)]

    # ---- 5.2

    def _joined(self, pid: str, with_contract: bool) -> dict:
        product = copy.deepcopy(self.product_rows[pid])
        if not with_contract:
            product.pop("contract")
        fresh = self.fresh_rows[pid]
        product["owner_name"] = self.owner_rows[product["owner"]]["name"]
        product["freshness_target_seconds"] = fresh["target_seconds"]
        product["last_loaded_at"] = fresh["last_loaded_at"]
        product["last_known_at"] = fresh["last_known_at"]
        scores = sorted((row for row in self.score_rows if row["product_id"] == pid), key=lambda row: row["measured_at"])
        product["newest_quality"] = None if not scores else {
            name: scores[-1][name] for name in ("measured_at", "batch_id", "score", "target", "checks_passed",
                                                "checks_failed")}
        return product

    async def products(self, only=None, *, with_contract=False):
        self._available("products")
        names = sorted(self.product_rows) if only is None else [only] if only in self.product_rows else []
        return {pid: self._joined(pid, with_contract) for pid in names}

    async def register(self, product, check):
        self._available("register")
        check(owner_known=product["owner"] in self.owner_rows,
              input_rules={name: copy.deepcopy(self.product_rows[name]["wall_rule"])
                           for name in product["lineage_inputs"] if name in self.product_rows})
        pid = product["product_id"]
        stored = self.product_rows.get(pid)
        created = stored is None
        if created or not rules.same_registration(
                {**stored, "freshness_target_seconds": self.fresh_rows[pid]["target_seconds"]}, product):
            row = {name: copy.deepcopy(value) for name, value in product.items() if name != "freshness_target_seconds"}
            row["registered_at"] = clock.now() if created else stored["registered_at"]
            self.product_rows[pid] = row
            fresh = self.fresh_rows.setdefault(pid, {"product_id": pid, "last_loaded_at": None, "last_known_at": None})
            fresh["target_seconds"] = product["freshness_target_seconds"]
        return self._joined(pid, False), created

    # ---- 5.3

    async def record_event(self, event, cell):
        self._available("record_event")
        walls = rules.event_walls(event, {pid: row["walls"] for pid, row in self.product_rows.items()}, cell)
        if event["event_id"] in self.event_rows:
            return False
        self.event_rows[event["event_id"]] = {
            "event_id": event["event_id"], "event_time": event["event_time"], "event_type": event["event_type"],
            "job_name": event["job_name"], "run_id": event["run_id"], "inputs": list(event["inputs"]),
            "outputs": list(event["outputs"]), "walls": walls, "document": copy.deepcopy(event["document"]),
        }
        return True

    async def events(self, *, walls, all_walls, product_id=None, job_name=None, run_id=None, time_from=None,
                     time_to=None, after=None, limit=50):
        self._available("events")
        rows = sorted(self.event_rows.values(), key=lambda row: (row["event_time"], row["event_id"]), reverse=True)
        out = []
        for row in rows:
            if not visible(row["walls"], walls, all_walls=all_walls):
                continue
            named = "product:" + product_id if product_id is not None else None
            if named is not None and named not in row["inputs"] and named not in row["outputs"]:
                continue
            if job_name is not None and row["job_name"] != job_name:
                continue
            if run_id is not None and row["run_id"] != run_id:
                continue
            if time_from is not None and row["event_time"] < time_from:
                continue
            if time_to is not None and row["event_time"] > time_to:
                continue
            if after is not None and (row["event_time"], row["event_id"]) >= after:
                continue
            out.append({name: copy.deepcopy(value) for name, value in row.items() if name != "document"})
        return out[:limit]

    async def newest_build_events(self):
        self._available("newest_build_events")
        newest: dict[str, dict] = {}
        for row in self.event_rows.values():
            if row["event_type"] != "COMPLETE" or not row["job_name"].startswith("build."):
                continue
            held = newest.get(row["job_name"])
            if held is None or (row["event_time"], row["event_id"]) > (held["event_time"], held["event_id"]):
                newest[row["job_name"]] = row
        return [copy.deepcopy(row) for _, row in sorted(newest.items())]

    # ---- 5.4, 5.5

    async def add_quality(self, product_id, score):
        self._available("add_quality")
        if product_id not in self.product_rows:
            return "not_found"
        if any(row["product_id"] == product_id and row["measured_at"] == score["measured_at"]
               for row in self.score_rows):
            return "already_recorded"
        row = {"product_id": product_id, **score}
        self.score_rows.append(row)
        return dict(row)

    async def set_freshness(self, product_id, loaded, known):
        self._available("set_freshness")
        fresh = self.fresh_rows.get(product_id)
        if fresh is None:
            return None
        fresh["last_loaded_at"] = loaded if fresh["last_loaded_at"] is None else max(fresh["last_loaded_at"], loaded)
        fresh["last_known_at"] = known if fresh["last_known_at"] is None else max(fresh["last_known_at"], known)
        return dict(fresh)
