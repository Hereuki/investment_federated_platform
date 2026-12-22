"""One batch: one landing file through the row pipeline into record-db (api/ingest.md, A8, A9)."""

from __future__ import annotations

import datetime as dt
import hashlib
from collections import Counter
from dataclasses import dataclass, field

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from app import rows
from app.rows import Reject

STRENGTH = {"none": 0, "constant": 1, "column": 2, "rows": 3}


class BatchDefect(Exception):
    """Not a row problem: the batch fails (unknown_source, append_only, a lost connection)."""


@dataclass
class BatchResult:
    batch_id: str
    status: str
    rows_read: int = 0
    rows_accepted: int = 0
    rows_rejected: int = 0
    rows_duplicate: int = 0
    rejects: Counter = field(default_factory=Counter)
    score_passed: int = 0
    last_known_at: dt.datetime | None = None

    def quality(self) -> str | None:
        if not self.rows_accepted:
            return None
        return f"{self.score_passed / self.rows_accepted:.3f}"


def file_sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 16), b""):
            digest.update(block)
    return digest.hexdigest()


def product_check(plan: dict, plans: dict, catalog_entry: dict | None) -> tuple | None:
    """A6: (reason, detail) when the product may not be loaded, else None."""
    rule = plan["walls"]
    for ident in plan.get("lineage_inputs") or []:
        other = (plans.get(ident) or {}).get("walls")
        if other is None:
            continue
        mine, theirs = STRENGTH[rule["kind"]], STRENGTH[other["kind"]]
        ok = (theirs == 0 or
              (theirs == 1 and (mine in (2, 3) or (mine == 1 and set(other["walls"]) <= set(rule["walls"])))) or
              (theirs == 2 and (mine == 3 or (mine == 2 and rule.get("wall_key") == other.get("wall_key")))) or
              (theirs == 3 and mine == 3))
        if not ok:
            return "weaker_wall_rule", ident
    if plan["family"] == "internal" and rule["kind"] == "none" and not (catalog_entry or {}).get("public_approved_by"):
        return "missing_wall_tag", "public_approved_by"
    return None


def _ident(table: str) -> sql.Composed:
    schema, name = table.split(".", 1)
    return sql.Identifier(schema, name)


class Loader:
    """Holds the writer's connection and what this run knows about the record tables."""

    def __init__(self, conn: psycopg.Connection, cell_walls: dict, region: str):
        self.conn = conn
        self.cell_walls = {wid: w["kind"] for wid, w in cell_walls.items()}
        self.region = region
        self.known: dict = {}

    def _known(self, table: str) -> set:
        if table not in self.known:
            with self.conn.cursor() as cur:
                cur.execute(sql.SQL("SELECT DISTINCT id FROM {} WHERE NOT retracted").format(_ident(table)))
                self.known[table] = {r[0] for r in cur.fetchall()}
        return self.known[table]

    def already_loaded(self, product: str, name: str, sha: str) -> bool:
        with self.conn.cursor() as cur:
            cur.execute("SELECT 1 FROM ctl.ingest_batch WHERE product_id = %s AND landing_file = %s "
                        "AND file_sha256 = %s AND status = 'done' LIMIT 1", (product, name, sha))
            found = cur.fetchone() is not None
        self.conn.commit()
        return found

    def open_batch(self, batch_id: str, product: str, name: str, sha: str, started: dt.datetime,
                   status: str = "running") -> None:
        with self.conn.transaction(), self.conn.cursor() as cur:
            cur.execute("INSERT INTO ctl.ingest_batch (batch_id, product_id, landing_file, file_sha256, started_at, "
                        "status) VALUES (%s, %s, %s, %s, %s, %s)", (batch_id, product, name, sha, started, status))

    def fail_batch(self, batch_id: str) -> None:
        self.known.clear()
        try:
            self.conn.rollback()
        except psycopg.Error:
            pass
        with self.conn.transaction(), self.conn.cursor() as cur:
            cur.execute("UPDATE ctl.ingest_batch SET status = 'failed', finished_at = now() WHERE batch_id = %s",
                        (batch_id,))

    # ------------------------------------------------------------------ one line

    def _statements(self, plan: dict, obj: dict, row: dict, tags: tuple, batch_id: str) -> tuple:
        """The inserts of one line, after the resolution stage. Returns (statements, written ids)."""
        walls, residency, valid_from, valid_to, known_at = tags
        product = plan["product"]
        own = {}
        for w in obj["writes"]:
            if "id" in w:
                ident = rows.expand(w["id"], row)
                if ident is None:
                    raise Reject("shape_violation", f"{w['table']}.id")
                own.setdefault(w["table"], set()).add(ident)

        def exists(rule, ident):
            table = rule["table"]
            if ident in own.get(table, ()) or ident in self._known(table):
                return
            raise Reject("unresolved_entity", table)

        statements = []
        series_done = False
        for w in obj["writes"]:
            table = w["table"]
            if "id" in w:
                cols = {"id": rows.expand(w["id"], row)}
                cols.update({c: _value(row.get(src)) for c, src in w["columns"].items()})
            elif "src_id" in w:
                src, dst = rows.expand(w["src_id"], row), rows.expand(w["dst_id"], row)
                if src is None or dst is None:
                    continue  # a link with an empty end is not written (generated-layout.md, 3.3)
                if w.get("src_resolve"):
                    exists(w["src_resolve"], src)
                if w.get("resolve"):
                    exists(w["resolve"], dst)
                cols = {"src_id": src, "dst_id": dst}
                cols.update({c: _value(row.get(s)) for c, s in (w.get("columns") or {}).items()})
            else:
                if series_done:
                    continue
                when = w.get("when")
                if when and row.get(when["column"]) != when["equals"]:
                    continue
                series_done = True
                subject = w["subject"]
                sid = rows.expand(subject["id"], row)
                if sid is None:
                    raise Reject("shape_violation", "series.subject")
                if subject.get("resolve"):
                    exists(subject["resolve"], sid)
                value = row.get(w["value"])
                statements.append((table, {
                    "series_id": rows.expand(w["series_id"], row), "subject_class": subject["class"].split(":")[-1],
                    "subject_id": sid, "kind": w["kind"], "ts": rows.series_ts(row.get(w["ts"])),
                    "value": str(value) if value is not None else None, "unit": rows.expand(w.get("unit"), row),
                    "walls": walls, "residency": residency, "known_at": known_at, "source": product,
                    "batch_id": batch_id}))
                continue
            cols.update({"walls": walls, "residency": residency, "valid_from": valid_from, "valid_to": valid_to,
                         "known_at": known_at, "source": product, "batch_id": batch_id})
            statements.append((table, cols))
        return statements, own

    def _insert(self, cur, table: str, cols: dict) -> None:
        names = list(cols)
        values = [sql.SQL("%s::text[]") if n == "walls" else sql.Placeholder() for n in names]
        cur.execute(sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
            _ident(table), sql.SQL(", ").join(map(sql.Identifier, names)), sql.SQL(", ").join(values)),
            [cols[n] for n in names])

    def _quarantine(self, cur, batch_id, product, target, line_no, code, detail, payload) -> None:
        cur.execute("INSERT INTO quarantine.rejected_record (batch_id, product_id, target_table, source_row, "
                    "reason_code, reason_detail, payload) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                    (batch_id, product, target, line_no, code, detail, Jsonb(payload)))

    # ------------------------------------------------------------------ one file

    def load_file(self, plan: dict, obj: dict, checks: list, path: str, batch_id: str,
                  started: dt.datetime, forced: tuple | None = None) -> BatchResult:
        """All rows, all quarantine rows and the batch row in one transaction."""
        result = BatchResult(batch_id, "done")
        product = plan["product"]
        target = obj["writes"][0]["table"] if obj["writes"] else "rec.unknown"
        reject_checks = [c for c in checks if c["severity"] == "reject"]
        score_checks = [c for c in checks if c["severity"] == "score"]
        unique = [c for c in reject_checks if c["kind"] == "unique"]
        seen: dict = {c["id"]: set() for c in unique}
        added: dict = {}
        now = dt.datetime.now(dt.timezone.utc)
        with self.conn.transaction(), self.conn.cursor() as cur, open(path, encoding="utf-8") as handle:
            for line_no, text in enumerate(handle, start=1):
                if not text.strip():
                    continue
                result.rows_read += 1
                payload = None
                try:
                    payload = rows.parse_line(text)
                    if forced:
                        raise Reject(*forced)
                    walls = rows.wall_tag(plan["walls"], payload, self.cell_walls)
                    residency = rows.residency_tag(plan["residency"], payload, self.region)
                    for check in reject_checks:
                        if not rows.check_passes(check, payload, started, seen.get(check["id"], set())):
                            raise Reject("shape_violation", check["id"])
                    tags = (walls, residency) + rows.time_tags(obj["time"], payload, plan["records_availability"],
                                                               started, now)
                    statements, own = self._statements(plan, obj, payload, tags, batch_id)
                    try:
                        with self.conn.transaction():
                            for table, cols in statements:
                                self._insert(cur, table, cols)
                    except psycopg.errors.UniqueViolation:
                        result.rows_duplicate += 1
                        continue
                    except psycopg.Error as exc:
                        raise _database_reject(exc) from None
                except Reject as reject:
                    result.rows_rejected += 1
                    result.rejects[reject.code] += 1
                    self._quarantine(cur, batch_id, product, target, line_no, reject.code, reject.detail,
                                     payload if payload is not None else {"line": text.rstrip("\n")})
                    continue
                result.rows_accepted += 1
                for check in unique:
                    seen[check["id"]].add(tuple(payload.get(c) for c in check["columns"]))
                for table, ids in own.items():
                    added.setdefault(table, set()).update(ids)
                    self._known(table).update(ids)
                if all(rows.check_passes(c, payload, started, set()) for c in score_checks):
                    result.score_passed += 1
                known_at = tags[4]
                if result.last_known_at is None or known_at > result.last_known_at:
                    result.last_known_at = known_at
            cur.execute("UPDATE ctl.ingest_batch SET rows_read = %s, rows_accepted = %s, rows_rejected = %s, "
                        "finished_at = now(), status = 'done' WHERE batch_id = %s",
                        (result.rows_read, result.rows_accepted, result.rows_rejected, batch_id))
        return result


def _value(value):
    if value == "":
        return None
    if isinstance(value, float):
        return repr(value)
    return value


def _database_reject(exc: psycopg.Error) -> Exception:
    """The second barrier (A9): map what the database refused."""
    state = exc.sqlstate or ""
    message = (exc.diag.message_primary or "") if exc.diag else ""
    if "ifp:unknown_wall" in message or "ifp:walls_not_canonical" in message:
        return Reject("unknown_wall", "database:" + message.split("ifp:")[1])
    if "ifp:wrong_residency" in message:
        return Reject("wrong_residency", "database:wrong_residency")
    if "ifp:unknown_source" in message or "ifp:append_only" in message or not state or state[:2] in ("08", "57", "53"):
        return BatchDefect(state or "connection")
    if state == "23502" and exc.diag and exc.diag.column_name == "walls":
        return Reject("missing_wall_tag", "database:23502")
    return Reject("shape_violation", f"database:{state}")
