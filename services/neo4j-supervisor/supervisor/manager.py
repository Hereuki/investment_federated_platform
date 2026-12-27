"""The slot's state, the assignment file, the load sequence and the projection sweeper
(api/neo4j-supervisor.md, sections 5, 6.1 and 8).

One thread runs step() every SLOT_POLL_SECONDS: it looks at the assignment file, runs the load
sequence for a new generation, checks :Build again every NEO4J_CHECK_SECONDS while ready, and
starts a server that died again (read-only, from its data volume) with back-off, 1 s doubling to
30 s. A second thread runs the sweeper every SWEEP_SECONDS. The HTTP side reads snapshot() and
admits a call only in state "ready".

The load sequence; nothing is admitted before step 7:
  1 import (one thread) from export/, then the initial password
  2 start writable on the loopback address
  3 the export plan's constraints, online
  4 gds.fastRP.write with the export plan's settings
  5 stop, server.databases.read_only=neo4j, start again
  6 :Build equals the assignment's six values; a write is refused as read-only
  7 ready
A step that fails: state failed, reason load_failed, load_step = that step, Neo4j stopped and the
data volume emptied; not retried (the builder's publish fails). A newer assignment that arrives
during the load ends it at once.

After step 7 the resume marker (resume.py) is written into the data volume. A restart of the
container keeps the build (CPS-27): for the first generation seen after a start, an `assigned` file
that passes every check but export/ (deleted by the builder after step 7), with export/ absent, a
store on the data volume and a marker equal to the assignment, is resumed: no import, steps 5 and 6
(the read-only start from the data volume and the :Build check), then ready. Every other case is
validated as before.
"""

from __future__ import annotations

import datetime
import threading
import time

from ifp_common.clock import now, ts
from ifp_common.logging import log_event

from . import assignment as assignment_module
from . import graph as graph_module
from . import resume as resume_module
from .assignment import Assignment
from .graph import Graph
from .neo4j_process import STEP5_GRACE_SECONDS, LoadError, Neo4jProcess
from .release import Release
from .settings import Settings

IDLE, LOADING, READY, INVALID, FAILED = "idle", "loading", "ready", "assignment_invalid", "failed"
BACKOFF_FIRST, BACKOFF_MAX = 1.0, 30.0
CONF_TEMPLATE = "/opt/ifp/neo4j-slot/neo4j.conf"
CONSTRAINT_TIMEOUT_SECONDS = 600


class Superseded(Exception):
    """A newer assignment arrived (or the supervisor stops) while a load or start ran."""


def _instant(value) -> datetime.datetime | None:
    """A date-time text in any of the forms Neo4j and the builder write, as an aware datetime."""
    if not isinstance(value, str):
        return None
    text = value.strip().replace("Z", "+00:00")
    if "." in text:
        head, _, rest = text.partition(".")
        digits = "".join(ch for ch in rest if ch.isdigit())
        zone = rest[len(digits):]
        text = f"{head}.{digits[:6].ljust(6, '0')}{zone}"
    try:
        parsed = datetime.datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=datetime.timezone.utc)


def build_matches(rows: list[list], a: Assignment) -> bool:
    """Exactly one :Build node whose buildId, projection, wallScope, region, asOf and knownAt
    equal the assignment's."""
    if len(rows) != 1 or len(rows[0]) != 6:
        return False
    build_id, projection, wall_scope, region, as_of, known_at = rows[0]
    return ((build_id, projection, wall_scope, region) == (a.build_id, a.projection, a.wall_scope, a.region)
            and isinstance(as_of, str) and as_of[:10] == a.as_of
            and _instant(known_at) is not None and _instant(known_at) == _instant(a.known_at))


class Manager:
    def __init__(self, settings: Settings, release: Release, *, process: Neo4jProcess | None = None,
                 graph_factory=None):
        self.settings = settings
        self.release = release
        self.process = process or Neo4jProcess(data_dir=settings.slot_data_dir, conf_template=CONF_TEMPLATE,
                                               heap_mb=settings.neo4j_heap_mb, pagecache_mb=settings.neo4j_pagecache_mb)
        self.graph_factory = graph_factory or (lambda password: Graph(password))
        self.graph = None
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self.state = IDLE
        self.reason: str | None = None
        self.load_step: int | None = None
        self.generation = 0
        self.current: Assignment | None = None
        self.since = ts(now())
        self.last_check_at: str | None = None
        self.projections: dict[str, float] = {}  # per-request graph name -> monotonic time asked for
        self.restartable = False                 # a complete store that may be started again
        self._signature = None
        self._stale_logged: int | None = None
        self._next_check = 0.0
        self._backoff = BACKOFF_FIRST
        self._retry_at = 0.0
        self._fresh = True                       # no generation seen since the start: a resume is possible

    # ------------------------------------------------------------------ read side

    def snapshot(self) -> dict:
        """GET /v1/status (section 6.3): no password, no data, no query."""
        with self._lock:
            a = self.current if self.state != INVALID else None
            return {
                "mode": "slot", "state": self.state, "load_step": self.load_step, "reason": self.reason,
                "generation": self.generation, "build_id": a.build_id if a else None,
                "projection": a.projection if a else None, "wall_scope": a.wall_scope if a else None,
                "region": self.settings.ifp_region, "since": self.since, "last_check_at": self.last_check_at,
                "load_stamp": None, "open_projections": len(self.projections),
            }

    def serving(self, generation: int):
        with self._lock:
            return self.graph if self.state == READY and self.generation == generation else None

    def _set(self, state: str, reason: str | None = None) -> None:
        with self._lock:
            changed = state != self.state or reason != self.reason
            if changed:
                self.since = ts(now())
            self.state, self.reason = state, reason
        if changed:
            log_event("slot_state", state=state, reason=reason, generation=self.generation, step=self.load_step)

    # ------------------------------------------------------------------ threads

    def start(self) -> None:
        for name, target in (("slot-manager", self._run), ("projection-sweeper", self._sweep_loop)):
            thread = threading.Thread(target=target, name=name, daemon=True)
            thread.start()
            self._threads.append(thread)

    def shutdown(self) -> None:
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
        while not self._stop.wait(self.settings.sweep_seconds):
            try:
                self.sweep()
            except Exception as exc:
                log_event("sweeper_error", "error", exception=type(exc).__name__)

    def step(self) -> None:
        self._look_at_file()
        if self.state == READY:
            if not self.process.alive():
                log_event("child_exited", "warning", exit_code=self.process.exit_code())
                self._fail("child_exited", restart=True)
            elif time.monotonic() >= self._next_check:
                self._check_while_ready()
        elif self.state == FAILED and self.restartable and self.current is not None \
                and time.monotonic() >= self._retry_at:
            self._restart()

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
                if self.state != IDLE or self.current is not None:
                    log_event("assignment_removed", generation=self.generation)
                    self._free()
                return
            fresh, self._fresh = self._fresh, False
            generation = assignment_module.generation_of(document)
            if generation is not None and generation <= self.generation:
                if self._stale_logged != generation:
                    log_event("assignment_stale", "warning", generation=generation, acted=self.generation)
                    self._stale_logged = generation
                return
            new = assignment_module.validate(document, slot_no=self.settings.slot_number,
                                             region=self.settings.ifp_region, slot_dir=self.settings.slot_dir,
                                             plans=self.release.plans, allow_absent_export=fresh)
            if new.state == "assigned" and new.export_dir is None \
                    and not (self.process.has_store() and resume_module.matches(self.process.data_dir, new)):
                raise assignment_module.Invalid("export_files", new.generation)
        except assignment_module.Invalid as invalid:
            log_event("assignment_invalid", "warning", check=invalid.check, generation=invalid.generation)
            self._empty()
            with self._lock:
                if invalid.generation is not None:
                    self.generation = max(self.generation, invalid.generation)
                self.current = None
                self.load_step = None
            self._set(INVALID, "assignment_invalid")
            return
        if new.state == "assigned" and new.export_dir is None:
            self._resume(new)
            return
        log_event("assignment_new", **new.public())
        self._repoint(new)

    def _empty(self) -> None:
        """No call is admitted from here; Neo4j stopped; the data volume emptied (the resume
        marker first)."""
        resume_module.remove(self.process.data_dir)
        with self._lock:
            if self.state == READY:
                self.state = LOADING
            self.restartable = False
            self.projections.clear()   # the GDS catalog lives in the JVM: gone with it
        self._close_graph()
        self.process.stop()
        self.process.wipe()

    def _free(self) -> None:
        self._empty()
        with self._lock:
            self.current = None
            self.load_step = None
            self.last_check_at = None
        log_event("slot_data_deleted")
        self._set(IDLE)

    def _repoint(self, new: Assignment) -> None:
        self._empty()
        with self._lock:
            self.generation = new.generation
            self.current = new if new.state == "assigned" else None
            self.last_check_at = None
            self.load_step = None
        self._backoff = BACKOFF_FIRST
        if new.state == "idle":
            log_event("slot_data_deleted")
            self._set(IDLE)
            return
        self._load(new)

    # ------------------------------------------------------------------ the load sequence

    def _at(self, step: int) -> None:
        if self._stop.is_set() or self._file_changed():
            raise Superseded()
        with self._lock:
            self.load_step = step
            if step == 1:
                self.state, self.reason, self.since = LOADING, None, ts(now())
        log_event("load_step", step=step, generation=self.generation)

    def _wait_answer(self, graph, step: int) -> None:
        deadline = time.monotonic() + self.settings.neo4j_start_timeout_seconds
        while time.monotonic() < deadline:
            if self._stop.is_set() or self._file_changed():
                raise Superseded()
            if not self.process.alive():
                raise LoadError(step, "child_exited")
            if graph.ping():
                return
            self._stop.wait(0.5)
        raise LoadError(step, "start_timeout")

    def build_check(self, graph) -> bool:
        """Load step 6 and the check while ready: `_platform/build_node` of the release when it
        has one, else the supervisor's fixed statement (the same six values)."""
        a = self.current
        template = self.release.get("_platform/build_node")
        bound = {"_build_id": a.build_id, "_projection": a.projection, "_wall_scope": a.wall_scope,
                 "_region": a.region}
        text = template.cypher if template is not None and template.cypher else graph_module.BUILD_CHECK
        _, rows = graph.read(text, bound)
        return build_matches(rows, a)

    def _load(self, a: Assignment) -> None:
        graph = None
        with self._lock:
            self.state, self.reason, self.since = LOADING, None, ts(now())
        try:
            self._at(1)
            self.process.run_import(a)
            self._at(2)
            self.process.start(read_only=False)
            graph = self.graph_factory(a.password)
            self._wait_answer(graph, 2)
            self._at(3)
            try:
                graph.create_constraints(a.plan.constraints, CONSTRAINT_TIMEOUT_SECONDS)
            except Exception as exc:
                raise LoadError(3, type(exc).__name__) from None
            self._at(4)
            try:
                written = graph.fastrp(a.plan.labels, a.plan.fastrp)
            except Exception as exc:
                raise LoadError(4, type(exc).__name__) from None
            log_event("fastrp_written", nodes=written)
            self._at(5)
            graph.close()
            graph = None
            self.process.stop(STEP5_GRACE_SECONDS)
            self.process.start(read_only=True)
            graph = self.graph_factory(a.password)
            self._wait_answer(graph, 5)
            self._at(6)
            try:
                matches = self.build_check(graph)
                refused = graph.write_refused()
            except Exception as exc:
                raise LoadError(6, type(exc).__name__) from None
            if not matches:
                raise LoadError(6, "build_mismatch")
            if not refused:
                raise LoadError(6, "not_read_only")
            self._at(7)
        except Superseded:
            log_event("load_superseded", generation=self.generation, step=self.load_step)
            if graph is not None:
                graph.close()
            self.process.stop()
            return
        except Exception as error:
            step = error.step if isinstance(error, LoadError) else self.load_step
            detail = error.detail if isinstance(error, LoadError) else type(error).__name__
            log_event("load_failed", "warning", step=step, detail=detail, generation=self.generation)
            if graph is not None:
                graph.close()
            self._empty()
            with self._lock:
                self.load_step = step
            self._set(FAILED, "load_failed")
            return
        with self._lock:
            self.graph = graph
            self.restartable = True
        try:
            resume_module.write(self.process.data_dir, a)
        except OSError as exc:   # the slot serves; only a restart of the container would load again
            log_event("resume_marker_unwritten", "warning", exception=type(exc).__name__)
        self._ready()

    def _resume(self, a: Assignment) -> None:
        """The container was restarted while this build was ready (CPS-27): the database is on
        the data volume and the marker names this assignment. Steps 5 and 6 from the data volume
        (no import), as for a child that exited; ready only if :Build matches."""
        with self._lock:
            self.generation = a.generation
            self.current = a
            self.restartable = True
            self.last_check_at = None
            self.load_step = 5
        self._backoff = BACKOFF_FIRST
        log_event("slot_resumed", **a.public())
        self._set(LOADING)
        self._restart()
        if self.state == LOADING and not self._stop.is_set():
            # the file changed during the start: failed, restartable; the next round looks at it
            self._fail("child_exited", restart=True)

    def _restart(self) -> None:
        """Neo4j stopped after a complete load (it died, or a run was not confirmed): start it
        again read-only from its data volume and check :Build (steps 5 and 6; no import)."""
        a = self.current
        graph = None
        try:
            self.process.start(read_only=True)
            graph = self.graph_factory(a.password)
            self._wait_answer(graph, 5)
            if not self.build_check(graph):
                raise LoadError(6, "build_mismatch")
        except Superseded:
            if graph is not None:
                graph.close()
            self.process.stop()
            return
        except Exception as error:
            mismatch = isinstance(error, LoadError) and error.detail == "build_mismatch"
            log_event("restart_failed", "warning", detail=getattr(error, "detail", type(error).__name__))
            if graph is not None:
                graph.close()
            self._fail("build_check_failed" if mismatch else self.reason or "child_exited", restart=not mismatch)
            return
        with self._lock:
            self.graph = graph
        self._ready()

    def _ready(self) -> None:
        with self._lock:
            self.last_check_at = ts(now())
            self.load_step = 7
        self._next_check = time.monotonic() + self.settings.neo4j_check_seconds
        self._backoff = BACKOFF_FIRST
        self._set(READY)

    def _check_while_ready(self) -> None:
        """:Build checked again; a mismatch or an error: failed, build_check_failed, Neo4j
        stopped and not started again until a new generation."""
        try:
            ok = self.build_check(self.graph)
        except Exception as exc:
            log_event("build_check_error", "warning", exception=type(exc).__name__)
            ok = False
        if ok:
            with self._lock:
                self.last_check_at = ts(now())
            self._next_check = time.monotonic() + self.settings.neo4j_check_seconds
            return
        log_event("build_check_failed", "warning", generation=self.generation)
        self._fail("build_check_failed", restart=False)

    def _close_graph(self) -> None:
        with self._lock:
            graph, self.graph = self.graph, None
        if graph is not None:
            graph.close()

    def _fail(self, reason: str, *, restart: bool) -> None:
        with self._lock:
            self.state = FAILED      # no call is admitted while Neo4j is stopped
            self.projections.clear()
            self.restartable = restart and self.restartable
            proven = self.restartable
        if not proven:           # not started again until a new generation: no resume either
            resume_module.remove(self.process.data_dir)
        self._close_graph()
        self.process.stop()
        self._retry_at = time.monotonic() + self._backoff
        self._backoff = min(self._backoff * 2, BACKOFF_MAX)
        self._set(FAILED, reason)

    def run_unconfirmed(self) -> None:
        """Neo4j did not end a call within RUN_CONFIRM_SECONDS after its timeout: Neo4j is
        stopped at once (every transaction then ends); failed, run_unconfirmed, until the restart
        from the data volume passes the :Build check."""
        log_event("run_unconfirmed", "error", generation=self.generation)
        with self._lock:
            self.state = FAILED
            self.projections.clear()
        self.process.kill()
        self._close_graph()
        self._retry_at = time.monotonic()
        self._set(FAILED, "run_unconfirmed")

    # ------------------------------------------------------------------ projections

    def track(self, name: str) -> None:
        with self._lock:
            self.projections[name] = time.monotonic()

    def drop(self, graph, name: str) -> bool:
        try:
            graph.drop_graph(name)
        except Exception as exc:
            log_event("projection_drop_failed", "warning", exception=type(exc).__name__)
            return False
        with self._lock:
            self.projections.pop(name, None)
        return True

    def sweep(self) -> int:
        """Drop every projection asked for more than caps.graph_budget_seconds ago that is still
        in the catalog (gds.graph.exists, then gds.graph.drop)."""
        with self._lock:
            graph = self.graph if self.state == READY else None
            old = [n for n, made in self.projections.items() if time.monotonic() - made > self.release.budget]
        dropped = 0
        for name in old:
            if graph is None:
                break
            try:
                there = graph.graph_exists(name)
            except Exception:
                continue
            if not there:
                with self._lock:
                    self.projections.pop(name, None)
            elif self.drop(graph, name):
                dropped += 1
                log_event("projection_swept")
        return dropped
