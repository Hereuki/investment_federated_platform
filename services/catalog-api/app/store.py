"""The tables of catalog-api (schema cat, data-model.md 5.2), as catalog_app.

Every method is one transaction. The rules that need no database are in app.rules; a method
that must decide inside its transaction (a registration, a lineage event) is given the rule.

The unit tests use a stand-in with the same methods (tests/memstore.py); the database tests
(l2/) run the routes against this class and a real PostgreSQL.
"""

from __future__ import annotations

import datetime
from collections.abc import Callable

from psycopg.types.json import Jsonb

from app import rules
from app.db import Database

PRODUCT_COLUMNS = (
    "p.product_id, p.family, p.name, p.owner, p.contract_version, p.residency, p.synthetic, "
    "p.records_availability, p.wall_rule, p.walls, p.core_graphs, p.lineage_inputs, p.public_approved_by, "
    "p.registered_at, o.name AS owner_name, f.target_seconds AS freshness_target_seconds, f.last_loaded_at, "
    "f.last_known_at, q.measured_at AS q_measured_at, q.batch_id AS q_batch_id, q.score AS q_score, "
    "q.target AS q_target, q.checks_passed AS q_checks_passed, q.checks_failed AS q_checks_failed"
)
PRODUCTS_FROM = (
    " FROM cat.data_product p JOIN cat.owner o ON o.owner = p.owner "
    "JOIN cat.freshness f ON f.product_id = p.product_id "
    "LEFT JOIN LATERAL (SELECT * FROM cat.quality_score s WHERE s.product_id = p.product_id "
    "ORDER BY s.measured_at DESC LIMIT 1) q ON true"
)
EVENT_COLUMNS = "event_id, event_time, event_type, job_name, run_id, inputs, outputs, walls"


def _product(row: dict) -> dict:
    """A product row with its newest score folded into newest_quality."""
    out = {name: value for name, value in row.items() if not name.startswith("q_")}
    out["newest_quality"] = None if row["q_measured_at"] is None else {
        "measured_at": row["q_measured_at"], "batch_id": row["q_batch_id"], "score": row["q_score"],
        "target": row["q_target"], "checks_passed": row["q_checks_passed"], "checks_failed": row["q_checks_failed"],
    }
    return out


class PgStore:
    def __init__(self, db: Database):
        self.db = db

    async def ping(self) -> bool:
        return await self.db.ping()

    async def close(self) -> None:
        await self.db.close()

    # ---- 5.1

    async def replace_owners(self, owners: list[dict]) -> str | int:
        """Replace the owner list. 'owner_in_use' if an owner still named by a product would go."""
        names = [owner["owner"] for owner in owners]
        async with self.db.transaction() as conn:
            await conn.execute("LOCK TABLE cat.owner IN SHARE ROW EXCLUSIVE MODE")
            in_use = await (await conn.execute(
                "SELECT 1 FROM cat.data_product WHERE NOT (owner = ANY (%s::text[])) LIMIT 1", (names,))).fetchone()
            if in_use is not None:
                return "owner_in_use"
            await conn.execute("DELETE FROM cat.owner WHERE NOT (owner = ANY (%s::text[]))", (names,))
            for owner in owners:
                await conn.execute(
                    "INSERT INTO cat.owner (owner, name, kind) VALUES (%s, %s, %s) "
                    "ON CONFLICT (owner) DO UPDATE SET name = EXCLUDED.name, kind = EXCLUDED.kind",
                    (owner["owner"], owner["name"], owner["kind"]))
        return len(owners)

    async def replace_glossary(self, terms: list[dict]) -> int:
        async with self.db.transaction() as conn:
            await conn.execute("LOCK TABLE cat.glossary_term IN SHARE ROW EXCLUSIVE MODE")
            await conn.execute("DELETE FROM cat.glossary_term")
            async with conn.cursor() as cursor:
                await cursor.executemany(
                    "INSERT INTO cat.glossary_term (term, kind, label, other_names, definition, domain, fibo_iri, "
                    "describes_person) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                    [(t["term"], t["kind"], t["label"], t["other_names"], t["definition"], t["domain"], t["fibo_iri"],
                      t["describes_person"]) for t in terms])
        return len(terms)

    async def owners(self) -> list[dict]:
        async with self.db.transaction(read_only=True) as conn:
            return await (await conn.execute("SELECT owner, name, kind FROM cat.owner ORDER BY owner")).fetchall()

    async def glossary(self) -> list[dict]:
        async with self.db.transaction(read_only=True) as conn:
            return await (await conn.execute(
                "SELECT term, kind, label, other_names, definition, domain, fibo_iri, describes_person "
                "FROM cat.glossary_term ORDER BY term")).fetchall()

    # ---- 5.2

    async def products(self, only: str | None = None, *, with_contract: bool = False) -> dict[str, dict]:
        """Every product (or the one named), with owner name, freshness and newest score."""
        columns = PRODUCT_COLUMNS + (", p.contract" if with_contract else "")
        where, params = ("", ()) if only is None else (" WHERE p.product_id = %s", (only,))
        async with self.db.transaction(read_only=True) as conn:
            rows = await (await conn.execute(
                "SELECT " + columns + PRODUCTS_FROM + where + " ORDER BY p.product_id", params)).fetchall()
        return {row["product_id"]: _product(row) for row in rows}

    async def register(self, product: dict, check: Callable[..., None]) -> tuple[dict, bool]:
        """Register or update one product in one transaction. `check(owner_known=, input_rules=)`
        raises the refusal; nothing is written then. Returns (the stored product, created)."""
        pid = product["product_id"]
        async with self.db.transaction() as conn:
            # One registration of a product at a time; a second one waits and then sees the first.
            await conn.execute("SELECT pg_advisory_xact_lock(7803, hashtext(%s))", (pid,))
            owner_known = await (await conn.execute(
                "SELECT 1 FROM cat.owner WHERE owner = %s FOR KEY SHARE", (product["owner"],))).fetchone() is not None
            rows = await (await conn.execute(
                "SELECT product_id, wall_rule FROM cat.data_product WHERE product_id = ANY (%s::text[])",
                (product["lineage_inputs"],))).fetchall()
            check(owner_known=owner_known, input_rules={row["product_id"]: row["wall_rule"] for row in rows})
            stored = await (await conn.execute(
                "SELECT p.*, f.target_seconds AS freshness_target_seconds FROM cat.data_product p "
                "JOIN cat.freshness f ON f.product_id = p.product_id WHERE p.product_id = %s", (pid,))).fetchone()
            created = stored is None
            if created or not rules.same_registration(stored, product):
                values = (
                    pid, product["family"], product["name"], product["owner"], Jsonb(product["contract"]),
                    product["contract_version"], product["residency"], product["synthetic"],
                    product["records_availability"], Jsonb(product["wall_rule"]), product["walls"],
                    product["core_graphs"], product["lineage_inputs"], product["public_approved_by"],
                    datetime.datetime.now(datetime.timezone.utc),
                )
                await conn.execute(
                    "INSERT INTO cat.data_product (product_id, family, name, owner, contract, contract_version, "
                    "residency, synthetic, records_availability, wall_rule, walls, core_graphs, lineage_inputs, "
                    "public_approved_by, registered_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
                    "%s, %s) ON CONFLICT (product_id) DO UPDATE SET family = EXCLUDED.family, name = EXCLUDED.name, "
                    "owner = EXCLUDED.owner, contract = EXCLUDED.contract, "
                    "contract_version = EXCLUDED.contract_version, residency = EXCLUDED.residency, "
                    "synthetic = EXCLUDED.synthetic, records_availability = EXCLUDED.records_availability, "
                    "wall_rule = EXCLUDED.wall_rule, walls = EXCLUDED.walls, core_graphs = EXCLUDED.core_graphs, "
                    "lineage_inputs = EXCLUDED.lineage_inputs, public_approved_by = EXCLUDED.public_approved_by",
                    values)
                await conn.execute(
                    "INSERT INTO cat.freshness (product_id, target_seconds) VALUES (%s, %s) "
                    "ON CONFLICT (product_id) DO UPDATE SET target_seconds = EXCLUDED.target_seconds",
                    (pid, product["freshness_target_seconds"]))
            row = await (await conn.execute(
                "SELECT " + PRODUCT_COLUMNS + PRODUCTS_FROM + " WHERE p.product_id = %s", (pid,))).fetchone()
        return _product(row), created

    # ---- 5.3

    async def record_event(self, event: dict, cell: str) -> bool:
        """Store a lineage event with its walls. False if the same event id is stored already.
        422 dataset_unknown (from rules.event_walls) if it names a product not registered."""
        named = sorted(rules.products_named(event, cell))
        async with self.db.transaction() as conn:
            rows = await (await conn.execute(
                "SELECT product_id, walls FROM cat.data_product WHERE product_id = ANY (%s::text[])",
                (named,))).fetchall()
            walls = rules.event_walls(event, {row["product_id"]: row["walls"] for row in rows}, cell)
            cursor = await conn.execute(
                "INSERT INTO cat.lineage_event (event_id, event_time, event_type, job_name, run_id, inputs, outputs, "
                "walls, document) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (event_id) DO NOTHING",
                (event["event_id"], event["event_time"], event["event_type"], event["job_name"], event["run_id"],
                 Jsonb(event["inputs"]), Jsonb(event["outputs"]), walls, Jsonb(event["document"])))
            return cursor.rowcount == 1

    async def events(self, *, walls: list[str], all_walls: bool, product_id: str | None = None,
                     job_name: str | None = None, run_id: str | None = None,
                     time_from: datetime.datetime | None = None, time_to: datetime.datetime | None = None,
                     after: tuple[datetime.datetime, str] | None = None, limit: int = 50) -> list[dict]:
        """Lineage events newest first, filtered by the wall rule in SQL (walls <@ scope)."""
        where = ["(%(all)s OR walls <@ %(walls)s::text[])"]
        params: dict = {"all": all_walls, "walls": walls, "limit": limit}
        if product_id is not None:
            where.append("(inputs @> %(named)s OR outputs @> %(named)s)")
            params["named"] = Jsonb(["product:" + product_id])
        if job_name is not None:
            where.append("job_name = %(job)s")
            params["job"] = job_name
        if run_id is not None:
            where.append("run_id = %(run)s")
            params["run"] = run_id
        if time_from is not None:
            where.append("event_time >= %(from)s")
            params["from"] = time_from
        if time_to is not None:
            where.append("event_time <= %(to)s")
            params["to"] = time_to
        if after is not None:
            where.append("(event_time, event_id) < (%(after_time)s, %(after_id)s)")
            params["after_time"], params["after_id"] = after
        async with self.db.transaction(read_only=True) as conn:
            return await (await conn.execute(
                "SELECT " + EVENT_COLUMNS + " FROM cat.lineage_event WHERE " + " AND ".join(where)
                + " ORDER BY event_time DESC, event_id DESC LIMIT %(limit)s", params)).fetchall()

    async def newest_build_events(self) -> list[dict]:
        """5.8: the newest COMPLETE lineage event of every build."""
        async with self.db.transaction(read_only=True) as conn:
            return await (await conn.execute(
                "SELECT DISTINCT ON (job_name) " + EVENT_COLUMNS + " FROM cat.lineage_event "
                "WHERE event_type = 'COMPLETE' AND starts_with(job_name, 'build.') "
                "ORDER BY job_name, event_time DESC, event_id DESC")).fetchall()

    # ---- 5.4, 5.5

    async def add_quality(self, product_id: str, score: dict) -> dict | str:
        """The stored score, or 'not_found' / 'already_recorded'."""
        async with self.db.transaction() as conn:
            known = await (await conn.execute(
                "SELECT 1 FROM cat.data_product WHERE product_id = %s", (product_id,))).fetchone()
            if known is None:
                return "not_found"
            row = await (await conn.execute(
                "INSERT INTO cat.quality_score (product_id, measured_at, batch_id, score, checks_passed, "
                "checks_failed, target) VALUES (%s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (product_id, measured_at) DO NOTHING RETURNING *",
                (product_id, score["measured_at"], score["batch_id"], score["score"], score["checks_passed"],
                 score["checks_failed"], score["target"]))).fetchone()
        return "already_recorded" if row is None else row

    async def set_freshness(self, product_id: str, loaded: datetime.datetime,
                            known: datetime.datetime) -> dict | None:
        """Record a load; a time earlier than the stored one is ignored. None if unknown."""
        async with self.db.transaction() as conn:
            return await (await conn.execute(
                "UPDATE cat.freshness SET last_loaded_at = GREATEST(last_loaded_at, %s), "
                "last_known_at = GREATEST(last_known_at, %s) WHERE product_id = %s "
                "RETURNING product_id, target_seconds, last_loaded_at, last_known_at",
                (loaded, known, product_id))).fetchone()
