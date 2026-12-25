"""What one run of a steward loader does (api/jobs.md, section 7, "What a run does").

    1  connect as its role (the first connection tried for at least 60 s); one READ ONLY,
       REPEATABLE READ transaction; SELECT current_user: the load stamp records that value, never
       the setting. Not STEWARD_COPY_ROLE: nothing written, exit 2
    2  the source stamp: the largest recorded_at (and its batch_id) over the views of the plan
    3  a/copy/stamp.json and b/copy/stamp.json: if the newer has the same source stamp and was
       loaded today (UTC), nothing to do: exit 0
    4  the target: the sub-path without a copy, else the one whose copy is older (the standby)
    5  the copy into <target>/copy.tmp/, stamp.json last
    6  copy/ renamed away, copy.tmp/ renamed to copy/, the old folder deleted

Triggered by Compose: both loaders wait for ingest-batch-<cell> completed (api/ingest.md A14).
Exit 0 also when the record cannot be read (copy_failed logged, both copies left as they were).
"""

from __future__ import annotations

import datetime
import json
import os
import shutil
import time

from ifp_common.logging import log_event

from . import export
from .config import Settings

EXIT_OK, EXIT_WIRING = 0, 2
INSTANCES = ("a", "b")


def read_copy_stamp(copy_dir: str, instance: str) -> dict | None:
    try:
        with open(os.path.join(copy_dir, instance, "copy", "stamp.json"), "rb") as handle:
            stamp = json.loads(handle.read(1 << 20))
    except (OSError, ValueError):
        return None
    return stamp if isinstance(stamp, dict) and isinstance(stamp.get("loaded_at"), str) else None


def choose_target(copy_dir: str) -> str:
    """The sub-path without a copy (a before b), else the one whose copy is older."""
    stamps = {i: read_copy_stamp(copy_dir, i) for i in INSTANCES}
    for instance in INSTANCES:
        if stamps[instance] is None:
            return instance
    return min(INSTANCES, key=lambda i: (stamps[i]["loaded_at"], i))


def nothing_new(copy_dir: str, recorded_up_to: str | None, batch: str | None, today: datetime.date) -> bool:
    stamps = [s for s in (read_copy_stamp(copy_dir, i) for i in INSTANCES) if s is not None]
    if not stamps:
        return False
    newest = max(stamps, key=lambda s: s["loaded_at"])
    return (newest.get("recorded_up_to") == recorded_up_to and newest.get("batch") == batch
            and newest["loaded_at"][:10] == today.isoformat())


def connect(settings: Settings, *, sleep=time.sleep, clock=time.monotonic):
    import psycopg

    deadline = clock() + settings.record_connect_wait_seconds
    while True:
        try:
            db = psycopg.connect(host=settings.record_db_host, port=settings.record_db_port,
                                 dbname=settings.record_db_name, user=settings.record_db_user,
                                 password=settings.password(), connect_timeout=10,
                                 application_name=settings.ifp_service)
            db.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
            db.read_only = True
            return db
        except psycopg.OperationalError:
            if clock() >= deadline:
                raise
            sleep(2)


def run(settings: Settings, *, connector=None, plan_path: str = export.PLAN_FILE) -> int:
    root = settings.copy_dir
    for instance in INSTANCES:
        if not os.path.isdir(os.path.join(root, instance)):
            log_event("copy_volume_incomplete", "error", missing=instance)
            return EXIT_WIRING
    for instance in INSTANCES:                     # a failed run leaves no copy.tmp/ at the next run
        shutil.rmtree(os.path.join(root, instance, "copy.tmp"), ignore_errors=True)
    try:
        db = (connector or (lambda: connect(settings)))()
    except Exception as exc:
        log_event("copy_failed", "error", step="connect", exception=type(exc).__name__)
        return EXIT_OK
    try:
        with db.transaction():
            role, loaded_at = export.read_identity(db)                                    # 1
            if role != settings.steward_copy_role:
                log_event("copy_role_mismatch", "error", current_user=role, expected=settings.steward_copy_role)
                return EXIT_WIRING
            plan = export.load_plan(plan_path)
            if plan is None:
                log_event("steward_export_plan_derived", "warning")      # until integration/phase-h
                plan = export.derive_plan(db)
            recorded_up_to, batch = export.source_stamp(db, plan)                      # 2
            if nothing_new(root, recorded_up_to, batch, loaded_at.date()):                # 3
                log_event("copy_unchanged", recorded_up_to=recorded_up_to, batch=batch)
                return EXIT_OK
            target = choose_target(root)                                                  # 4
            temporary = os.path.join(root, target, "copy.tmp")
            stamp = export.write_copy(db, temporary, plan, role=role, loaded_at=loaded_at,  # 5
                                      batch=batch, recorded_up_to=recorded_up_to)
    except export.LoadFailed as failed:
        log_event("copy_failed", "error", rule=failed.rule)
        _clean(root)
        return EXIT_OK
    except Exception as exc:
        log_event("copy_failed", "error", exception=type(exc).__name__)
        _clean(root)
        return EXIT_OK
    finally:
        try:
            db.close()
        except Exception:
            pass
    final, old = os.path.join(root, target, "copy"), os.path.join(root, target, "copy.old")   # 6
    shutil.rmtree(old, ignore_errors=True)
    if os.path.isdir(final):
        os.rename(final, old)
    os.rename(temporary, final)
    shutil.rmtree(old, ignore_errors=True)
    log_event("copy_written", target=target, loaded_at=stamp["loaded_at"], batch=stamp["batch"],
              rows=sum(stamp["row_counts"].values()), dropped_relationships=stamp["_dropped_relationships"])
    return EXIT_OK


def _clean(root: str) -> None:
    for instance in INSTANCES:
        shutil.rmtree(os.path.join(root, instance, "copy.tmp"), ignore_errors=True)
