"""The endpoint's state and re-pointing (api/ontop-supervisor.md, section 5).

One thread watches the assignment file, starts and stops the child, runs the identity probe
and restarts a failed child with back-off. The HTTP side only reads snapshot().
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


class Manager:
    def __init__(self, settings: Settings, *, child: child_module.Child | None = None,
                 generated_dir: str = assignment_module.GENERATED_DIR):
        self.settings = settings
        self.generated_dir = generated_dir
        self.child = child or child_module.Child(
            service=settings.ifp_service, heap_mb=settings.java_heap_mb, pool_max=settings.ontop_pool_max,
            query_timeout=settings.ontop_query_timeout_seconds, generated_dir=generated_dir,
        )
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.state = IDLE
        self.reason: str | None = None
        self.generation = 0                    # the generation acted on last
        self.current: Assignment | None = None  # the valid assignment of that generation
        self.since = ts(now())
        self.last_probe_at: str | None = None
        self._signature = None
        self._stale_logged: int | None = None
        self._next_probe = 0.0
        self._backoff = BACKOFF_FIRST
        self._retry_at = 0.0

    # ------------------------------------------------------------------ read side

    def snapshot(self) -> dict:
        with self._lock:
            a = self.current if self.state != INVALID else None
            return {
                "mode": self.settings.ontop_mode, "state": self.state, "reason": self.reason,
                "generation": self.generation if self.settings.ontop_mode == "slot" else None,
                "build_id": a.build_id if a else None, "projection": a.projection if a else None,
                "wall_scope": a.wall_scope if a else None, "region": a.region if a else self.settings.ifp_region,
                "since": self.since, "last_probe_at": self.last_probe_at,
            }

    def _set(self, state: str, reason: str | None = None) -> None:
        with self._lock:
            if state != self.state or reason != self.reason:
                self.since = ts(now())
            self.state, self.reason = state, reason
        log_event("endpoint_state", state=state, reason=reason, generation=self.generation)

    # ------------------------------------------------------------------ thread

    def start(self) -> None:
        if self.settings.ontop_mode != "slot":
            return  # steward modes are not built in the demo branch: no child, state idle
        self._thread = threading.Thread(target=self._run, name="slot-manager", daemon=True)
        self._thread.start()

    def shutdown(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(child_module.STOP_GRACE_SECONDS + 5)
        self.child.stop()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.step()
            except Exception as exc:  # never let the watcher die
                log_event("manager_error", "error", exception=type(exc).__name__)
            self._stop.wait(self.settings.slot_poll_seconds)

    def step(self) -> None:
        """One round: look at the file, then keep the child healthy."""
        self._look_at_file()
        if self.state == READY:
            if not self.child.alive():
                self._fail("child_exited")
            elif time.monotonic() >= self._next_probe:
                self._probe_while_ready()
        elif self.state == FAILED and self.current is not None and time.monotonic() >= self._retry_at:
            self._start_child(self.current)

    def _look_at_file(self) -> None:
        sig = assignment_module.signature(self.settings.slot_dir)
        if sig == self._signature:
            return
        self._signature = sig
        try:
            document = assignment_module.read(self.settings.slot_dir)
            if document is None:
                return  # no file: idle, generation 0 (the start state); nothing to act on
            generation = document.get("generation")
            if isinstance(generation, int) and not isinstance(generation, bool) and generation <= self.generation:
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
            log_event("assignment_invalid", "warning", check=invalid.reason, generation=invalid.generation)
            self._repoint_stop()
            with self._lock:
                if invalid.generation is not None:
                    self.generation = max(self.generation, invalid.generation)
                self.current = None
            self._set(INVALID, "assignment_invalid")
            return
        log_event("assignment_new", **new.public())
        self._repoint(new)

    def _repoint_stop(self) -> None:
        with self._lock:
            self.state = STARTING  # from now on no query is admitted
        self.child.stop()

    def _repoint(self, new: Assignment) -> None:
        self._repoint_stop()
        with self._lock:
            self.generation = new.generation
            self.current = new if new.state == "assigned" else None
        self._backoff = BACKOFF_FIRST
        if new.state == "idle":
            self._set(IDLE)
            return
        self._start_child(new)

    def _start_child(self, a: Assignment) -> None:
        self._set(STARTING)
        try:
            self.child.start(a)
        except Exception as exc:  # not only OSError: any failure must leave state starting
            log_event("child_start_failed", "error", exception=type(exc).__name__)
            self._fail("child_exited")
            return
        deadline = time.monotonic() + self.settings.ontop_start_timeout_seconds
        query = child_module.probe_query(a)
        answered = False
        while time.monotonic() < deadline and not self._stop.is_set():
            if not self.child.alive():
                self._fail("child_exited")
                return
            try:
                result = child_module.ask(query, timeout=max(1.0, min(10.0, deadline - time.monotonic())))
            except RuntimeError as exc:
                answered = True  # an error answer: the database may still be starting; try again
                log_event("identity_probe_error", "warning", detail=str(exc))
                result = None
            if result is True:
                with self._lock:
                    self.last_probe_at = ts(now())
                self._next_probe = time.monotonic() + self.settings.ontop_probe_seconds
                self._backoff = BACKOFF_FIRST
                self._set(READY)
                return
            if result is False:
                self._fail("identity_probe_failed")
                return
            self._stop.wait(1.0)
        self._fail("identity_probe_failed" if answered else "start_timeout")

    def _probe_while_ready(self) -> None:
        a = self.current
        try:
            result = child_module.ask(child_module.probe_query(a), timeout=10.0)
        except RuntimeError:
            result = None
        if result is True:
            with self._lock:
                self.last_probe_at = ts(now())
            self._next_probe = time.monotonic() + self.settings.ontop_probe_seconds
        else:
            self._fail("probe_failed" if result is None else "identity_probe_failed")

    def _fail(self, reason: str) -> None:
        with self._lock:
            self.state = FAILED  # no query admitted while the child is stopped
        self.child.stop()
        self._retry_at = time.monotonic() + self._backoff
        self._backoff = min(self._backoff * 2, BACKOFF_MAX)
        self._set(FAILED, reason)
