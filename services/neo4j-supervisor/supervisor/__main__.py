"""Start of the supervisor:  python -m supervisor  (working folder /opt/ifp).

Order (api/neo4j-supervisor.md, section 8): the settings (a wrong one stops the start with exit
code 2); public/keys.json, waited for until keys-init has written it; the release (templates, export
plans, caps); the slot manager (the assignment file, the load sequence) and the projection
sweeper; then the listener on port 8000.

On SIGTERM the launcher of ifp_common stops the listener; the Neo4j server is stopped here
(SIGTERM, SIGKILL after 10 seconds) before the process ends with exit code 0.
"""

from __future__ import annotations

import os
import sys
import time

from ifp_common.keys import KeySet
from ifp_common.logging import log_event, setup_logging
from ifp_common.serve import serve
from ifp_common.settings import SettingsError, load

EXIT_BAD_SETTINGS = 2
KEYS_RETRY_SECONDS = 2


def main() -> int:
    # Steward modes (branch 46) run their own package in the same image.
    if os.environ.get("NEO4J_MODE") in ("steward", "steward-allwalls"):
        from steward.__main__ import main as steward_main
        return steward_main()
    setup_logging()
    from .settings import Settings

    try:
        settings = load(Settings)
    except SettingsError as error:
        print(f"ifp/neo4j-slot supervisor: {error.message} The supervisor does not start.", file=sys.stderr)
        return EXIT_BAD_SETTINGS

    from . import main as service

    service.configure(settings)
    while True:
        try:
            service.app.state.keyset = KeySet.load(settings.ifp_keys_dir)
            break
        except Exception as exc:  # keys-init has not written the index yet: /healthz waits too
            log_event("keys_not_ready", "warning", exception=type(exc).__name__)
            time.sleep(KEYS_RETRY_SECONDS)
    service.manager.start()
    log_event("supervisor_started", mode=settings.neo4j_mode, port=settings.neo4j_supervisor_port)
    try:
        serve("supervisor.main:app", port=settings.neo4j_supervisor_port)
    finally:
        service.manager.shutdown()
        log_event("supervisor_stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
