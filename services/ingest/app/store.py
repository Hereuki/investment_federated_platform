"""record-db for ingestion (docs/contracts/data-model.md, section 2; api/ingest.md, A5 and A8).

Two roles, two connections, never at the same time:

- record_owner: the migrations (lock key 7810, bookkeeping in ctl.schema_migration) and the
  walls of this cell into ctl.wall. Closed before any data is read (owner_step).
- ingest_writer: everything else (Writer). It holds the run lock (7812) for the whole run, so
  two ingest-batch containers started at once load one after the other.
"""

from __future__ import annotations

import datetime
import json
import time
from dataclasses import dataclass, field

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from ifp_common.logging import log_event
from ifp_common.migrate import apply_migrations, connect_with_retry

from app.rows import ChunkState, FilePipeline, Outcome

MIGRATION_LOCK = 7810
RUN_LOCK = 7812


# The channel of the steward reload trigger; services/steward-loader LISTENs on it.
STEWARD_RELOAD_CHANNEL = "ifp_steward_reload"


class BatchDefect(Exception):
    """The database refused a row for a reason no row may cause (ifp:unknown_source,
    ifp:append_only): the batch fails."""


def owner_step(*, host: str, port: int, dbname: str, password: str, migrations_dir: str, walls: dict,
               wait_seconds: float) -> list[str]:
    """A5 step 3: migrations, then this cell's walls into ctl.wall (added, never removed)."""
    applied = apply_migrations(host=host, port=port, dbname=dbname, user="record_owner", password=password,
                               folder=migrations_dir, lock_key=MIGRATION_LOCK, schema="ctl",
                               connect_wait_seconds=wait_seconds)
    connection = connect_with_retry(host=host, port=port, dbname=dbname, user="record_owner", password=password,
                                    wait_seconds=wait_seconds)
    try:
        with connection.transaction():
            for wall_id in sorted(walls):
                connection.execute(
                    "INSERT INTO ctl.wall (wall_id, kind, label) VALUES (%s, %s, %s) ON CONFLICT (wall_id) DO NOTHING",
                    (wall_id, walls[wall_id]["kind"], walls[wall_id]["label"]))
    finally:
        connection.close()
    return applied


def _table(name: str) -> sql.Composed:
    schema, table = name.split(".", 1)
    return sql.Identifier(schema, table)


def map_refusal(exc: psycopg.Error) -> tuple[str, str | None]:
    """The quarantine reason of a row the database refused (A9, "second barrier")."""
    message = (exc.diag.message_primary or "") if exc.diag else ""
    state = exc.sqlstate or ""
    if message in ("ifp:unknown_source", "ifp:append_only"):
        raise BatchDefect(message)
    if message in ("ifp:unknown_wall", "ifp:walls_not_canonical"):
        return "unknown_wall", message
    if message == "ifp:wrong_residency":
        return "wrong_residency", message
    if state == "23502" and exc.diag.column_name == "walls":
        return "missing_wall_tag", "database:23502"
    return "shape_violation", f"database:{state}"


def row_level(exc: Exception) -> bool:
    """A refusal caused by the row (it goes to the quarantine), not by the connection."""
    return isinstance(exc, (psycopg.errors.IntegrityError, psycopg.errors.DataError))


@dataclass
class FileResult:
    rows_read: int = 0
    rows_accepted: int = 0
    rows_rejected: int = 0
    rows_duplicate: int = 0
    score_passed: int = 0
    rejects_by_reason: dict = field(default_factory=dict)
    last_known_at: datetime.datetime | None = None


class Writer:
    """The connection as ingest_writer."""

    def __init__(self, connection: psycopg.Connection):
        self.connection = connection
        self._columns: dict | None = None

    @classmethod
    def connect(cls, *, host: str, port: int, dbname: str, password: str, wait_seconds: float) -> "Writer":
        return cls(connect_with_retry(host=host, port=port, dbname=dbname, user="ingest_writer", password=password,
                                      wait_seconds=wait_seconds))

    def close(self) -> None:
        self.connection.close()

    # ------------------------------------------------------------ the run lock and control tables

    def take_run_lock(self, wait_seconds: float) -> bool:
        started = time.monotonic()
        logged = False
        while not self.connection.execute("SELECT pg_try_advisory_lock(%s)", (RUN_LOCK,)).fetchone()[0]:
            if not logged:
                log_event("ingest.waiting_for_other_run", lock_key=RUN_LOCK)
                logged = True
            if time.monotonic() - started > wait_seconds:
                return False
            time.sleep(0.5)
        return True

    def registered_walls(self) -> dict:
        return {wall_id: kind for wall_id, kind in self.connection.execute("SELECT wall_id, kind FROM ctl.wall")}

    def upsert_products(self, plans: dict) -> None:
        with self.connection.transaction():
            for pid in sorted(plans):
                plan = plans[pid]
                self.connection.execute(
                    "INSERT INTO ctl.data_product (product_id, family, synthetic, records_availability, contract_version)"
                    " VALUES (%s, %s, %s, %s, %s) ON CONFLICT (product_id) DO NOTHING",
                    (pid, plan.family, plan.synthetic, plan.records_availability, plan.contract_version))

    def columns(self) -> dict:
        """table -> {column: type} of the tables of rec and ts this role may write."""
        if self._columns is None:
            out: dict[str, dict] = {}
            for schema, table, column, kind in self.connection.execute(
                    "SELECT table_schema, table_name, column_name, data_type FROM information_schema.columns"
                    " WHERE table_schema IN ('rec', 'ts') ORDER BY ordinal_position"):
                out.setdefault(f"{schema}.{table}", {})[column] = kind
            self._columns = out
        return self._columns

    def already_loaded(self, product: str, landing_file: str, sha256: str) -> bool:
        return self.connection.execute(
            "SELECT 1 FROM ctl.ingest_batch WHERE product_id = %s AND landing_file = %s AND file_sha256 = %s"
            " AND status = 'done' LIMIT 1", (product, landing_file, sha256)).fetchone() is not None

    def open_batch(self, batch_id: str, product: str, landing_file: str, sha256: str,
                   started: datetime.datetime) -> None:
        with self.connection.transaction():
            self.connection.execute(
                "INSERT INTO ctl.ingest_batch (batch_id, product_id, landing_file, file_sha256, started_at, status)"
                " VALUES (%s, %s, %s, %s, %s, 'running')", (batch_id, product, landing_file, sha256, started))

    def fail_batch(self, batch_id: str, finished: datetime.datetime) -> None:
        with self.connection.transaction():
            self.connection.execute(
                "UPDATE ctl.ingest_batch SET status = 'failed', finished_at = %s WHERE batch_id = %s",
                (finished, batch_id))

    def status(self) -> list[tuple]:
        return self.connection.execute(
            "SELECT p.product_id, count(b.batch_id), coalesce(sum(b.rows_read), 0), coalesce(sum(b.rows_accepted), 0),"
            " coalesce(sum(b.rows_rejected), 0), max(b.finished_at) FILTER (WHERE b.status = 'done'),"
            " count(b.batch_id) FILTER (WHERE b.status = 'failed')"
            " FROM ctl.data_product p LEFT JOIN ctl.ingest_batch b USING (product_id)"
            " GROUP BY p.product_id ORDER BY p.product_id").fetchall()

    # ------------------------------------------------------------ the Lookup of rows.py

    def known_ids(self, table: str, ids: set) -> set:
        if not ids:
            return set()
        rows = self.connection.execute(
            sql.SQL("SELECT DISTINCT id FROM {} WHERE id = ANY(%s) AND NOT retracted").format(_table(table)),
            (sorted(ids),)).fetchall()
        return {row[0] for row in rows}

    def existing(self, table: str, key_columns: tuple, content_columns: tuple, keys: list) -> dict:
        if not keys:
            return {}
        types = self.columns()[table]
        cast = {"text": "text", "date": "date", "timestamp with time zone": "timestamptz"}
        arrays = [[key[i] for key in keys] for i in range(len(key_columns))]
        unnest = sql.SQL(", ").join(sql.SQL("%s::{}[]").format(sql.SQL(cast[types[c]])) for c in key_columns)
        query = sql.SQL("SELECT {keys}, {content} FROM {table} WHERE ({keys}) IN (SELECT * FROM unnest({unnest}))"
                        ).format(keys=sql.SQL(", ").join(map(sql.Identifier, key_columns)),
                                 content=sql.SQL(", ").join(map(sql.Identifier, content_columns)),
                                 table=_table(table), unnest=unnest)
        out = {}
        width = len(key_columns)
        for row in self.connection.execute(query, arrays).fetchall():
            out[tuple(row[:width])] = dict(zip(content_columns, row[width:]))
        return out

    # ------------------------------------------------------------ one batch, one transaction (A8 4-5)

    def _insert(self, writes: list) -> None:
        groups: dict[tuple, list] = {}
        for write in writes:
            columns = tuple(write.values)
            groups.setdefault((write.table, columns), []).append(write)
        for (table, columns), group in groups.items():
            row = sql.SQL("({})").format(sql.SQL(", ").join(sql.Placeholder() * len(columns)))
            statement = sql.SQL("INSERT INTO {} ({}) VALUES {}").format(
                _table(table), sql.SQL(", ").join(map(sql.Identifier, columns)), sql.SQL(", ").join([row] * len(group)))
            params = [write.values[c] for write in group for c in columns]
            self.connection.execute(statement, params)

    def load_file(self, pipeline: FilePipeline, lines: list, *, batch_id: str, product: str,
                  chunk_rows: int, on_line=None) -> FileResult:
        """Every line of one file through the pipeline; accepted rows, quarantine rows and the
        final batch row in one transaction. A source line is accepted or refused as a whole."""
        result = FileResult(rows_read=len(lines))
        rejects: list[Outcome] = []
        with self.connection.transaction():
            for start in range(0, len(lines), chunk_rows):
                chunk = [(start + offset + 1, raw) for offset, raw in enumerate(lines[start:start + chunk_rows])]
                outcomes = self._chunk(pipeline, chunk)
                for outcome in outcomes:
                    if on_line is not None:
                        on_line(outcome)
                    if outcome.status == "accepted":
                        result.rows_accepted += 1
                        result.score_passed += 1 if outcome.score_ok else 0
                        if outcome.known_at and (result.last_known_at is None or outcome.known_at > result.last_known_at):
                            result.last_known_at = outcome.known_at
                    elif outcome.status == "duplicate":
                        result.rows_duplicate += 1
                    else:
                        rejects.append(outcome)
            self.quarantine(rejects, batch_id=batch_id, product=product, target_table=pipeline.target_table)
            result.rows_rejected = len(rejects)
            for outcome in rejects:
                result.rejects_by_reason[outcome.reason] = result.rejects_by_reason.get(outcome.reason, 0) + 1
            self.connection.execute(
                "UPDATE ctl.ingest_batch SET rows_read = %s, rows_accepted = %s, rows_rejected = %s,"
                " finished_at = clock_timestamp(), status = 'done' WHERE batch_id = %s",
                (result.rows_read, result.rows_accepted, result.rows_rejected, batch_id))
            self.notify_stewards(batch_id)
        return result

    def notify_stewards(self, batch_id: str) -> None:
        """The steward reload trigger (branch 46; drawing 07, steward route): a notice on the
        channel the steward loaders LISTEN on, sent in the transaction that ends the batch, so
        it is delivered only when the batch's rows are committed. It carries the batch id only."""
        self.connection.execute("SELECT pg_notify(%s, %s)", (STEWARD_RELOAD_CHANNEL, batch_id))

    def _evaluate(self, pipeline: FilePipeline, chunk: list) -> tuple[list, list]:
        firsts = [pipeline.first_stages(line, raw) for line, raw in chunk]
        drafts = [item for item in firsts if not isinstance(item, Outcome)]
        known, existing = FilePipeline.prefetch(self, drafts)
        state = ChunkState()
        return firsts, [item if isinstance(item, Outcome) else pipeline.last_stages(item, known, existing, state)
                        for item in firsts]

    def _chunk(self, pipeline: FilePipeline, chunk: list) -> list:
        saved = pipeline.snapshot()
        try:
            with self.connection.transaction():
                _, outcomes = self._evaluate(pipeline, chunk)
                self._insert([write for outcome in outcomes if outcome.status == "accepted" for write in outcome.writes])
            return outcomes
        except BatchDefect:
            raise
        except psycopg.Error as exc:
            if not row_level(exc):
                raise
        # One statement of the chunk was refused: the same lines again, one by one, each in its
        # own savepoint, with what the earlier lines really stored.
        pipeline.restore(saved)
        outcomes = []
        state = ChunkState()
        for line, raw in chunk:
            first = pipeline.first_stages(line, raw)
            if isinstance(first, Outcome):
                outcomes.append(first)
                continue
            known, existing = FilePipeline.prefetch(self, [first])
            trial = ChunkState(ids={t: set(v) for t, v in state.ids.items()},
                               rows={t: dict(v) for t, v in state.rows.items()})
            outcome = pipeline.last_stages(first, known, existing, trial)
            if outcome.status == "accepted":
                try:
                    with self.connection.transaction():
                        self._insert(outcome.writes)
                except psycopg.Error as exc:
                    if not row_level(exc):
                        raise
                    reason, detail = map_refusal(exc)
                    outcome = Outcome(line, "rejected", first.row, reason, detail)
                else:
                    state = trial
            outcomes.append(outcome)
        return outcomes

    def quarantine(self, rejects: list, *, batch_id: str, product: str, target_table: str) -> None:
        for start in range(0, len(rejects), 500):
            part = rejects[start:start + 500]
            if not part:
                continue
            row = sql.SQL("(%s, %s, %s, %s, %s, %s, %s)")
            statement = sql.SQL("INSERT INTO quarantine.rejected_record (batch_id, product_id, target_table,"
                                " source_row, reason_code, reason_detail, payload) VALUES {}").format(
                sql.SQL(", ").join([row] * len(part)))
            params = []
            for outcome in part:
                params += [batch_id, product, target_table, outcome.line, outcome.reason, outcome.detail,
                           Jsonb(outcome.payload)]
            self.connection.execute(statement, params)

    def refuse_file(self, lines: list, *, batch_id: str, product: str, target_table: str, reason: str,
                    detail: str) -> FileResult:
        """A6: every line of the file to the quarantine with one reason; nothing appended."""
        rejects = []
        for number, raw in enumerate(lines, 1):
            text = raw.decode("utf-8", errors="replace").rstrip("\r")
            try:
                payload = json.loads(text)
            except ValueError:
                payload = text
            rejects.append(Outcome(number, "rejected", payload, reason, detail))
        with self.connection.transaction():
            self.quarantine(rejects, batch_id=batch_id, product=product, target_table=target_table)
            self.connection.execute(
                "UPDATE ctl.ingest_batch SET rows_read = %s, rows_accepted = 0, rows_rejected = %s,"
                " finished_at = clock_timestamp(), status = 'done' WHERE batch_id = %s",
                (len(lines), len(lines), batch_id))
            self.notify_stewards(batch_id)
        return FileResult(rows_read=len(lines), rows_rejected=len(lines), rejects_by_reason={reason: len(lines)})
