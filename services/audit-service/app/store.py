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
"""

from __future__ import annotations

import contextlib
import select
import threading

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ifp_common.errors import IfpError
from ifp_common.logging import log_event

CHAIN_LOCK_KEY = 7801
ROLE = "audit_writer"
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


class PostgresStore:
    def __init__(self, *, host: str, port: int, dbname: str, password: str, user: str = ROLE,
                 connect_timeout: int = 3):
        def connect():
            return psycopg.connect(
                host=host, port=port, dbname=dbname, user=user, password=password, autocommit=True,
                connect_timeout=connect_timeout, row_factory=dict_row, application_name="audit-service",
                options="-c statement_timeout=30000 -c lock_timeout=10000 -c timezone=UTC",
            )

        self._writer = _Connection(connect)
        self._reader = _Connection(connect)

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

    def close(self) -> None:
        for holder in (self._writer, self._reader):
            with holder.lock:
                holder.drop()


def _rule_of(error: BaseException) -> str | None:
    """The name of the database rule that refused, when it is one of ours ("ifp:append_only").
    Never the rest of the message."""
    primary = getattr(getattr(error, "diag", None), "message_primary", None) or ""
    return primary if primary.startswith("ifp:") and len(primary) < 40 and " " not in primary else None
