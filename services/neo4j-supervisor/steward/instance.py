"""One steward instance (a or b): its state, the steward load sequence and the drain.

The loader of the copy (services/steward-loader) writes each new copy into the folder of the
standby instance, loads/<load_id>/, stamp.json last (its presence means the copy is complete).
One thread here runs step() every STEWARD_POLL_SECONDS. When a complete copy newer than the one
served is there, the steward load sequence runs (drawing 07, steward route):

    0  the stamp file: version, role = this mode's role, cell, target = this instance, file
       names and checksums; a copy stamped with another role is refused (the loaders hold one
       credential each: steward_ro or steward_allwalls)
    -  drain: no new query is admitted; running ones end (at most the query timeout)
    1  import (sorted CSV, one thread)        2  start writable on loopback
    3  indexes on id per label, online       4  stop, read-only, start again
    5  check the load stamp in the graph: one :LoadStamp with the same role, load id and load
       time, and the node and relationship counts of the stamp file
    6  ready; the CSV files are deleted

A failure at any step leaves the instance "failed" with Neo4j stopped and its data deleted (no
half copy is ever served); the next copy is tried normally. The state is written to status.json
in the same folder, where the loader reads it to choose the standby, and served on
GET /v1/status, where steward-query reads it to choose the instance with the newer stamp.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import secrets
import shutil
import threading
import time

from ifp_common.clock import now, ts
from ifp_common.logging import log_event

from .neo4j_process import Neo4jFailed, Neo4jProcess
from .settings import Settings

EMPTY, LOADING, READY, FAILED = "empty", "loading", "ready", "failed"
STAMP_VERSION = 1
LOAD_ID = re.compile(r"^ld_\d{8}T\d{6}Z_[0-9a-f]{8}$")
LABEL = re.compile(r"^[A-Z][A-Za-z0-9]{0,62}$")
REL_TYPE = re.compile(r"^[A-Z][A-Z0-9_]{0,62}$")
FILE = re.compile(r"^[ne]_[a-z0-9_]{1,80}\.csv$")
TIME = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?Z$")
STAMP_LABEL, STAMP_FILE = "LoadStamp", "n_loadstamp.csv"


class StampRefused(Exception):
    def __init__(self, rule: str):
        super().__init__(rule)
        self.rule = rule


def sha256_of(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def read_stamp(folder: str, *, role: str, cell: str, instance: str) -> dict:
    """The stamp file of one copy, checked (step 0). Raises StampRefused."""
    try:
        with open(os.path.join(folder, "stamp.json"), "rb") as handle:
            stamp = json.loads(handle.read(1 << 20))
    except (OSError, ValueError):
        raise StampRefused("stamp_unreadable") from None
    if not isinstance(stamp, dict) or stamp.get("version") != STAMP_VERSION:
        raise StampRefused("stamp_version")
    if stamp.get("role") != role:
        raise StampRefused("stamp_role_not_own")
    if stamp.get("cell") != cell:
        raise StampRefused("stamp_cell")
    if stamp.get("target") != instance:
        raise StampRefused("stamp_target")
    load_id = stamp.get("load_id")
    if not isinstance(load_id, str) or not LOAD_ID.fullmatch(load_id) or os.path.basename(folder) != load_id:
        raise StampRefused("stamp_load_id")
    if not isinstance(stamp.get("loaded_at"), str) or not TIME.fullmatch(stamp["loaded_at"]):
        raise StampRefused("stamp_loaded_at")
    nodes, rels, sums = stamp.get("nodes"), stamp.get("relationships"), stamp.get("sha256")
    if not isinstance(nodes, dict) or not isinstance(rels, dict) or not isinstance(sums, dict):
        raise StampRefused("stamp_files")
    files = []
    for table, pattern in ((nodes, LABEL), (rels, REL_TYPE)):
        for name, entry in table.items():
            if not pattern.fullmatch(name) or not isinstance(entry, dict) or not FILE.fullmatch(str(entry.get("file"))):
                raise StampRefused("stamp_files")
            rows = entry.get("rows")
            if not isinstance(rows, int) or isinstance(rows, bool) or rows < 0:
                raise StampRefused("stamp_files")
            files.append(entry["file"])
    if STAMP_LABEL not in nodes or nodes[STAMP_LABEL]["file"] != STAMP_FILE or nodes[STAMP_LABEL]["rows"] != 1:
        raise StampRefused("stamp_node_missing")
    if len(set(files)) != len(files) or set(sums) != set(files):
        raise StampRefused("stamp_files")
    for name in files:
        path = os.path.join(folder, name)
        if not os.path.isfile(path) or os.path.islink(path) or sha256_of(path) != sums[name]:
            raise StampRefused("stamp_checksum")
    for key in ("node_count", "relationship_count"):
        if not isinstance(stamp.get(key), int) or isinstance(stamp.get(key), bool):
            raise StampRefused("stamp_counts")
    if stamp["node_count"] != sum(e["rows"] for e in nodes.values()) \
            or stamp["relationship_count"] != sum(e["rows"] for e in rels.values()):
        raise StampRefused("stamp_counts")
    return stamp


class Instance:
    def __init__(self, settings: Settings, *, process: Neo4jProcess | None = None, driver_factory=None):
        self.settings = settings
        self.load_dir = settings.steward_load_dir
        self.process = process or Neo4jProcess(
            settings.steward_data_dir, heap_mb=settings.neo4j_heap_mb, pagecache_mb=settings.neo4j_pagecache_mb,
            tx_memory_mb=settings.neo4j_tx_memory_mb, timeout_seconds=settings.steward_query_timeout_seconds,
            import_heap_mb=settings.neo4j_import_heap_mb)
        self.driver_factory = driver_factory or default_driver
        self.driver = None
        self._lock = threading.Lock()
        self._idle = threading.Condition(self._lock)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.state = EMPTY
        self.accepting = False
        self.in_flight = 0
        self.generation = 0
        self.load: dict | None = None        # the stamp of the copy served
        self.reason: str | None = None
        self.refused: set[str] = set()       # load ids refused or failed: not tried again
        self.since = ts(now())

    # -------------------------------------------------------------- the HTTP side

    def snapshot(self) -> dict:
        with self._lock:
            load = None
            if self.load is not None:
                load = {k: self.load[k] for k in ("load_id", "role", "loaded_at", "node_count", "relationship_count")}
            return {"mode": self.settings.supervisor_mode, "instance": self.settings.instance,
                    "role": self.settings.role, "state": self.state, "accepting": self.accepting,
                    "generation": self.generation, "load": load, "reason": self.reason, "since": self.since,
                    "in_flight": self.in_flight}

    @contextlib.contextmanager
    def admitted(self):
        """Hold one query slot; None when the instance does not admit queries now."""
        with self._lock:
            held = None
            if self.state == READY and self.accepting and self.driver is not None:
                self.in_flight += 1
                held = (self.driver, self.generation)
        if held is None:
            yield None
            return
        try:
            yield held
        finally:
            with self._lock:
                self.in_flight -= 1
                self._idle.notify_all()

    # -------------------------------------------------------------- the thread

    def start(self) -> None:
        self.write_status()
        self._thread = threading.Thread(target=self._run, name="steward-instance", daemon=True)
        self._thread.start()

    def shutdown(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(5)
        self._close_driver()
        self.process.stop()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.step()
            except Exception as exc:  # the thread never dies; the state says what happened
                log_event("instance_step_failed", "error", exception=type(exc).__name__)
            self._stop.wait(self.settings.steward_poll_seconds)

    def newest_copy(self) -> str | None:
        folder = os.path.join(self.load_dir, "loads")
        try:
            names = sorted(n for n in os.listdir(folder) if LOAD_ID.fullmatch(n))
        except OSError:
            return None
        current = self.load["load_id"] if self.load else ""
        for name in reversed(names):
            if name <= current:
                break
            if name in self.refused:
                continue
            if os.path.isfile(os.path.join(folder, name, "stamp.json")):
                return name
        return None

    def step(self) -> None:
        """One round: a newer complete copy is loaded; a dead server makes the instance failed."""
        with self._lock:
            if self.state == READY and not self.process.alive():
                self.state, self.accepting, self.reason, self.since = FAILED, False, "server_stopped", ts(now())
                log_event("steward_server_stopped", "error")
        name = self.newest_copy()
        if name is None:
            self.write_status()
            return
        self.reload(name)

    # -------------------------------------------------------------- the load sequence

    def reload(self, name: str) -> None:
        folder = os.path.join(self.load_dir, "loads", name)
        try:
            stamp = read_stamp(folder, role=self.settings.role, cell=self.settings.ifp_cell,
                               instance=self.settings.instance)
        except StampRefused as why:
            self.refused.add(name)
            log_event("steward_copy_refused", "error", load_id=name, rule=why.rule)
            self._remove(folder)
            with self._lock:
                self.reason = why.rule
            self.write_status()
            return
        log_event("steward_load_started", load_id=name)
        self.drain()
        with self._lock:
            self.state, self.reason, self.since, self.load = LOADING, None, ts(now()), None
            self.generation += 1
        self.write_status()
        self._close_driver()
        started = time.monotonic()
        try:
            self._sequence(folder, stamp)
        except (Neo4jFailed, StampRefused) as failure:
            rule = failure.step if isinstance(failure, Neo4jFailed) else failure.rule
            self.refused.add(name)
            self._close_driver()
            self.process.wipe()
            with self._lock:
                self.state, self.accepting, self.reason, self.since = FAILED, False, rule, ts(now())
            log_event("steward_load_failed", "error", load_id=name, step=rule)
        else:
            with self._lock:
                self.state, self.accepting, self.load, self.since = READY, True, stamp, ts(now())
            log_event("steward_load_ready", load_id=name, seconds=round(time.monotonic() - started, 1),
                      nodes=stamp["node_count"], relationships=stamp["relationship_count"])
        finally:
            self._remove(folder)
            self._remove_older(name)
            self.write_status()

    def drain(self) -> None:
        """No new query; wait for the running ones (they end within the query timeout)."""
        with self._lock:
            self.accepting = False
            deadline = time.monotonic() + self.settings.steward_drain_seconds
            while self.in_flight > 0 and time.monotonic() < deadline:
                self._idle.wait(0.5)

    def _sequence(self, folder: str, stamp: dict) -> None:
        process = self.process
        process.wipe()
        nodes = [(label, entry["file"]) for label, entry in sorted(stamp["nodes"].items())]
        rels = [(rtype, entry["file"]) for rtype, entry in sorted(stamp["relationships"].items())]
        process.import_full(folder, nodes, rels)                                       # 1
        password = secrets.token_urlsafe(32)        # per load, in memory only
        process.set_password(password)
        process.start(read_only=False)                                                 # 2
        self.driver = self.driver_factory(password)
        process.wait_until(lambda: bolt_ready(self.driver), self.settings.neo4j_start_timeout_seconds)
        create_indexes(self.driver, [label for label, _ in nodes])                     # 3
        self._close_driver()
        process.stop()                                                                 # 4
        process.start(read_only=True)
        self.driver = self.driver_factory(password)
        process.wait_until(lambda: bolt_ready(self.driver), self.settings.neo4j_start_timeout_seconds)
        check_stamp(self.driver, stamp, self.settings.role)                            # 5

    # -------------------------------------------------------------- files

    def write_status(self) -> None:
        """status.json beside the copies, for the loader (it chooses the standby from it)."""
        snap = self.snapshot()
        snap["updated_at"] = ts(now())
        path = os.path.join(self.load_dir, "status.json")
        try:
            with open(path + ".tmp", "w", encoding="utf-8") as handle:
                json.dump(snap, handle)
            os.replace(path + ".tmp", path)
        except OSError as exc:
            log_event("status_file_not_written", "warning", exception=type(exc).__name__)

    def _remove(self, folder: str) -> None:
        shutil.rmtree(folder, ignore_errors=True)

    def _remove_older(self, name: str) -> None:
        folder = os.path.join(self.load_dir, "loads")
        with contextlib.suppress(OSError):
            for other in os.listdir(folder):
                if LOAD_ID.fullmatch(other) and other < name:
                    shutil.rmtree(os.path.join(folder, other), ignore_errors=True)

    def _close_driver(self) -> None:
        driver, self.driver = self.driver, None
        if driver is not None:
            with contextlib.suppress(Exception):
                driver.close()


# ------------------------------------------------------------------ Neo4j, from the supervisor only


def default_driver(password: str):
    import neo4j

    return neo4j.GraphDatabase.driver("bolt://127.0.0.1:7687", auth=("neo4j", password),
                                      max_connection_pool_size=8, connection_timeout=5,
                                      user_agent="ifp-steward-supervisor")


def bolt_ready(driver) -> bool:
    try:
        driver.verify_connectivity()
        with driver.session(database="neo4j") as session:
            session.run("RETURN 1").consume()
        return True
    except Exception:
        return False


def create_indexes(driver, labels: list[str]) -> None:
    """Step 3: an index on id per label, then wait until every index is online."""
    try:
        with driver.session(database="neo4j") as session:
            for label in labels:
                if not LABEL.fullmatch(label):
                    raise Neo4jFailed("indexes", "label")
                session.run(f"CREATE INDEX steward_{label.lower()}_id IF NOT EXISTS FOR (n:`{label}`) ON (n.id)").consume()
            session.run("CALL db.awaitIndexes(300)").consume()
    except Neo4jFailed:
        raise
    except Exception as exc:
        raise Neo4jFailed("indexes", type(exc).__name__) from None


def check_stamp(driver, stamp: dict, role: str) -> None:
    """Step 5: the graph holds exactly the copy the stamp file describes, stamped with own role."""
    try:
        with driver.session(database="neo4j", default_access_mode="READ") as session:
            stamps = session.run("MATCH (s:LoadStamp) RETURN s.role AS role, s.load_id AS load_id, "
                                 "toString(s.loaded_at) AS loaded_at").data()
            nodes = session.run("MATCH (n) RETURN count(n) AS c").single()["c"]
            rels = session.run("MATCH ()-[r]->() RETURN count(r) AS c").single()["c"]
    except Exception as exc:
        raise Neo4jFailed("stamp_check", type(exc).__name__) from None
    if len(stamps) != 1:
        raise StampRefused("graph_stamp_count")
    found = stamps[0]
    if found["role"] != role or found["role"] != stamp["role"]:
        raise StampRefused("graph_stamp_role")
    if found["load_id"] != stamp["load_id"] or not same_time(found["loaded_at"], stamp["loaded_at"]):
        raise StampRefused("graph_stamp_load")
    if nodes != stamp["node_count"] or rels != stamp["relationship_count"]:
        raise StampRefused("graph_counts")


def same_time(neo4j_text: str | None, stamp_text: str) -> bool:
    """Neo4j writes 2026-12-25T12:00:00Z; the stamp may carry fractions."""
    if not isinstance(neo4j_text, str):
        return False
    def norm(text: str) -> str:
        text = text.replace("+00:00", "Z")
        if "." in text:
            head, frac = text[:-1].split(".", 1)
            frac = frac.rstrip("0")
            text = f"{head}.{frac}Z" if frac else f"{head}Z"
        return text
    return norm(neo4j_text) == norm(stamp_text)
