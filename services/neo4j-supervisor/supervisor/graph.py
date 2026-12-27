"""The supervisor's Bolt client of its own Neo4j (127.0.0.1:7687, inside the container).

Two kinds of statements go through it:
- the supervisor's own, fixed here: the constraints (step 3), FastRP (step 4), the :Build check
  (step 6 and every NEO4J_CHECK_SECONDS) when the release has no `_platform/build_node`, the write
  check, TERMINATE TRANSACTIONS of its own run, gds.graph.exists and gds.graph.drop. No caller
  can reach these.
- the compiled texts of the release (runner.py), each in a transaction of a READ access-mode
  session bound to the database neo4j, with a server-side timeout, every value a parameter.

No statement text and no parameter value is ever logged.
"""

from __future__ import annotations

import contextlib
import datetime
import json
import math
import time

BOLT_URI = "bolt://127.0.0.1:7687"
USER = "neo4j"
DATABASE = "neo4j"
LOAD_GRAPH = "ifp_load_fastrp"
BUILD_CHECK = ("MATCH (b:Build) RETURN b.buildId AS buildId, b.projection AS projection, b.wallScope AS wallScope, "
               "b.region AS region, b.asOf AS asOf, b.knownAt AS knownAt LIMIT 2")


class RunTimeout(Exception):
    """Neo4j ended the transaction at its timeout (or it was terminated)."""


class RunFailed(Exception):
    """Neo4j refused or failed (a client error, a transient or database error, a broken
    connection). Its message is never passed on."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class WriteRefused(RunFailed):
    """The read-only database refused a write (WriteOnReadOnlyAccessDatabase)."""


class TooLarge(Exception):
    """GDS's memory guard (or the heap) refused: 413 algorithm_too_large."""


class ResultTooLarge(Exception):
    pass


class ResultNotScalar(Exception):
    """A node, relationship or path in the result: compiled templates return values only."""


def to_json_value(value):
    """A Neo4j value as JSON: strings, integers, floats, booleans, null, lists (and maps); dates
    and times as ISO 8601 text. Nodes, relationships and paths are refused."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, (list, tuple)):
        return [to_json_value(v) for v in value]
    if isinstance(value, dict):
        return {str(k): to_json_value(v) for k, v in value.items()}
    if isinstance(value, (datetime.date, datetime.datetime, datetime.time)):
        return value.isoformat()
    iso = getattr(value, "iso_format", None)
    if type(value).__module__.startswith("neo4j.time") and callable(iso):
        text = iso()
        return text[:-6] + "Z" if text.endswith("+00:00") else text
    raise ResultNotScalar(type(value).__name__)


def classify(error: Exception) -> Exception:
    """A driver error as one of the exceptions above."""
    code = getattr(error, "code", None) or ""
    message = str(getattr(error, "message", "") or "").lower()
    if "TimedOut" in code or "Terminated" in code or "LockClientStopped" in code:
        return RunTimeout()
    if "OutOfMemory" in code or "MemoryPool" in code or ("Procedure" in code and "memory" in message):
        return TooLarge()
    if "WriteOnReadOnly" in code or "ReadOnly" in code:
        return WriteRefused(code)
    return RunFailed(code or type(error).__name__)


class Transaction:
    """One transaction of a run: query() returns (columns, rows) of one statement."""

    def __init__(self, tx, max_bytes: int):
        self.tx = tx
        self.max_bytes = max_bytes
        self.size = 2

    def query(self, text: str, parameters: dict) -> tuple[list[str], list[list]]:
        from neo4j.exceptions import DriverError, Neo4jError

        try:
            result = self.tx.run(text, parameters)
            columns = list(result.keys())
            rows = []
            for record in result:
                row = [to_json_value(v) for v in record.values()]
                self.size += len(json.dumps(row, separators=(",", ":"))) + 1
                if self.size > self.max_bytes:
                    raise ResultTooLarge()
                rows.append(row)
            return columns, rows
        except Neo4jError as error:
            raise classify(error) from None
        except DriverError as error:
            raise RunFailed(type(error).__name__) from None


class NotReadOnly(Exception):
    """EXPLAIN did not report the query type "r" (a compiled plan; never expected)."""


READ_ONLY_TYPE = "r"


class Graph:
    """The Bolt driver of one running Neo4j server."""

    def __init__(self, password: str, *, pool_max: int = 8):
        from neo4j import GraphDatabase

        self.driver = GraphDatabase.driver(
            BOLT_URI, auth=(USER, password), max_connection_pool_size=pool_max,
            connection_timeout=5, connection_acquisition_timeout=30,
            notifications_min_severity="OFF", user_agent="ifp-neo4j-supervisor")

    def close(self) -> None:
        try:
            self.driver.close()
        except Exception:
            pass

    def ping(self) -> bool:
        try:
            self.driver.execute_query("RETURN 1 AS one", database_=DATABASE)
            return True
        except Exception:
            return False

    # ------------------------------------------------------------------ steps 3, 4 and 6

    def create_constraints(self, constraints, timeout: float) -> None:
        """Step 3: the uniqueness constraints of the export plan; then wait until every index is
        online. Labels and properties were checked against strict patterns (release.py)."""
        for label, prop in constraints:
            self.driver.execute_query(f"CREATE CONSTRAINT IF NOT EXISTS FOR (n:`{label}`) REQUIRE n.`{prop}` IS UNIQUE",
                                      database_=DATABASE)
        deadline = time.monotonic() + timeout
        while self.driver.execute_query("SHOW INDEXES YIELD state WHERE state <> 'ONLINE' RETURN count(*) AS c",
                                        database_=DATABASE).records[0]["c"]:
            if time.monotonic() > deadline:
                raise TimeoutError("indexes")
            time.sleep(0.2)

    def fastrp(self, labels: list[str], settings: dict) -> int:
        """Step 4: gds.fastRP.write once on a native projection of every label and relationship
        type, undirected, with the export plan's settings; the projection dropped afterwards."""
        if not labels:
            return 0
        self.driver.execute_query(
            "CALL gds.graph.project($g, $labels, {ALL: {type: '*', orientation: 'UNDIRECTED'}}) "
            "YIELD nodeCount RETURN nodeCount", {"g": LOAD_GRAPH, "labels": labels}, database_=DATABASE)
        try:
            config = {"embeddingDimension": int(settings.get("embedding_dimension", 256)),
                      "randomSeed": int(settings.get("random_seed", 42)),
                      "concurrency": int(settings.get("concurrency", 1)), "writeConcurrency": 1,
                      "writeProperty": str(settings.get("property", "_fastrp")),
                      "iterationWeights": [0.0, 1.0, 1.0]}
            record = self.driver.execute_query(
                "CALL gds.fastRP.write($g, $cfg) YIELD nodePropertiesWritten RETURN nodePropertiesWritten",
                {"g": LOAD_GRAPH, "cfg": config}, database_=DATABASE).records[0]
            return int(record["nodePropertiesWritten"])
        finally:
            self.drop_graph(LOAD_GRAPH)

    def read(self, text: str, parameters: dict, timeout: float = 10.0) -> tuple[list[str], list[list]]:
        """One of the supervisor's own reads (the :Build check)."""
        with self.transaction("ifp_check", timeout, 1048576) as tx:
            return tx.query(text, parameters)

    def write_refused(self, text: str = "CREATE (:IfpWriteProbe)", parameters: dict | None = None) -> bool:
        """True when the database refuses the write as read-only."""
        from neo4j.exceptions import Neo4jError

        try:
            with self.driver.session(database=DATABASE) as session:
                session.run(text, parameters or {}).consume()
        except Neo4jError as error:
            return isinstance(classify(error), WriteRefused)
        return False

    # ------------------------------------------------------------------ a run of /v1/run

    @contextlib.contextmanager
    def transaction(self, run_id: str, timeout: float, max_bytes: int):
        """A READ transaction with a server-side timeout and the run id as metadata (so that
        TERMINATE TRANSACTIONS can find it). Rolled back at the end: nothing is committed."""
        from neo4j import READ_ACCESS
        from neo4j.exceptions import DriverError, Neo4jError

        try:
            with self.driver.session(database=DATABASE, default_access_mode=READ_ACCESS) as session:
                tx = session.begin_transaction(metadata={"ifp_run": run_id}, timeout=max(timeout, 0.1))
                try:
                    yield Transaction(tx, max_bytes)
                finally:
                    try:
                        tx.close()
                    except (Neo4jError, DriverError):
                        pass
        except Neo4jError as error:
            raise classify(error) from None
        except DriverError as error:
            raise RunFailed(type(error).__name__) from None

    def explain_read_only(self, text: str, parameters: dict, timeout: float = 5.0) -> None:
        """A compiled plan's guard (docs/contracts/query-plans.md, 5.6): EXPLAIN <text> in a READ
        transaction must report the query type "r"; NotReadOnly otherwise (an error included)."""
        from neo4j import READ_ACCESS

        try:
            with self.driver.session(database=DATABASE, default_access_mode=READ_ACCESS) as session:
                tx = session.begin_transaction(metadata={"ifp_run": "plan_explain"}, timeout=timeout)
                try:
                    summary = tx.run("EXPLAIN " + text, parameters).consume()
                finally:
                    try:
                        tx.close()
                    except Exception:
                        pass
        except Exception:
            raise NotReadOnly() from None
        if getattr(summary, "query_type", None) != READ_ONLY_TYPE:
            raise NotReadOnly()

    def terminate(self, run_id: str) -> int:
        records = self.driver.execute_query(
            "SHOW TRANSACTIONS YIELD transactionId, metaData WHERE metaData.ifp_run = $id RETURN transactionId",
            {"id": run_id}, database_=DATABASE).records
        ids = [r["transactionId"] for r in records]
        if ids:
            self.driver.execute_query("TERMINATE TRANSACTIONS $ids", {"ids": ids}, database_=DATABASE)
        return len(ids)

    def drop_graph(self, name: str) -> None:
        self.driver.execute_query("CALL gds.graph.drop($g, false) YIELD graphName RETURN graphName",
                                  {"g": name}, database_=DATABASE)

    def graph_exists(self, name: str) -> bool:
        records = self.driver.execute_query("CALL gds.graph.exists($g) YIELD exists RETURN exists",
                                            {"g": name}, database_=DATABASE).records
        return bool(records and records[0]["exists"])
