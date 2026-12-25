"""The loader's loop: a copy at start, after each ingest batch (quietly: one copy after a run of
batches), and when the copy served is older than STEWARD_MAX_AGE_SECONDS.

The trigger (drawing 07: "triggered by each ingest batch"): ingest-batch sends
pg_notify('ifp_steward_reload', <batch_id>) in the transaction that ends each batch, so the
notice arrives when the batch's rows are committed. This loader LISTENs on that channel on its
own record connection as its steward role: no new network path and no new credential (the
record database is already on <cell>-record-steward, drawing 07). A notice carries no data;
the copy is always read again in full.
"""

from __future__ import annotations

import time

from ifp_common.logging import log_event

from . import export, target
from .config import CHANNEL, Settings


def connect(settings: Settings, *, autocommit: bool):
    import psycopg

    db = psycopg.connect(host=settings.record_db_host, port=settings.record_db_port, dbname=settings.record_db_name,
                         user=settings.steward_loader_role, password=settings.password(), connect_timeout=10,
                         application_name=settings.ifp_service, autocommit=autocommit)
    if not autocommit:
        db.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        db.read_only = True
    return db


class Loader:
    def __init__(self, settings: Settings, *, connector=None, sleep=time.sleep, clock=time.monotonic):
        self.settings = settings
        self.connector = connector or (lambda autocommit: connect(settings, autocommit=autocommit))
        self.sleep, self.clock = sleep, clock
        self.wanted: str | None = "start"      # why a copy is wanted now (None: not wanted)
        self.last_notice = 0.0
        self.last_copy = None                  # clock() of the last copy written

    # -------------------------------------------------------------- one copy

    def copy_once(self, trigger: str) -> dict | None:
        """Write one copy for the standby, or None when the load has to wait."""
        standby, why = target.choose(self.settings.steward_load_dir)
        if standby is None:
            log_event("steward_copy_waits", reason=why)
            return None
        db = self.connector(False)
        try:
            stamp = export.make_copy(db, self.settings.steward_load_dir, target=standby, cell=self.settings.ifp_cell,
                                     trigger=trigger)
        finally:
            db.close()
        if stamp["role"] != self.settings.steward_loader_role:
            # The instance refuses such a copy (its stamp names another role); said here too.
            log_event("steward_copy_role_mismatch", "error", role=stamp["role"])
        log_event("steward_copy_written", load_id=stamp["load_id"], target=standby, reason=why, trigger=trigger,
                  nodes=stamp["node_count"], relationships=stamp["relationship_count"],
                  dropped_relationships=stamp["dropped_relationships"])
        self.last_copy = self.clock()
        return stamp

    # -------------------------------------------------------------- the loop

    def due(self) -> str | None:
        now = self.clock()
        if self.wanted and (self.wanted == "start" or now - self.last_notice >= self.settings.steward_quiet_seconds):
            return self.wanted
        if self.last_copy is not None and now - self.last_copy >= self.settings.steward_max_age_seconds:
            return "max_age"
        return None

    def notice(self, payload: str) -> None:
        self.wanted = f"batch:{payload[:80]}" if payload else "batch"
        self.last_notice = self.clock()

    def round(self) -> None:
        trigger = self.due()
        if trigger is None:
            return
        try:
            stamp = self.copy_once(trigger)
        except export.LoadFailed as failed:
            log_event("steward_copy_failed", "error", rule=failed.rule)
            stamp = None
            self.wanted, self.last_notice = trigger, self.clock()   # tried again after the quiet time
            return
        if stamp is not None:
            self.wanted = None
        else:
            self.last_notice = self.clock() - self.settings.steward_quiet_seconds + self.settings.steward_retry_seconds

    def run(self) -> None:  # pragma: no cover - the loop around round() and the listener
        listener = None
        while True:
            try:
                if listener is None:
                    listener = self.connector(True)
                    listener.execute(f"LISTEN {CHANNEL}")
                    log_event("steward_listening", channel=CHANNEL)
                for note in listener.notifies(timeout=1.0):
                    self.notice(note.payload)
                self.round()
            except Exception as exc:
                log_event("steward_loader_error", "warning", exception=type(exc).__name__)
                if listener is not None:
                    try:
                        listener.close()
                    except Exception:
                        pass
                listener = None
                self.sleep(self.settings.steward_retry_seconds)
