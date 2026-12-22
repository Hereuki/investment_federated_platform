"""The database side of the trail: schema aud of database audit, as role audit_writer.

docs/contracts/data-model.md, section 6; api/audit-service.md, sections 4.1 and 7.

    with store.write() as tx:    one transaction; pg_advisory_xact_lock(7801) is taken first,
                                 so appends happen one at a time, in this process and across
                                 processes. Leaving the block commits; an exception rolls back.
    with store.read() as tx:     one read-only transaction that sees one state of the trail.

Any database failure becomes IfpError(503, "audit_unavailable"): nothing is buffered in
memory, and nothing was appended. The connection is opened again at the next use; a
connection the database closed while it was idle is replaced before it is used.

Every statement names its columns and gives values as parameters; no value is ever put into
the text of a statement.

    store.scrub_subject_keys()   after an erasure: rewrites the key table and ends the current
                                 WAL segment, so that the destroyed key is in no file of the
                                 server any more (README.md, "Erasure and the files of PostgreSQL").
"""

from __future__ import annotations

import contextlib
import re
import select
import threading

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ifp_common.errors import IfpError
from ifp_common.logging import log_event

CHAIN_LOCK_KEY = 7801
ROLE = "audit_writer"
MAX_SEQ = 2**62
# The scrub after an erasure waits this long for the key table; a reader that holds it longer
# makes the scrub "busy", and it is tried again (app/service.py).
SCRUB_LOCK_TIMEOUT_MS = 3000
SCRUB_STATEMENT_TIMEOUT_MS = 30000
_DEAD_LEFT = re.compile(r"^(\d+) dead row versions? cannot be removed yet")
_NOT_PERMITTED = "permission denied to vacuum"
UNAVAILABLE_MESSAGE = "The audit trail cannot be reached. Nothing was written."
ZERO_HASH = bytes(32)

_EVENT_COLUMNS = (
    "seq", "event_id", "event_time", "event_type", "service", "actor", "session_id", "run_id", "turn_id",
    "conversation_id", "wall_scope", "build_id", "operation", "decision_id", "outcome", "reason_code",
    "pair_of", "fields", "payload_refs", "prev_hash", "hash",
)
_EVENT = ", ".join(_EVENT_COLUMNS)
_VISIBLE = (
    "(wall_scope IS NULL OR wall_scope = %s OR wall_scope = %s OR %s::boolean) AND "
    "(%s::boolean OR NOT (starts_with(event_type, 'restriction.') OR starts_with(event_type, 'approval.')))"
)
# The filters of GET /v1/events: name -> condition.
_FILTERS = {
    "session_id": "session_id = %s", "run_id": "run_id = %s", "turn_id": "turn_id = %s",
    "conversation_id": "conversation_id = %s", "build_id": "build_id = %s", "event_type": "event_type = %s",
    "service": "service = %s", "from": "event_time >= %s", "to": "event_time <= %s",
}


def unavailable() -> IfpError:
    return IfpError(503, "audit_unavailable", UNAVAILABLE_MESSAGE)


def _visible_params(view) -> tuple:
    return (view.public_scope, view.wall_scope, view.all_walls, view.oversight)


class Tx:
    """The statements of one transaction. Rows come back as dicts keyed by column name."""

    def __init__(self, connection):
        self._c = connection

    def _all(self, statement: str, params: tuple = ()) -> list[dict]:
        return self._c.execute(statement, params).fetchall()

    def _one(self, statement: str, params: tuple = ()) -> dict | None:
        return self._c.execute(statement, params).fetchone()

    # ---- events

    def tail(self) -> tuple[int, bytes]:
        row = self._one("SELECT seq, hash FROM aud.event ORDER BY seq DESC LIMIT 1")
        return (0, ZERO_HASH) if row is None else (row["seq"], bytes(row["hash"]))

    def event(self, event_id: str) -> dict | None:
        return self._one(f"SELECT {_EVENT} FROM aud.event WHERE event_id = %s", (event_id,))

    def event_by_seq(self, seq: int) -> dict | None:
        return self._one(f"SELECT {_EVENT} FROM aud.event WHERE seq = %s", (seq,))

    def events(self, first: int, last: int) -> list[dict]:
        return self._all(f"SELECT {_EVENT} FROM aud.event WHERE seq BETWEEN %s AND %s ORDER BY seq", (first, last))

    def events_by_ids(self, event_ids: list[str]) -> dict[str, dict]:
        rows = self._all(f"SELECT {_EVENT} FROM aud.event WHERE event_id = ANY(%s::text[])", (list(event_ids),))
        return {row["event_id"]: row for row in rows}

    def events_by_seqs(self, seqs: list[int]) -> dict[int, dict]:
        rows = self._all(f"SELECT {_EVENT} FROM aud.event WHERE seq = ANY(%s::bigint[])", (list(seqs),))
        return {row["seq"]: row for row in rows}

    def session_opened(self, session_id: str) -> dict | None:
        return self._one(
            f"SELECT {_EVENT} FROM aud.event WHERE event_type = 'session.opened' AND session_id = %s "
            "ORDER BY seq LIMIT 1", (session_id,))

    def closed_events_of(self, opened_ids: list[str]) -> dict[str, str]:
        rows = self._all("SELECT pair_of, event_id FROM aud.event WHERE pair_of = ANY(%s::text[]) ORDER BY seq DESC",
                         (list(opened_ids),))
        return {row["pair_of"]: row["event_id"] for row in rows}

    def answer_filed_for_turn(self, turn_id: str) -> dict | None:
        return self._one(
            f"SELECT {_EVENT} FROM aud.event WHERE event_type = 'answer.filed' AND turn_id = %s "
            "ORDER BY seq LIMIT 1", (turn_id,))

    def query_closed_for_envelope(self, envelope_id: str) -> list[dict]:
        return self._all(
            f"SELECT {_EVENT} FROM aud.event WHERE (fields ->> 'envelope_id') = %s "
            "AND event_type = 'query.closed' ORDER BY seq", (envelope_id,))

    def erasures_of(self, subject_ids: list[str]) -> list[dict]:
        """The erasure.done events that name one of these subjects, in chain order."""
        return self._all(
            "SELECT seq, event_id, fields ->> 'subject_id' AS subject_id, fields ->> 'approval_id' AS approval_id "
            "FROM aud.event WHERE event_type = 'erasure.done' AND (fields ->> 'subject_id') = ANY(%s::text[]) "
            "ORDER BY seq", (list(subject_ids),))

    def first_real_event_after(self, seq: int) -> dict | None:
        return self._one(
            f"SELECT {_EVENT} FROM aud.event WHERE seq > %s AND event_type <> 'anchor.written' "
            "ORDER BY seq LIMIT 1", (seq,))

    def related_events(self, row: dict, view, limit: int) -> list[str]:
        if row["turn_id"] is not None:
            column, value = "turn_id", row["turn_id"]
        elif row["session_id"] is not None:
            column, value = "session_id", row["session_id"]
        else:
            return []
        rows = self._all(
            f"SELECT event_id FROM aud.event WHERE {column} = %s AND event_id <> %s AND {_VISIBLE} "
            "ORDER BY seq LIMIT %s", (value, row["event_id"], *_visible_params(view), limit))
        return [found["event_id"] for found in rows]

    def search_events(self, filters: dict, view, after_seq: int, limit: int) -> list[dict]:
        conditions, params = ["seq > %s", _VISIBLE], [after_seq, *_visible_params(view)]
        for name, value in filters.items():
            conditions.append(_FILTERS[name])  # KeyError for a name that is not a filter
            params.append(value)
        params.append(limit)
        return self._all(
            f"SELECT {_EVENT} FROM aud.event WHERE " + " AND ".join(conditions) + " ORDER BY seq LIMIT %s",
            tuple(params))

    def insert_event(self, row: dict) -> None:
        values = [Jsonb(row[name]) if name in ("fields", "payload_refs") else row[name] for name in _EVENT_COLUMNS]
        self._c.execute(
            f"INSERT INTO aud.event ({_EVENT}) VALUES (" + ", ".join(["%s"] * len(_EVENT_COLUMNS)) + ")", values)

    # ---- payloads, shares, subject keys

    def payload_heads(self, payload_ids: list[str]) -> list[dict]:
        """The rows of some payloads without their content: for everything that does not
        decrypt. A payload can be 1 MiB; a page of events can name hundreds of them."""
        return self._all(
            "SELECT payload_id, event_id, kind, content_hmac, byte_length FROM aud.payload "
            "WHERE payload_id = ANY(%s::text[])", (list(payload_ids),))

    def payloads(self, payload_ids: list[str]) -> list[dict]:
        return self._all(
            "SELECT payload_id, event_id, kind, ciphertext, nonce, content_hmac, byte_length, created_at "
            "FROM aud.payload WHERE payload_id = ANY(%s::text[])", (list(payload_ids),))

    def shares_of(self, payload_ids: list[str]) -> list[dict]:
        return self._all(
            "SELECT payload_id, subject_id, wrapped_share, nonce FROM aud.payload_share "
            "WHERE payload_id = ANY(%s::text[]) ORDER BY payload_id, subject_id", (list(payload_ids),))

    def insert_payload(self, row: dict) -> None:
        self._c.execute(
            "INSERT INTO aud.payload (payload_id, event_id, kind, ciphertext, nonce, content_hmac, byte_length, "
            "created_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            (row["payload_id"], row["event_id"], row["kind"], row["ciphertext"], row["nonce"], row["content_hmac"],
             row["byte_length"], row["created_at"]))

    def insert_share(self, row: dict) -> None:
        self._c.execute(
            "INSERT INTO aud.payload_share (payload_id, subject_id, wrapped_share, nonce) VALUES (%s, %s, %s, %s)",
            (row["payload_id"], row["subject_id"], row["wrapped_share"], row["nonce"]))

    def count_payloads_of_subject(self, subject_id: str) -> int:
        return self._one("SELECT count(*) AS n FROM aud.payload_share WHERE subject_id = %s", (subject_id,))["n"]

    def subject_key(self, subject_id: str) -> dict | None:
        return self._one(
            "SELECT subject_id, wrapped_key, nonce, created_at, destroyed_at, destroy_approval_id "
            "FROM aud.subject_key WHERE subject_id = %s", (subject_id,))

    def subject_keys(self, subject_ids: list[str]) -> dict[str, dict]:
        rows = self._all(
            "SELECT subject_id, wrapped_key, nonce, created_at, destroyed_at, destroy_approval_id "
            "FROM aud.subject_key WHERE subject_id = ANY(%s::text[])", (list(subject_ids),))
        return {row["subject_id"]: row for row in rows}

    def insert_subject_key(self, row: dict) -> None:
        self._c.execute(
            "INSERT INTO aud.subject_key (subject_id, wrapped_key, nonce, created_at, destroyed_at, "
            "destroy_approval_id) VALUES (%s, %s, %s, %s, %s, %s)",
            (row["subject_id"], row["wrapped_key"], row["nonce"], row["created_at"], row["destroyed_at"],
             row["destroy_approval_id"]))

    def destroy_subject_key(self, subject_id: str, destroyed_at, approval_id: str) -> None:
        done = self._c.execute(
            "UPDATE aud.subject_key SET wrapped_key = NULL, nonce = NULL, destroyed_at = %s, "
            "destroy_approval_id = %s WHERE subject_id = %s AND wrapped_key IS NOT NULL",
            (destroyed_at, approval_id, subject_id))
        if done.rowcount != 1:
            raise psycopg.DataError("the subject key was not destroyed")

    def any_destroyed_key(self) -> bool:
        return self._one("SELECT 1 AS found FROM aud.subject_key WHERE wrapped_key IS NULL LIMIT 1") is not None

    def approval_used(self, approval_id: str) -> bool:
        return self._one("SELECT 1 AS used FROM aud.subject_key WHERE destroy_approval_id = %s LIMIT 1",
                         (approval_id,)) is not None

    # ---- anchors

    def anchor(self, seq: int) -> dict | None:
        return self._one("SELECT seq, hash, anchored_at, ack FROM aud.anchor WHERE seq = %s", (seq,))

    def anchors(self, first: int, last: int) -> list[dict]:
        return self._all("SELECT seq, hash, anchored_at, ack FROM aud.anchor WHERE seq BETWEEN %s AND %s ORDER BY seq",
                         (first, last))

    def last_anchor(self) -> dict | None:
        return self._one("SELECT seq, hash, anchored_at, ack FROM aud.anchor ORDER BY seq DESC LIMIT 1")

    def first_anchor_at_or_after(self, seq: int) -> dict | None:
        return self._one("SELECT seq, hash, anchored_at, ack FROM aud.anchor WHERE seq >= %s ORDER BY seq LIMIT 1",
                         (seq,))

    def nearest_anchor_at_or_before(self, seq: int) -> dict | None:
        return self._one(
            "SELECT seq, hash, anchored_at, ack FROM aud.anchor WHERE seq <= %s ORDER BY seq DESC LIMIT 1", (seq,))

    def insert_anchor(self, row: dict) -> None:
        self._c.execute("INSERT INTO aud.anchor (seq, hash, anchored_at, ack) VALUES (%s, %s, %s, %s)",
                        (row["seq"], row["hash"], row["anchored_at"], row["ack"]))


def _lost_while_idle(connection) -> bool:
    """True when the server has sent something on a connection nobody is using: it has
    closed it (the database was stopped or restarted). Costs no round trip. Without this the
    first request after a restart of the database would be refused with 503."""
    try:
        readable, _, _ = select.select([connection.fileno()], [], [], 0)
    except (OSError, ValueError, psycopg.Error):
        return True
    return bool(readable)


class _Connection:
    """One connection that is opened at first use and again after it broke."""

    def __init__(self, connect):
        self._connect = connect
        self._connection = None
        self.lock = threading.Lock()

    def get(self):
        connection = self._connection
        if connection is None or connection.closed or connection.broken or _lost_while_idle(connection):
            self.drop()
            self._connection = self._connect()
        return self._connection

    def drop(self) -> None:
        connection, self._connection = self._connection, None
        if connection is not None:
            with contextlib.suppress(Exception):
                connection.close()

    def after_failure(self) -> None:
        connection = self._connection
        if connection is None or connection.closed or connection.broken:
            self.drop()
            return
        if connection.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
            self.drop()  # never reuse a connection that is still inside a transaction


def dead_left(notices: list[tuple[str, str]]) -> int | None:
    """How many dead row versions VACUUM (FULL, VERBOSE) says it had to keep, from its
    notices (primary message, detail). None when no notice says it."""
    for _, detail in notices:
        found = _DEAD_LEFT.match(detail or "")
        if found:
            return int(found.group(1))
    return None


def table_state(notices: list[tuple[str, str]]) -> tuple[str, int | None]:
    """What VACUUM (FULL, VERBOSE) aud.subject_key did, from its notices: ("clean" |
    "pending" | "not_permitted", dead row versions kept or None).

    A role without the right on the table gets no error: the server skips the table with
    the warning 'permission denied to vacuum "subject_key", skipping it' (PostgreSQL 18).
    No count in the notices: the old row version may still be there, so not "clean"."""
    if any(message.startswith(_NOT_PERMITTED) for message, _ in notices):
        return "not_permitted", None
    left = dead_left(notices)
    return ("clean" if left == 0 else "pending"), left


class PostgresStore:
    def __init__(self, *, host: str, port: int, dbname: str, password: str, user: str = ROLE,
                 connect_timeout: int = 3):
        def connect(options: str = "-c statement_timeout=30000 -c lock_timeout=10000 -c timezone=UTC",
                    name: str = "audit-service"):
            return psycopg.connect(
                host=host, port=port, dbname=dbname, user=user, password=password, autocommit=True,
                connect_timeout=connect_timeout, row_factory=dict_row, application_name=name, options=options,
            )

        self._connect = connect
        self._writer = _Connection(connect)
        self._reader = _Connection(connect)
        self._scrub_lock = threading.Lock()

    @contextlib.contextmanager
    def _transaction(self, holder: _Connection, first_statement: str, params: tuple = ()):
        with holder.lock:
            try:
                connection = holder.get()
                with connection.transaction():
                    connection.execute(first_statement, params)
                    yield Tx(connection)
            except psycopg.Error as error:
                holder.after_failure()
                log_event("audit_db_failed", "error", exception=type(error).__name__,
                          sqlstate=getattr(error, "sqlstate", None), rule=_rule_of(error))
                raise unavailable() from None
            except BaseException:
                holder.after_failure()
                raise

    def write(self):
        """One transaction that may append. Holds the chain lock until it ends."""
        return self._transaction(self._writer, "SELECT pg_advisory_xact_lock(%s)", (CHAIN_LOCK_KEY,))

    def read(self):
        """One read-only transaction on one snapshot."""
        return self._transaction(self._reader, "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")

    def scrub_subject_keys(self) -> dict:
        """Called after an erasure has been committed. Setting the key columns to NULL leaves
        the old row version in the table file and in the write-ahead log (WAL) of the server.
        Two steps remove it, on a connection of their own, outside any transaction:

            table  VACUUM (FULL) aud.subject_key writes the table into a new file that holds
                   only the row versions still in use; the old file is removed. (A plain VACUUM
                   is not enough: it can leave the first bytes of a removed row in the page.)
            wal    pg_switch_wal() and CHECKPOINT end the WAL segment that holds the old row
                   version; with wal_recycle = off the server then removes that segment.

        Returns {"table": ..., "wal": ..., "dead_left": ...}:
            table  "clean"; "pending" (another transaction can still see the old row version,
                   so the server kept it: try again); "busy" (the table was in use for longer
                   than the lock timeout); "not_permitted" (the role has no MAINTAIN right on
                   the table: migrations/0002_erasure_scrub.sql); "failed"
            wal    "clean"; "kept" (the role may not end the segment, or the server recycles
                   segments: the old bytes stay until the server overwrites them); "failed";
                   "skipped" (the table step did not run)
        Never raises.
        """
        result = {"table": "failed", "wal": "skipped", "dead_left": None}
        with self._scrub_lock:
            try:
                connection = self._connect(
                    f"-c statement_timeout={SCRUB_STATEMENT_TIMEOUT_MS} -c lock_timeout={SCRUB_LOCK_TIMEOUT_MS}",
                    "audit-service-scrub")
            except psycopg.Error as error:
                log_event("erasure_scrub_failed", "warning", step="connect", exception=type(error).__name__)
                return result
            try:
                notices: list[tuple[str, str]] = []
                connection.add_notice_handler(
                    lambda diag: notices.append((diag.message_primary or "", diag.message_detail or "")))
                try:
                    connection.execute("VACUUM (FULL, VERBOSE) aud.subject_key")
                except psycopg.errors.LockNotAvailable:
                    result["table"] = "busy"
                    return result
                except psycopg.errors.InsufficientPrivilege:
                    result["table"] = "not_permitted"
                    return result
                except psycopg.Error as error:
                    log_event("erasure_scrub_failed", "warning", step="table", exception=type(error).__name__,
                              sqlstate=getattr(error, "sqlstate", None))
                    return result
                result["table"], result["dead_left"] = table_state(notices)
                if result["table"] == "not_permitted":
                    return result
                try:
                    recycle = connection.execute("SHOW wal_recycle").fetchone()["wal_recycle"]
                    connection.execute("SELECT pg_switch_wal()")
                    connection.execute("CHECKPOINT")
                    result["wal"] = "clean" if recycle == "off" else "kept"
                except psycopg.errors.InsufficientPrivilege:
                    result["wal"] = "kept"
                except psycopg.Error as error:
                    result["wal"] = "failed"
                    log_event("erasure_scrub_failed", "warning", step="wal", exception=type(error).__name__,
                              sqlstate=getattr(error, "sqlstate", None))
                return result
            finally:
                with contextlib.suppress(Exception):
                    connection.close()

    def close(self) -> None:
        for holder in (self._writer, self._reader):
            with holder.lock:
                holder.drop()


def _rule_of(error: BaseException) -> str | None:
    """The name of the database rule that refused, when it is one of ours ("ifp:append_only").
    Never the rest of the message."""
    primary = getattr(getattr(error, "diag", None), "message_primary", None) or ""
    return primary if primary.startswith("ifp:") and len(primary) < 40 and " " not in primary else None
