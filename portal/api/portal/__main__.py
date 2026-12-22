"""The start of the portal image: python -m portal

One image, two containers. IFP_SERVICE says what to do:

    portal           serve the portal on port 8000 (Uvicorn)
    portal-migrate   create or upgrade the portal tables (Django migrate), then exit 0

The Compose files give portal-migrate-<cell> no command of its own, so the image decides here.
"""

import os
import sys
import time

from ifp_common.logging import log_event, setup_logging, where
from ifp_common.settings import SettingsError

from portal.config import MIGRATE, SERVE

DB_WAIT_SECONDS = 120


def serve() -> None:
    """Replace this process by Uvicorn. Wrong settings stop it when it loads the application."""
    os.execvp(
        "uvicorn",
        [
            "uvicorn",
            "portal.asgi:application",
            "--host", "0.0.0.0",
            "--port", "8000",
            "--no-access-log",
            "--no-server-header",
            "--lifespan", "off",
        ],
    )


def migrate() -> int:
    """Create or upgrade the tables. Safe to run again: Django applies only what is missing."""
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "portal.settings")
    import django

    django.setup()  # loads the settings; a missing variable stops the start here

    from django.core.management import call_command
    from django.db import DEFAULT_DB_ALIAS, connections
    from django.db.migrations.executor import MigrationExecutor
    from django.db.utils import OperationalError

    connection = connections[DEFAULT_DB_ALIAS]

    # The database may still be starting: try again, first after 1 second, doubling up to 10.
    deadline = time.monotonic() + DB_WAIT_SECONDS
    delay = 1.0
    while True:
        try:
            connection.ensure_connection()
            break
        except OperationalError as exc:
            if time.monotonic() + delay > deadline:
                log_event("portal_migrate.database_not_reachable", "error", exception=type(exc).__name__)
                return 1
            log_event("portal_migrate.waiting_for_database", "warning", retry_in_seconds=delay)
            time.sleep(delay)
            delay = min(delay * 2, 10.0)

    try:
        executor = MigrationExecutor(connection)
        pending = len(executor.migration_plan(executor.loader.graph.leaf_nodes()))
        log_event("portal_migrate.started", pending=pending)
        call_command("migrate", interactive=False, verbosity=0)
        log_event("portal_migrate.done", applied=pending)
        return 0
    except Exception as exc:
        log_event("portal_migrate.failed", "error", exception=type(exc).__name__, at=where(exc))
        return 1
    finally:
        connection.close()


def main() -> int:
    setup_logging()
    service = os.environ.get("IFP_SERVICE", "").strip()
    if service == SERVE:
        serve()
        return 1  # not reached: serve() replaces the process
    if service == MIGRATE:
        return migrate()
    log_event("settings_invalid", "error", missing=[] if service else ["IFP_SERVICE"], invalid=["IFP_SERVICE"] if service else [])
    raise SettingsError(
        f"This image cannot start: IFP_SERVICE must be {SERVE} or {MIGRATE}. "
        "Settings are environment variables; portal/api/README.md lists them."
    )


if __name__ == "__main__":
    sys.exit(main())
