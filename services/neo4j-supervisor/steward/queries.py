"""Guards 2 to 4 of steward mode, and the values of an answer as JSON.

    2  EXPLAIN <text> must report query type "r"; any error or a missing type refuses.
    3  The text runs in a READ access-mode transaction on a session bound to the database neo4j.
    4  The transaction has a timeout (and Neo4j's db.transaction.timeout behind it); at most
       row_limit + 1 records are read; db.memory.transaction.max bounds its memory; the size of the
       answer is bounded; Neo4j's query log is off (the image) and the text is never logged here.

The answer keeps graph values typed (api/neo4j-supervisor.md, 6.2), so that steward-query can apply
the result rule to them and then flatten them: a node {"id", "labels", "properties"}, a
relationship {"type", "start", "end", "properties"} (the ids of its ends, written at load step 4
as _start and _end), a path {"nodes": [ids], "relationships": [types]}. Temporal values are ISO
text. Refusal reasons for the log: explain_failed, query_type_not_read.
"""

from __future__ import annotations

import base64
import json
import math

READ_ONLY_TYPE = "r"
DATABASE = "neo4j"


class GuardRefused(Exception):
    def __init__(self, rule: str):
        super().__init__(rule)
        self.rule = rule


class QueryFailed(Exception):
    """Neo4j refused or ended the query. `kind`: timeout, memory, client, server."""

    def __init__(self, kind: str, code: str = ""):
        super().__init__(kind)
        self.kind, self.code = kind, code


def classify(error: Exception) -> QueryFailed:
    code = getattr(error, "code", None) or ""
    if not isinstance(code, str):
        code = ""
    if "TransactionTimedOut" in code or "Transaction.Terminated" in code or "TransactionTerminated" in code:
        return QueryFailed("timeout", code)
    if "MemoryPoolOutOfMemoryError" in code or "OutOfMemory" in code:
        return QueryFailed("memory", code)
    if code.startswith("Neo.ClientError"):
        return QueryFailed("client", code)
    return QueryFailed("server", code)


def explain_type(session, text: str) -> str:
    """Guard 2: the query type Neo4j reports for EXPLAIN <text> in this (READ) session."""
    try:
        summary = session.run("EXPLAIN " + text).consume()
    except Exception as error:  # a syntax error, an unknown function...: refused
        raise GuardRefused("explain_failed") from None
    query_type = getattr(summary, "query_type", None)
    if query_type != READ_ONLY_TYPE:          # a missing type refuses too
        raise GuardRefused("query_type_not_read")
    return query_type


def run_read(driver, text: str, *, timeout_seconds: int, row_limit: int, max_bytes: int,
             read_access) -> dict:
    """Guards 2, 3 and 4 around one steward query. Returns {columns, rows, truncated, bytes}."""
    with driver.session(database=DATABASE, default_access_mode=read_access, fetch_size=min(row_limit + 1, 1000)) as session:
        explain_type(session, text)
        tx = session.begin_transaction(timeout=timeout_seconds, metadata={"route": "steward"})
        try:
            try:
                result = tx.run(text)
                columns = list(result.keys())
                rows, size, truncated = [], 2, False
                for record in result:
                    if len(rows) >= row_limit:
                        truncated = True
                        break
                    row = [to_json(value) for value in record.values()]
                    size += len(json.dumps(row, ensure_ascii=False, separators=(",", ":"))) + 1
                    if size > max_bytes:
                        raise QueryFailed("too_large")
                    rows.append(row)
            except QueryFailed:
                raise
            except Exception as error:
                raise classify(error) from None
        finally:
            try:
                tx.rollback()           # read-only: nothing to keep; also ends a cut-off result
            except Exception:
                pass
            try:
                tx.close()
            except Exception:
                pass
    return {"columns": columns, "rows": rows, "truncated": truncated, "bytes": size}


# ------------------------------------------------------------------ values


def to_json(value, depth: int = 0):
    """A Neo4j value as JSON, graph values typed (see the module text)."""
    if depth > 32:
        raise QueryFailed("too_large")
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, (bytes, bytearray)):
        return base64.b64encode(bytes(value)).decode("ascii")
    if isinstance(value, (list, tuple)):
        return [to_json(item, depth + 1) for item in value]
    if isinstance(value, dict):
        return {str(key): to_json(item, depth + 1) for key, item in value.items()}
    graph = _graph_value(value, depth)
    if graph is not None:
        return graph
    iso = getattr(value, "iso_format", None)
    if callable(iso):
        return iso()
    return str(value)


def _props(entity, depth: int, hidden: tuple = ()) -> dict:
    return {str(key): to_json(item, depth + 1) for key, item in sorted(dict(entity.items()).items())
            if key not in hidden}


def _graph_value(value, depth: int):
    try:
        from neo4j.graph import Node, Path, Relationship
    except ImportError:  # pragma: no cover - the image always holds the driver
        return None
    if isinstance(value, Node):
        return {"id": to_json(value.get("id"), depth + 1), "labels": sorted(value.labels),
                "properties": _props(value, depth, ("id",))}
    if isinstance(value, Relationship):
        return {"type": value.type, "start": to_json(value.get("_start"), depth + 1),
                "end": to_json(value.get("_end"), depth + 1), "properties": _props(value, depth, ("_start", "_end"))}
    if isinstance(value, Path):
        return {"nodes": [to_json(node.get("id"), depth + 1) for node in value.nodes],
                "relationships": [rel.type for rel in value.relationships]}
    return None
