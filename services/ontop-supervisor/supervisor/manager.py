"""The endpoint's state, the assignment file and re-pointing (api/ontop-supervisor.md, section 5).

One thread runs step() every SLOT_POLL_SECONDS: it looks at the assignment file, starts and
stops the child, runs the probe and restarts a failed child with back-off (1 s, doubling to
30 s). The HTTP side only reads snapshot(), and admits a query only in state "ready".

Steward modes have no assignment file: the child is started once at start-up with the fixed
role and probed with ASK { ?s ?p ?o }; a failure is retried with the same back-off.
"""

from __future__ import annotations

import threading
import time

from ifp_common.clock import now, ts
from ifp_common.logging import log_event

from . import assignment as assignment_module
from . import child as child_module
from .assignment import Assignment
from .settings import Settings

IDLE, STARTING, READY, INVALID, FAILED = "idle", "starting", "ready", "assignment_invalid", "failed"
BACKOFF_FIRST, BACKOFF_MAX = 1.0, 30.0
PROBE_TIMEOUT_SECONDS = 10.0
PROBE_ERRORS_TO_FAIL = 3


def record_views_ready(settings: Settings) -> bool:
    """Steward modes, before Java is started: can the role sign in to the record database, and
    does schema stw hold its views? A Java start costs seconds of processor time; while the
    record database is down or not migrated yet (ingest-batch applies the migrations), the
    endpoint stays "failed" without starting Java at every back-off step."""
    import psycopg

    try:
        with psycopg.connect(host=settings.record_db_host, port=settings.record_db_port,
                             dbname=settings.record_db_name, user=settings.record_db_user,
                             password=settings.record_password(), connect_timeout=5,
                             application_name=settings.ifp_service) as db:
            row = db.execute("SELECT count(*) FROM information_schema.views WHERE table_schema = 'stw'").fetchone()
        return bool(row and row[0] > 0)
    except Exception as exc:
        log_event("record_database_not_ready", "warning", exception=type(exc).__name__)
        return False


class Manager:
    def __init__(self, settings: Settings, *, child: child_module.Child | None = None,
                 generated_dir: str = assignment_module.GENERATED_DIR, precheck=None):
        self.settings = settings
        self.mode = settings.ontop_mode
        self.generated_dir = generated_dir
        # Steward modes only: a cheap check before each Java start (record_views_ready).
        self.precheck = precheck if precheck is not None else (
            (lambda: record_views_ready(settings)) if self.mode != "slot" else (lambda: True))
        self.child = child or child_module.Child(
            heap_mb=settings.java_heap_mb, pool_max=settings.ontop_pool_max,
            query_timeout=settings.ontop_query_timeout_seconds,
        )
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.state = IDLE if self.mode == "slot" else STARTING
        self.reason: str | None = None
        self.generation = 0                    # the generation acted on last (no file: 0)
        self.current: Assignment | None = None  # the valid assignment of that generation
        self.target: child_module.Target | None = None
        self.since = ts(now())
        self.last_probe_at: str | None = None
        self._signature = None
        self._stale_logged: int | None = None
        self._next_probe = 0.0
        self._backoff = BACKOFF_FIRST
        self._retry_at = 0.0
        if self.mode != "slot":
            self.target = child_module.steward_target(
                service=settings.ifp_service, host=settings.record_db_host, port=settings.record_db_port,
                name=settings.record_db_name, user=settings.record_db_user,
                password=settings.record_password(), generated_dir=generated_dir,
            )

    # ------------------------------------------------------------------ read side

    def snapshot(self) -> dict:
        """GET /v1/status (section 6.2): no password and no data."""
        with self._lock:
            slot = self.mode == "slot"
            a = self.current if slot and self.state != INVALID else None
            return {
                "mode": self.mode, "state": self.state, "reason": self.reason,
                "generation": self.generation if slot else None,
                "build_id": a.build_id if a else None,
                "projection": a.projection if a else None,
                "wall_scope": a.wall_scope if a else None,
                "region": self.settings.ifp_region,
                "since": self.since, "last_probe_at": self.last_probe_at,
            }

    def _set(self, state: str, reason: str | None = None) -> None:
        with self._lock:
            changed = state != self.state or reason != self.reason
            if changed:
                self.since = ts(now())
            self.state, self.reason = state, reason
        if changed:
            log_event("endpoint_state", state=state, reason=reason, generation=self.generation)

    # ------------------------------------------------------------------ thread

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="endpoint-manager", daemon=True)
        self._thread.start()

    def shutdown(self) -> None:
        """Stop the watcher and the child (SIGTERM, then SIGKILL after 10 seconds)."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(child_module.STOP_GRACE_SECONDS + 5)
        self.child.stop()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.step()
            except Exception as exc:  # the watcher never dies
                log_event("manager_error", "error", exception=type(exc).__name__)
            self._stop.wait(self.settings.slot_poll_seconds)

    def step(self) -> None:
        """One round: look at the file (slot mode), then keep the child healthy."""
        if self.mode == "slot":
            self._look_at_file()
        if self.state == READY:
            if not self.child.alive():
                log_event("child_exited", "warning", exit_code=self.child.exit_code())
                self._fail("child_exited")
            elif time.monotonic() >= self._next_probe:
                self._probe_while_ready()
        elif self.target is not None and self.state in (FAILED, STARTING) and time.monotonic() >= self._retry_at:
            self._start_child(self.target)

    # ------------------------------------------------------------------ slot mode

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
                # No file means idle. At start that is generation 0; later the builder removes the
                # file when it retires a build (tokens.md, 6): the child is stopped, the
                # generation is kept, so an older file that comes back is still stale.
                if self.state != IDLE:
                    log_event("assignment_removed", generation=self.generation)
                    self._stop_serving()
                    with self._lock:
                        self.current = None
                    self.target = None
                    self._set(IDLE)
                return
            generation = assignment_module.generation_of(document)
            if generation is not None and generation <= self.generation:
                if self._stale_logged != generation:
                    log_event("assignment_stale", "warning", generation=generation, acted=self.generation)
                    self._stale_logged = generation
                return
            new = assignment_module.validate(
                document, slot_no=self.settings.slot_number, region=self.settings.ifp_region,
                db_host=self.settings.serving_db_host, db_port=self.settings.serving_db_port,
                db_name=self.settings.serving_db_name, generated_dir=self.generated_dir,
            )
        except assignment_module.Invalid as invalid:
            log_event("assignment_invalid", "warning", check=invalid.check, generation=invalid.generation)
            self._stop_serving()
            with self._lock:
                if invalid.generation is not None:
                    self.generation = max(self.generation, invalid.generation)
                self.current = None
                self.target = None
            self._set(INVALID, "assignment_invalid")
            return
        log_event("assignment_new", **new.public())
        self._repoint(new)

    def _stop_serving(self) -> None:
        """From this moment no query is admitted; then the running child is stopped."""
        with self._lock:
            if self.state == READY:
                self.state = STARTING
        self.child.stop()

    def _repoint(self, new: Assignment) -> None:
        self._stop_serving()
        with self._lock:
            self.generation = new.generation
            self.current = new if new.state == "assigned" else None
            self.last_probe_at = None
        self._backoff = BACKOFF_FIRST
        if new.state == "idle":
            self.target = None
            self._set(IDLE)
            return
        self.target = child_module.slot_target(new, service=self.settings.ifp_service, generated_dir=self.generated_dir)
        self._start_child(self.target)

    # ------------------------------------------------------------------ the child

    def _start_child(self, target: child_module.Target) -> None:
        self._set(STARTING)
        if not self.precheck():
            self._fail("probe_failed")
            return
        try:
            self.child.start(target)
        except Exception as exc:  # any failure to start ends in "failed", never in "starting"
            log_event("child_start_failed", "error", exception=type(exc).__name__)
            self._fail("child_exited")
            return
        deadline = time.monotonic() + self.settings.ontop_start_timeout_seconds
        errors = 0
        while time.monotonic() < deadline and not self._stop.is_set():
            if self.mode == "slot" and self._file_changed():
                # A newer assignment arrived while this one was starting: act on it at once.
                self._stop_serving()
                return
            if not self.child.alive():
                log_event("child_exited", "warning", exit_code=self.child.exit_code())
                self._fail("child_exited")
                return
            try:
                result = self.child.ask(target.probe, timeout=max(1.0, min(PROBE_TIMEOUT_SECONDS, deadline - time.monotonic())))
            except RuntimeError as exc:
                # An error answer (the database refused the role, a table is missing): asked
                # again a few times, then the start has failed and the back-off takes over.
                errors += 1
                log_event("probe_error", "warning", detail=str(exc), attempt=errors)
                if errors >= PROBE_ERRORS_TO_FAIL:
                    self._fail("identity_probe_failed" if self.mode == "slot" else "probe_failed")
                    return
                result = None
            if result is True or (result is False and self.mode != "slot"):
                self._ready()
                return
            if result is False:
                log_event("identity_probe_failed", "warning", generation=target.generation)
                self._fail("identity_probe_failed")
                return
            self._stop.wait(1.0)
        if self._stop.is_set():
            return
        self._fail("start_timeout")

    def _ready(self) -> None:
        with self._lock:
            self.last_probe_at = ts(now())
        self._next_probe = time.monotonic() + self.settings.ontop_probe_seconds
        self._backoff = BACKOFF_FIRST
        self._set(READY)

    def _probe_while_ready(self) -> None:
        target = self.target
        try:
            result = self.child.ask(target.probe, timeout=PROBE_TIMEOUT_SECONDS)
        except RuntimeError:
            result = None
        if result is True or (result is False and self.mode != "slot"):
            with self._lock:
                self.last_probe_at = ts(now())
            self._next_probe = time.monotonic() + self.settings.ontop_probe_seconds
            return
        self._fail("identity_probe_failed" if result is False else "probe_failed")

    def _fail(self, reason: str) -> None:
        with self._lock:
            self.state = FAILED  # no query is admitted while the child is stopped
        self.child.stop()
        self._retry_at = time.monotonic() + self._backoff
        self._backoff = min(self._backoff * 2, BACKOFF_MAX)
        self._set(FAILED, reason)
