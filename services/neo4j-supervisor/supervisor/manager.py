"""The slot's state, the assignment file, the load sequence and the projection sweeper
(drawing 07, "Slot supervisor, slot mode").

One thread runs step() every SLOT_POLL_SECONDS: it looks at the assignment file, runs the load
sequence for a new generation, re-checks :Build every NEO4J_PROBE_SECONDS while ready, and
restarts a failed server with back-off (1 s, doubling to 30 s). A second thread runs the
sweeper. The HTTP side reads snapshot() and admits a call only in state "ready".

The load sequence; nothing is admitted before step 7:
  1 neo4j-admin database import full (CSV sorted by id, one thread)
  2 start writable on the loopback address; set the slot's password
  3 constraints and indexes, wait until online
  4 gds.fastRP.write (fixed seed, concurrency 1)
  5 stop, set server.databases.read_only, start again (Community: only by restart)
  6 check :Build (exactly one, equal to the assignment) and that a write is refused
  7 ready
A newer assignment that arrives during the load ends it at once.

A server that dies after a complete load is started again read-only from its store (step 5's
start and step 6), without a new import. A freed slot (state idle, or no file) stops the JVM and
deletes its data volume, transaction logs and log files: a spare runs no JVM until loaded.
"""

from __future__ import annotations

import threading
import time

from ifp_common.clock import now, ts
from ifp_common.logging import log_event

from . import assignment as assignment_module
from .assignment import Assignment
from .graph import Graph
from .neo4j_process import LoadError, Neo4jProcess
from .settings import Settings

IDLE, STARTING, READY, INVALID, FAILED = "idle", "starting", "ready", "assignment_invalid", "failed"
BACKOFF_FIRST, BACKOFF_MAX = 1.0, 30.0
PROBE_ERRORS_TO_FAIL = 3


class Superseded(Exception):
    """A newer assignment arrived (or the supervisor stops) while a load or start ran."""


class Manager:
    def __init__(self, settings: Settings, *, process: Neo4jProcess | None = None, graph_factory=None):
        self.settings = settings
        self.process = process or Neo4jProcess(
            data_dir=settings.slot_data_dir, neo4j_home=settings.neo4j_home,
            conf_template=settings.neo4j_conf_template, heap_mb=settings.neo4j_heap_mb,
            pagecache_mb=settings.neo4j_pagecache_mb, import_heap_mb=settings.neo4j_import_heap_mb,
            import_off_heap_mb=settings.neo4j_import_off_heap_mb, cpuset=settings.neo4j_cpuset,
            import_timeout=settings.neo4j_import_timeout_seconds)
        self.graph_factory = graph_factory or (lambda password: Graph(password, pool_max=settings.neo4j_pool_max))
        self.graph = None
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self.state = IDLE
        self.reason: str | None = None
        self.load_step: int | None = None
        self.generation = 0                     # the generation acted on last (no file: 0)
        self.current: Assignment | None = None  # the valid assignment of that generation
        self.loaded = False                     # its load reached step 7: the store is complete
        self.since = ts(now())
        self.last_probe_at: str | None = None
        self.projections: dict[str, float] = {}  # per-request graph name -> monotonic time made
        self._signature = None
        self._stale_logged: int | None = None
        self._next_probe = 0.0
        self._probe_errors = 0
        self._backoff = BACKOFF_FIRST
        self._retry_at = 0.0

    # ------------------------------------------------------------------ read side

    def snapshot(self) -> dict:
        """GET /v1/status: no password and no data."""
        with self._lock:
            a = self.current if self.state != INVALID else None
            return {
                "mode": "slot", "engine": "neo4j", "state": self.state, "reason": self.reason,
                "load_step": self.load_step, "generation": self.generation,
                "build_id": a.build_id if a else None,
                "projection": a.projection if a else None,
                "wall_scope": a.wall_scope if a else None,
                "region": self.settings.ifp_region,
                "since": self.since, "last_probe_at": self.last_probe_at,
                "open_projections": len(self.projections),
            }

    def serving(self, generation: int):
        """The Bolt client while the slot is ready for this generation, else None."""
        with self._lock:
            if self.state == READY and self.generation == generation:
                return self.graph
            return None

    def _set(self, state: str, reason: str | None = None) -> None:
        with self._lock:
            changed = state != self.state or reason != self.reason
            if changed:
                self.since = ts(now())
            self.state, self.reason = state, reason
        if changed:
            log_event("endpoint_state", state=state, reason=reason, generation=self.generation, step=self.load_step)

    # ------------------------------------------------------------------ threads

    def start(self) -> None:
        for name, target in (("slot-manager", self._run), ("projection-sweeper", self._sweep_loop)):
            thread = threading.Thread(target=target, name=name, daemon=True)
            thread.start()
            self._threads.append(thread)

    def shutdown(self) -> None:
        """Stop the threads and the JVM (SIGTERM, then SIGKILL)."""
        self._stop.set()
        for thread in self._threads:
            thread.join(5)
        self._close_graph()
        self.process.stop()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.step()
            except Exception as exc:  # the watcher never dies
                log_event("manager_error", "error", exception=type(exc).__name__)
            self._stop.wait(self.settings.slot_poll_seconds)

    def _sweep_loop(self) -> None:
        while not self._stop.wait(self.settings.neo4j_sweep_seconds):
            try:
                self.sweep()
            except Exception as exc:
                log_event("sweeper_error", "error", exception=type(exc).__name__)

    def step(self) -> None:
        """One round: look at the file, then keep the server healthy."""
        self._look_at_file()
        if self.state == READY:
            if not self.process.alive():
                log_event("child_exited", "warning", exit_code=self.process.exit_code())
                self._fail("child_exited")
            elif time.monotonic() >= self._next_probe:
                self._probe_while_ready()
        elif self.current is not None and self.state in (FAILED, STARTING) and time.monotonic() >= self._retry_at:
            if self.loaded and self.process.has_store() and self.process.is_read_only_conf():
                self._restart()
            else:
                self._load(self.current)

    # ------------------------------------------------------------------ the assignment file

    def _file_changed(self) -> bool:
        return assignment_module.signature(self.settings.slot_dir) != self._signature

    def _look_at_file(self) -> None:
        sig = assignment_module.signature(self.settings.slot_dir)
        if sig == self._signature:
            return
        self._signature = sig
        try:
            document = assignment_module.read(self.settings.slot_dir)
            if document is None:
                # No file means idle. Later the builder removes the file when it retires a build:
                # the slot is freed, the generation is kept, so an older file that comes back is
                # still stale.
                if self.state != IDLE or self.current is not None:
                    log_event("assignment_removed", generation=self.generation)
                    self._free()
                return
            generation = assignment_module.generation_of(document)
            if generation is not None and generation <= self.generation:
                if self._stale_logged != generation:
                    log_event("assignment_stale", "warning", generation=generation, acted=self.generation)
                    self._stale_logged = generation
                return
            new = assignment_module.validate(document, slot_no=self.settings.slot_number,
                                             region=self.settings.ifp_region, slot_dir=self.settings.slot_dir)
        except assignment_module.Invalid as invalid:
            log_event("assignment_invalid", "warning", check=invalid.check, generation=invalid.generation)
            self._stop_serving()
            self._wipe()
            with self._lock:
                if invalid.generation is not None:
                    self.generation = max(self.generation, invalid.generation)
                self.current = None
                self.load_step = None
            self._set(INVALID, "assignment_invalid")
            return
        log_event("assignment_new", **new.public())
        self._repoint(new)

    def _stop_serving(self) -> None:
        """From this moment no call is admitted; then the server is stopped."""
        with self._lock:
            if self.state == READY:
                self.state = STARTING
        self._close_graph()
        self.process.stop()

    def _wipe(self) -> None:
        with self._lock:
            self.loaded = False
            self.projections.clear()   # the GDS catalog lives in the JVM: gone with it
        self.process.wipe()

    def _free(self) -> None:
        self._stop_serving()
        self._wipe()
        with self._lock:
            self.current = None
            self.load_step = None
            self.last_probe_at = None
        self._set(IDLE)

    def _repoint(self, new: Assignment) -> None:
        self._stop_serving()
        self._wipe()
        with self._lock:
            self.generation = new.generation
            self.current = new if new.state == "assigned" else None
            self.last_probe_at = None
            self.load_step = None
        self._backoff = BACKOFF_FIRST
        if new.state == "idle":
            self._set(IDLE)
            return
        self._load(new)

    # ------------------------------------------------------------------ the load sequence

    def _at(self, step: int) -> None:
        if self._stop.is_set() or self._file_changed():
            raise Superseded()
        with self._lock:
            self.load_step = step
        log_event("load_step", step=step, generation=self.generation)

    def _wait_ready(self, graph, step: int, *, first_start: bool) -> None:
        """Until the server answers with the slot's password (at the first start: after setting
        it), within NEO4J_START_TIMEOUT_SECONDS."""
        deadline = time.monotonic() + self.settings.neo4j_start_timeout_seconds
        while time.monotonic() < deadline:
            if self._stop.is_set() or self._file_changed():
                raise Superseded()
            if not self.process.alive():
                raise LoadError(step, "child_exited")
            if (graph.set_password() if first_start else graph.ping()):
                return
            self._stop.wait(0.5)
        raise LoadError(step, "start_timeout")

    def _identity(self, graph) -> bool | None:
        """True: exactly one :Build node, equal to the assignment. False: anything else.
        None: no answer."""
        a = self.current
        try:
            rows = graph.build_identity()
        except Exception as exc:
            log_event("probe_error", "warning", exception=type(exc).__name__)
            return None
        want = {"build_id": a.build_id, "projection": a.projection, "wall_scope": a.wall_scope, "region": a.region}
        return len(rows) == 1 and rows[0] == want

    def _load(self, a: Assignment) -> None:
        self._set(STARTING)
        graph = None
        try:
            self._at(1)
            self.process.stop()
            self.process.wipe()
            self.process.run_import(a)
            self._at(2)
            self.process.start(read_only=False)
            graph = self.graph_factory(a.password)
            self._wait_ready(graph, 2, first_start=True)
            self._at(3)
            try:
                graph.create_indexes(a.labels, self.settings.neo4j_load_cypher_timeout_seconds)
            except Exception as exc:
                raise LoadError(3, type(exc).__name__) from None
            self._at(4)
            try:
                written = graph.fastrp(a.labels, dimension=self.settings.neo4j_fastrp_dimension,
                                       seed=self.settings.neo4j_fastrp_seed)
            except Exception as exc:
                raise LoadError(4, type(exc).__name__) from None
            log_event("fastrp_written", nodes=written)
            self._at(5)
            graph.close()
            graph = None
            self.process.stop()
            self.process.start(read_only=True)
            graph = self.graph_factory(a.password)
            self._wait_ready(graph, 5, first_start=False)
            self._at(6)
            identity = self._identity(graph)
            if identity is not True:
                raise LoadError(6, "identity_probe_failed")
            if not graph.write_refused():
                raise LoadError(6, "not_read_only")
            self._at(7)
        except Superseded:
            log_event("load_superseded", generation=self.generation, step=self.load_step)
            if graph is not None:
                graph.close()
            self.process.stop()
            with self._lock:
                self._retry_at = 0.0
            return
        except LoadError as error:
            log_event("load_failed", "warning", step=error.step, detail=error.detail, generation=self.generation)
            if graph is not None:
                graph.close()
            self._fail("identity_probe_failed" if error.detail == "identity_probe_failed" else "load_failed")
            return
        except Exception as exc:
            log_event("load_failed", "error", step=self.load_step, detail=type(exc).__name__, generation=self.generation)
            if graph is not None:
                graph.close()
            self._fail("load_failed")
            return
        with self._lock:
            self.graph = graph
            self.loaded = True
        self._ready()

    def _restart(self) -> None:
        """The server stopped after a complete load: start it again read-only from its store."""
        self._set(STARTING)
        a = self.current
        graph = None
        try:
            self.process.start(read_only=True)
            graph = self.graph_factory(a.password)
            self._wait_ready(graph, 5, first_start=False)
            if self._identity(graph) is not True:
                raise LoadError(6, "identity_probe_failed")
        except Superseded:
            if graph is not None:
                graph.close()
            self.process.stop()
            return
        except LoadError as error:
            log_event("restart_failed", "warning", step=error.step, detail=error.detail)
            if graph is not None:
                graph.close()
            self._fail("identity_probe_failed" if error.detail == "identity_probe_failed" else "child_exited")
            return
        with self._lock:
            self.graph = graph
        self._ready()

    def _ready(self) -> None:
        with self._lock:
            self.last_probe_at = ts(now())
            self.load_step = 7
        self._next_probe = time.monotonic() + self.settings.neo4j_probe_seconds
        self._probe_errors = 0
        self._backoff = BACKOFF_FIRST
        self._set(READY)

    def _probe_while_ready(self) -> None:
        """:Build re-checked every NEO4J_PROBE_SECONDS; a mismatch makes the state failed."""
        result = self._identity(self.graph)
        if result is True:
            with self._lock:
                self.last_probe_at = ts(now())
            self._probe_errors = 0
            self._next_probe = time.monotonic() + self.settings.neo4j_probe_seconds
            return
        if result is None:
            self._probe_errors += 1
            if self._probe_errors < PROBE_ERRORS_TO_FAIL:
                self._next_probe = time.monotonic() + 1.0
                return
        log_event("identity_probe_failed" if result is False else "probe_failed", "warning", generation=self.generation)
        self._fail("identity_probe_failed" if result is False else "probe_failed")

    def _close_graph(self) -> None:
        with self._lock:
            graph, self.graph = self.graph, None
        if graph is not None:
            graph.close()

    def _fail(self, reason: str) -> None:
        with self._lock:
            self.state = FAILED  # no call is admitted while the server is stopped
            self.projections.clear()
        self._close_graph()
        self.process.stop()
        self._retry_at = time.monotonic() + self._backoff
        self._backoff = min(self._backoff * 2, BACKOFF_MAX)
        self._set(FAILED, reason)

    def kill_child(self, reason: str) -> None:
        """A transaction could not be confirmed ended: the JVM is killed (that ends it), the
        state is failed, and the server is started again from its store after the back-off."""
        log_event("transaction_not_ended", "error")
        with self._lock:
            self.state = FAILED
            self.projections.clear()
        self.process.kill()
        self._close_graph()
        self._retry_at = time.monotonic() + self._backoff
        self._set(FAILED, reason)

    # ------------------------------------------------------------------ projections

    def track(self, name: str) -> None:
        with self._lock:
            self.projections[name] = time.monotonic()

    def untrack(self, name: str) -> None:
        with self._lock:
            self.projections.pop(name, None)

    def drop(self, graph, name: str) -> bool:
        """Drop one per-request projection; True when it is gone."""
        try:
            graph.drop_graph(name)
        except Exception as exc:
            log_event("projection_drop_failed", "warning", exception=type(exc).__name__)
            return False
        self.untrack(name)
        return True

    def sweep(self) -> int:
        """Drop every per-request projection older than the longest a call may last (the
        budget, the server's margin, the GDS lag and the time to confirm the end)."""
        limit = self.settings.wait_limit_seconds + self.settings.neo4j_confirm_seconds
        with self._lock:
            graph = self.graph if self.state == READY else None
            old = [n for n, made in self.projections.items() if time.monotonic() - made > limit]
        dropped = 0
        for name in old:
            if graph is not None and self.drop(graph, name):
                dropped += 1
                log_event("projection_swept")
        return dropped
