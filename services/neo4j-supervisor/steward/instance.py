"""One steward instance (a or b): its state, the steward load sequence and the drain
(api/neo4j-supervisor.md, section 5a).

The loader of the copy (services/steward-loader, api/jobs.md section 7) writes each new copy into
the sub-path of the standby instance as copy.tmp/ and renames it to copy/ when complete, with
stamp.json written last. This instance mounts its sub-path read-only at COPY_DIR. One thread runs
step() every COPY_POLL_SECONDS; when copy/stamp.json carries a later loaded_at than the copy held:

    -  draining: no new query is admitted; running ones end (at most the transaction timeout)
    1  check the stamp: valid, and role = STEWARD_COPY_ROLE. A copy stamped by the other role is
       refused: state failed, reason copy_role_mismatch, nothing imported, and the copy held before
       is not served either (review r5 M5: the all-walls copy can never reach a data steward)
    2  import with one thread from the copy folder (the data volume emptied first); a new random
       password
    3  start writable on the loopback address
    4  indexes on id per label, online; every relationship gets the ids of its two ends (_start,
       _end), so an answer can name them (the result rule of steward-query reads them)
    5  read-only: stop, server.databases.read_only=neo4j, start
    6  check the load stamp: exactly one :LoadStamp whose role, loadedAt, batch and recordedUpTo
       equal stamp.json; and the row counts of stamp.json
    7  ready

A failure at any step leaves the instance failed with Neo4j stopped and its data deleted (no half
copy is ever served). While ready, the :LoadStamp check is repeated every NEO4J_CHECK_SECONDS.

The copy's files: nodes_<Label>.csv and rels_<TYPE>.csv (generated/graph/steward.export.json,
generated-layout.md 7.3), nodes_LoadStamp.csv among them.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import threading
import time

from ifp_common.clock import now, ts
from ifp_common.logging import log_event

from .neo4j_process import Neo4jFailed, Neo4jProcess
from .settings import Settings

IDLE, DRAINING, LOADING, READY, FAILED = "idle", "draining", "loading", "ready", "failed"
STAMP_VERSION = 1
LABEL = re.compile(r"^[A-Z][A-Za-z0-9]{0,62}$")
REL_TYPE = re.compile(r"^[A-Z][A-Z0-9_]{0,62}$")
NODE_FILE = re.compile(r"^nodes_([A-Z][A-Za-z0-9]{0,62})\.csv$")
REL_FILE = re.compile(r"^rels_([A-Z][A-Z0-9_]{0,62})\.csv$")
TIME = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?Z$")
BATCH = re.compile(r"^bat_[0-9a-f]{32}$")
STAMP_LABEL = "LoadStamp"


class StampRefused(Exception):
    def __init__(self, reason: str, detail: str = ""):
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason, self.detail = reason, detail


def read_stamp(folder: str) -> dict:
    """copy/stamp.json, its shape checked (not yet its role). Raises StampRefused."""
    try:
        with open(os.path.join(folder, "stamp.json"), "rb") as handle:
            stamp = json.loads(handle.read(1 << 20))
    except (OSError, ValueError):
        raise StampRefused("stamp_check_failed", "unreadable") from None
    if not isinstance(stamp, dict) or stamp.get("version") != STAMP_VERSION:
        raise StampRefused("stamp_check_failed", "version")
    if stamp.get("role") not in ("steward_ro", "steward_allwalls"):
        raise StampRefused("stamp_check_failed", "role")
    if not isinstance(stamp.get("loaded_at"), str) or not TIME.fullmatch(stamp["loaded_at"]):
        raise StampRefused("stamp_check_failed", "loaded_at")
    if not (stamp.get("batch") is None or (isinstance(stamp["batch"], str) and BATCH.fullmatch(stamp["batch"]))):
        raise StampRefused("stamp_check_failed", "batch")
    if not (stamp.get("recorded_up_to") is None or (isinstance(stamp["recorded_up_to"], str)
                                                    and TIME.fullmatch(stamp["recorded_up_to"]))):
        raise StampRefused("stamp_check_failed", "recorded_up_to")
    counts = stamp.get("row_counts")
    if not isinstance(counts, dict) or not all(
            isinstance(k, str) and (LABEL.fullmatch(k) or REL_TYPE.fullmatch(k))
            and isinstance(v, int) and not isinstance(v, bool) and v >= 0 for k, v in counts.items()):
        raise StampRefused("stamp_check_failed", "row_counts")
    return stamp


def copy_files(folder: str, stamp: dict) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """The node and relationship files of the copy; each must have its row count in the stamp."""
    nodes, rels = [], []
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        if name == "stamp.json":
            continue
        if os.path.islink(path) or not os.path.isfile(path):
            raise StampRefused("stamp_check_failed", "not_a_file")
        node, rel = NODE_FILE.fullmatch(name), REL_FILE.fullmatch(name)
        if node:
            nodes.append((node.group(1), name))
        elif rel:
            rels.append((rel.group(1), name))
        else:
            raise StampRefused("stamp_check_failed", "unknown_file")
    names = {label for label, _ in nodes} | {rtype for rtype, _ in rels}
    if STAMP_LABEL not in {label for label, _ in nodes}:
        raise StampRefused("stamp_check_failed", "no_stamp_node")
    if names != set(stamp["row_counts"]) | {STAMP_LABEL}:
        raise StampRefused("stamp_check_failed", "row_counts_files")
    return nodes, rels


class Instance:
    def __init__(self, settings: Settings, *, process: Neo4jProcess | None = None, driver_factory=None):
        self.settings = settings
        self.copy_folder = os.path.join(settings.copy_dir, "copy")
        self.process = process or Neo4jProcess(
            settings.slot_data_dir, heap_mb=settings.neo4j_heap_mb, pagecache_mb=settings.neo4j_pagecache_mb,
            tx_memory_mb=settings.steward_tx_memory_mb, timeout_seconds=settings.query_timeout_seconds,
            import_heap_mb=settings.neo4j_import_heap_mb, margin_seconds=settings.run_margin_seconds)
        self.driver_factory = driver_factory or default_driver
        self.driver = None
        self._lock = threading.Lock()
        self._idle = threading.Condition(self._lock)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.state = IDLE
        self.load_step: int | None = None
        self.in_flight = 0
        self.load_stamp: dict | None = None     # the stamp of the copy served
        self.reason: str | None = None
        self.tried: str | None = None           # loaded_at of the last copy tried (not tried again)
        self.since = ts(now())
        self.last_check_at: str | None = None
        self._next_check = 0.0

    # -------------------------------------------------------------- the HTTP side

    def snapshot(self) -> dict:
        with self._lock:
            stamp = None
            if self.load_stamp is not None:
                stamp = {k: self.load_stamp.get(k) for k in ("role", "loaded_at", "batch", "recorded_up_to")}
            return {"mode": self.settings.neo4j_mode, "state": self.state, "load_step": self.load_step,
                    "reason": self.reason, "generation": None, "build_id": None, "projection": None,
                    "wall_scope": None, "region": self.settings.ifp_region, "since": self.since,
                    "last_check_at": self.last_check_at, "load_stamp": stamp}

    @contextlib.contextmanager
    def admitted(self):
        """Hold one query place: (driver, the stamp's loaded_at), or None when not admitted now."""
        with self._lock:
            held = None
            if self.state == READY and self.driver is not None and self.load_stamp is not None:
                self.in_flight += 1
                held = (self.driver, self.load_stamp["loaded_at"])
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
            self._stop.wait(self.settings.copy_poll_seconds)

    def waiting_copy(self) -> str | None:
        """loaded_at of a complete copy newer than the one held and not tried yet, else None."""
        try:
            with open(os.path.join(self.copy_folder, "stamp.json"), "rb") as handle:
                loaded_at = json.loads(handle.read(1 << 20)).get("loaded_at")
        except (OSError, ValueError, AttributeError):
            return None
        if not isinstance(loaded_at, str):
            return None
        held = self.load_stamp["loaded_at"] if self.load_stamp else ""
        if loaded_at <= held or loaded_at == self.tried:
            return None
        return loaded_at

    def step(self) -> None:
        """One round: a dead server makes the instance failed; a newer copy is loaded; while ready
        the load stamp is checked again every NEO4J_CHECK_SECONDS."""
        with self._lock:
            if self.state == READY and not self.process.alive():
                self._fail("child_exited")
        if self.waiting_copy() is not None:
            self.reload()
            return
        if self.state == READY and time.monotonic() >= self._next_check:
            self._next_check = time.monotonic() + self.settings.neo4j_check_seconds
            try:
                check_stamp(self.driver, self.load_stamp, self.settings.role)
                with self._lock:
                    self.last_check_at = ts(now())
            except (StampRefused, Neo4jFailed):
                with self._lock:
                    self._fail("stamp_check_failed")
                log_event("steward_stamp_check_failed", "error")

    def _fail(self, reason: str) -> None:  # with the lock held
        self.state, self.reason, self.since = FAILED, reason, ts(now())
        self.load_step = None

    # -------------------------------------------------------------- the load sequence

    def reload(self) -> None:
        folder = self.copy_folder
        try:
            stamp = read_stamp(folder)
        except StampRefused as why:
            self.tried = self.waiting_copy()
            log_event("steward_copy_unreadable", "error", detail=why.detail)
            return
        self.tried = stamp["loaded_at"]
        log_event("steward_load_started", loaded_at=stamp["loaded_at"], batch=stamp.get("batch"))
        self.drain()
        self._close_driver()
        self.process.wipe()
        with self._lock:
            self.state, self.reason, self.since, self.load_stamp, self.load_step = LOADING, None, ts(now()), None, 1
        started = time.monotonic()
        try:
            if stamp["role"] != self.settings.role:                                    # 1
                raise StampRefused("copy_role_mismatch")
            nodes, rels = copy_files(folder, stamp)
            self._sequence(folder, stamp, nodes, rels)
        except StampRefused as refused:
            self._abandon(refused.reason)
            log_event("steward_copy_refused", "error", reason=refused.reason, detail=refused.detail,
                      loaded_at=stamp["loaded_at"])
        except Neo4jFailed as failed:
            self._abandon("load_failed")
            log_event("steward_load_failed", "error", step=failed.step, loaded_at=stamp["loaded_at"])
        else:
            with self._lock:
                self.state, self.load_stamp, self.since, self.load_step = READY, stamp, ts(now()), 7
                self.last_check_at = ts(now())
            self._next_check = time.monotonic() + self.settings.neo4j_check_seconds
            log_event("steward_load_ready", loaded_at=stamp["loaded_at"], seconds=round(time.monotonic() - started, 1))

    def _abandon(self, reason: str) -> None:
        self._close_driver()
        self.process.wipe()
        with self._lock:
            self._fail(reason)

    def drain(self) -> None:
        """No new query; wait for the running ones (they end within the transaction timeout)."""
        with self._lock:
            if self.state != READY:
                return
            self.state, self.since = DRAINING, ts(now())
            deadline = time.monotonic() + self.settings.query_timeout_seconds + self.settings.run_margin_seconds
            while self.in_flight > 0 and time.monotonic() < deadline:
                self._idle.wait(0.5)

    def _set_step(self, number: int) -> None:
        with self._lock:
            self.load_step = number

    def _sequence(self, folder: str, stamp: dict, nodes, rels) -> None:
        process = self.process
        self._set_step(2)
        process.import_full(folder, nodes, rels)                                       # 2
        password = secrets.token_urlsafe(32)        # per load, in memory only
        process.set_password(password)
        self._set_step(3)
        process.start(read_only=False)                                                 # 3
        self.driver = self.driver_factory(password)
        process.wait_until(lambda: bolt_ready(self.driver), self.settings.neo4j_start_timeout_seconds)
        self._set_step(4)
        create_indexes(self.driver, [label for label, _ in nodes])                     # 4
        name_relationship_ends(self.driver)
        self._close_driver()
        self._set_step(5)
        process.stop()                                                                 # 5
        process.start(read_only=True)
        self.driver = self.driver_factory(password)
        process.wait_until(lambda: bolt_ready(self.driver), self.settings.neo4j_start_timeout_seconds)
        self._set_step(6)
        check_stamp(self.driver, stamp, self.settings.role)                            # 6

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
                                      notifications_min_severity="OFF",   # as the slot's supervisor (graph.py):
                                      user_agent="ifp-steward-supervisor")  # no warning per check (JWL-08)


def bolt_ready(driver) -> bool:
    try:
        driver.verify_connectivity()
        with driver.session(database="neo4j") as session:
            session.run("RETURN 1").consume()
        return True
    except Exception:
        return False


def create_indexes(driver, labels: list[str]) -> None:
    """Step 4: an index on id per label, then wait until every index is online."""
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


def name_relationship_ends(driver) -> None:
    """Step 4, while writable: every relationship carries the record ids of its ends."""
    try:
        with driver.session(database="neo4j") as session:
            session.run("MATCH (a)-[r]->(b) SET r._start = a.id, r._end = b.id").consume()
    except Exception as exc:
        raise Neo4jFailed("relationship_ends", type(exc).__name__) from None


def check_stamp(driver, stamp: dict, role: str) -> None:
    """Step 6: the graph holds exactly the copy stamp.json describes, stamped with own role."""
    try:
        with driver.session(database="neo4j", default_access_mode="READ") as session:
            stamps = session.run("MATCH (s:LoadStamp) RETURN s.role AS role, toString(s.loadedAt) AS loaded_at, "
                                 "s.batch AS batch, toString(s.recordedUpTo) AS recorded_up_to").data()
            counts = {}
            for name in stamp["row_counts"]:
                if LABEL.fullmatch(name) and not REL_TYPE.fullmatch(name):
                    counts[name] = session.run(f"MATCH (n:`{name}`) RETURN count(n) AS c").single()["c"]
                elif REL_TYPE.fullmatch(name) and not LABEL.fullmatch(name):
                    counts[name] = session.run(f"MATCH ()-[r:`{name}`]->() RETURN count(r) AS c").single()["c"]
                else:   # a one-word upper-case name could be either: count both kinds
                    counts[name] = (session.run(f"MATCH (n:`{name}`) RETURN count(n) AS c").single()["c"]
                                    + session.run(f"MATCH ()-[r:`{name}`]->() RETURN count(r) AS c").single()["c"])
    except Exception as exc:
        raise Neo4jFailed("stamp_check", type(exc).__name__) from None
    if len(stamps) != 1:
        raise StampRefused("stamp_check_failed", "stamp_count")
    found = stamps[0]
    if found["role"] != role or found["role"] != stamp["role"]:
        raise StampRefused("stamp_check_failed", "role")
    if not same_time(found["loaded_at"], stamp["loaded_at"]) or found["batch"] != stamp.get("batch") \
            or not same_time(found["recorded_up_to"], stamp.get("recorded_up_to")):
        raise StampRefused("stamp_check_failed", "stamp")
    if counts != dict(stamp["row_counts"]):
        raise StampRefused("stamp_check_failed", "row_counts")


def same_time(neo4j_text: str | None, stamp_text: str | None) -> bool:
    """Neo4j writes 2026-12-25T12:00:00Z; the stamp may carry fractions."""
    if neo4j_text is None or stamp_text is None:
        return neo4j_text is None and stamp_text is None

    def norm(text: str) -> str:
        text = text.replace("+00:00", "Z")
        if "." in text:
            head, frac = text[:-1].split(".", 1)
            frac = frac.rstrip("0")
            text = f"{head}.{frac}Z" if frac else f"{head}Z"
        return text
    return norm(neo4j_text) == norm(stamp_text)
