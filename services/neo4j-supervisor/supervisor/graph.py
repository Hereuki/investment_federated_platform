"""The supervisor's Bolt client of its own Neo4j (127.0.0.1:7687, inside the container).

Two kinds of statements go through it:
- the supervisor's own, fixed here: the password at the first start, the constraints and
  indexes (step 3), FastRP (step 4), the :Build check (step 6 and every 30 s), the end of a
  transaction (SHOW / TERMINATE TRANSACTIONS on the supervisor's own run ids), the drop of a
  projection. No caller can reach these.
- the compiled templates of the release (templates.py), in one READ transaction each, with
  every value bound as a parameter and a server-side timeout of the call's budget.

No statement text and no parameter value is ever logged.
"""

from __future__ import annotations

import datetime
import json
import math
import time

from ifp_common.logging import log_event

BOLT_URI = "bolt://127.0.0.1:7687"
USER = "neo4j"
DEFAULT_PASSWORD = "neo4j"   # Neo4j's initial password; replaced at the first start
DATABASE = "neo4j"
FASTRP_PROPERTY = "fastrp"
LOAD_GRAPH = "ifp_load_fastrp"


class RunTimeout(Exception):
    """The server ended the transaction at its timeout (or it was terminated)."""


class RunRejected(Exception):
    """Neo4j refused the statement (a client error: a write on the read-only database, a
    procedure not allowed, a syntax error in a hand-written fixture)."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class RunFailed(Exception):
    """Neo4j failed (a transient or database error, the connection broke)."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class ResultTooLarge(Exception):
    pass


class ResultNotScalar(Exception):
    """A node, relationship or path in the result: compiled templates return values only."""


def to_json_value(value):
    """A Neo4j value as JSON: numbers, strings, booleans, null, lists and maps; dates and times
    as ISO 8601 text. Nodes, relationships and paths are refused (ResultNotScalar)."""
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
    module = type(value).__module__
    if module.startswith("neo4j.time") and callable(iso):
        text = iso()
        return text[:-6] + "Z" if text.endswith("+00:00") else text
    raise ResultNotScalar(type(value).__name__)


def classify(error: Exception) -> Exception:
    """A driver error as one of the exceptions above."""
    code = getattr(error, "code", None) or ""
    if "TimedOut" in code or "Terminated" in code or "LockClientStopped" in code:
        return RunTimeout()
    if code.startswith("Neo.ClientError."):
        return RunRejected(code)
    return RunFailed(code or type(error).__name__)


class Graph:
    """The Bolt driver of one running Neo4j server."""

    def __init__(self, password: str, *, pool_max: int):
        from neo4j import GraphDatabase

        self.password = password
        self.driver = GraphDatabase.driver(
            BOLT_URI, auth=(USER, password), max_connection_pool_size=pool_max + 2,
            connection_timeout=5, connection_acquisition_timeout=30,
            notifications_min_severity="OFF", user_agent="ifp-neo4j-supervisor")

    def close(self) -> None:
        try:
            self.driver.close()
        except Exception:
            pass

    # ------------------------------------------------------------------ start and password

    def ping(self) -> bool:
        """True when the server answers a query with this password."""
        try:
            self.driver.execute_query("RETURN 1 AS one", database_=DATABASE)
            return True
        except Exception:
            return False

    def set_password(self) -> bool:
        """At the first start of a fresh store: the initial password is "neo4j" and must be
        changed; this changes it to the slot's password over Bolt, as a parameter (never on a
        command line). True when done (or already done)."""
        from neo4j import GraphDatabase
        from neo4j.exceptions import AuthError

        # The initial password first: a wrong password counts towards Neo4j's sign-in limit
        # (3 failures lock the user for 5 s), so the slot's own is tried only when the initial
        # one is refused, that is when it was already changed.
        try:
            with GraphDatabase.driver(BOLT_URI, auth=(USER, DEFAULT_PASSWORD), connection_timeout=5,
                                      notifications_min_severity="OFF") as first:
                with first.session(database="system") as session:
                    session.run("ALTER CURRENT USER SET PASSWORD FROM $old TO $new",
                                old=DEFAULT_PASSWORD, new=self.password).consume()
        except AuthError:
            return self.ping()
        except Exception as exc:  # not listening yet, or still starting
            log_event("password_not_set", "debug", exception=type(exc).__name__)
            return False
        log_event("password_set")
        return self.ping()

    # ------------------------------------------------------------------ steps 3, 4 and 6

    def create_indexes(self, labels: list[str], timeout: float) -> None:
        """Step 3: a uniqueness constraint (and so an index) on id for every label and for
        :Build, an index on :Build(buildId); then wait until every index is online. Labels were
        checked against ^[A-Z][A-Za-z0-9]*$ (assignment.py)."""
        for label in labels + ["Build"]:
            self.driver.execute_query(f"CREATE CONSTRAINT IF NOT EXISTS FOR (n:`{label}`) REQUIRE n.id IS UNIQUE",
                                      database_=DATABASE)
        self.driver.execute_query("CREATE INDEX IF NOT EXISTS FOR (n:Build) ON (n.buildId)", database_=DATABASE)
        deadline = time.monotonic() + timeout
        while True:
            records = self.driver.execute_query("SHOW INDEXES YIELD state WHERE state <> 'ONLINE' RETURN count(*) AS c",
                                                database_=DATABASE).records
            if records[0]["c"] == 0:
                return
            if time.monotonic() > deadline:
                raise TimeoutError("indexes")
            time.sleep(0.2)

    def fastrp(self, labels: list[str], *, dimension: int, seed: int) -> int:
        """Step 4: gds.fastRP.write once, fixed seed, concurrency 1, on a native projection of
        every label and relationship type, undirected (branch 40's measured configuration).
        Returns the number of node properties written."""
        if not labels:
            return 0
        self.driver.execute_query(
            "CALL gds.graph.project($g, $labels, {ALL: {type: '*', orientation: 'UNDIRECTED'}}) "
            "YIELD nodeCount RETURN nodeCount", {"g": LOAD_GRAPH, "labels": labels}, database_=DATABASE)
        try:
            config = {"embeddingDimension": dimension, "randomSeed": seed, "concurrency": 1, "writeConcurrency": 1,
                      "writeProperty": FASTRP_PROPERTY, "iterationWeights": [0.0, 1.0, 1.0]}
            record = self.driver.execute_query(
                "CALL gds.fastRP.write($g, $cfg) YIELD nodePropertiesWritten RETURN nodePropertiesWritten",
                {"g": LOAD_GRAPH, "cfg": config}, database_=DATABASE).records[0]
            return int(record["nodePropertiesWritten"])
        finally:
            self.drop_graph(LOAD_GRAPH)

    def build_identity(self) -> list[dict]:
        """Every :Build node, as the four values the assignment names."""
        records = self.driver.execute_query(
            "MATCH (b:Build) RETURN b.buildId AS build_id, b.projection AS projection, "
            "b.wallScope AS wall_scope, b.region AS region LIMIT 2", database_=DATABASE).records
        return [dict(r) for r in records]

    def write_refused(self) -> bool:
        """After the read-only restart: a write is refused by the database itself."""
        from neo4j.exceptions import Neo4jError

        try:
            self.driver.execute_query("CREATE (:IfpWriteProbe)", database_=DATABASE)
        except Neo4jError as error:
            return "ReadOnly" in (error.code or "") or "WriteOnReadOnly" in (error.code or "")
        return False

    # ------------------------------------------------------------------ a call of /v1/run

    def run(self, statements: tuple[str, ...], parameters: dict, *, timeout: float, run_id: str,
            max_bytes: int) -> tuple[list[str], list[list]]:
        """Run the statements in ONE read transaction with a server-side timeout; the rows of
        the last statement are the answer. Raises the exceptions of this module."""
        from neo4j import READ_ACCESS
        from neo4j.exceptions import DriverError, Neo4jError

        try:
            with self.driver.session(database=DATABASE, default_access_mode=READ_ACCESS) as session:
                tx = session.begin_transaction(metadata={"ifp_run": run_id}, timeout=timeout)
                try:
                    for statement in statements[:-1]:
                        tx.run(statement, parameters).consume()
                    result = tx.run(statements[-1], parameters)
                    columns = list(result.keys())
                    rows, size = [], 2
                    for record in result:
                        row = [to_json_value(v) for v in record.values()]
                        size += len(json.dumps(row, separators=(",", ":"))) + 1
                        if size > max_bytes:
                            raise ResultTooLarge()
                        rows.append(row)
                finally:
                    tx.close()   # a read transaction: rolled back, nothing to commit
        except (ResultTooLarge, ResultNotScalar):
            raise
        except Neo4jError as error:
            raise classify(error) from None
        except DriverError as error:
            raise RunFailed(type(error).__name__) from None
        return columns, rows

    def transactions_of(self, run_id: str) -> list[str]:
        """The ids of the running transactions a call of the supervisor opened."""
        records = self.driver.execute_query(
            "SHOW TRANSACTIONS YIELD transactionId, metaData WHERE metaData.ifp_run = $id RETURN transactionId",
            {"id": run_id}, database_=DATABASE).records
        return [r["transactionId"] for r in records]

    def terminate(self, run_id: str) -> int:
        ids = self.transactions_of(run_id)
        if ids:
            self.driver.execute_query("TERMINATE TRANSACTIONS $ids", {"ids": ids}, database_=DATABASE)
        return len(ids)

    # ------------------------------------------------------------------ projections

    def drop_graph(self, name: str) -> None:
        self.driver.execute_query("CALL gds.graph.drop($g, false) YIELD graphName RETURN graphName",
                                  {"g": name}, database_=DATABASE)

    def graph_exists(self, name: str) -> bool:
        records = self.driver.execute_query("CALL gds.graph.exists($g) YIELD exists RETURN exists",
                                            {"g": name}, database_=DATABASE).records
        return bool(records and records[0]["exists"])
