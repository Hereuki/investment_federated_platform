"""Start of the supervisor:  python -m supervisor  (working folder /opt/ifp).

Order (api/ontop-supervisor.md, section 8): the settings (a wrong one stops the start with exit
code 64); public/keys.json, waited for until keys-init has written it; the endpoint manager
(slot mode: the assignment file; steward modes: the child); then the listener on port 8000.

On SIGTERM the launcher of ifp_common stops the listener; the Java child is stopped here (SIGTERM,
SIGKILL after 10 seconds) before the process ends with exit code 0.
"""

from __future__ import annotations

import sys
import time

from ifp_common.keys import KeySet
from ifp_common.logging import log_event, setup_logging
from ifp_common.serve import serve
from ifp_common.settings import SettingsError, load

EXIT_BAD_SETTINGS = 64
KEYS_RETRY_SECONDS = 2


def main() -> int:
    setup_logging()
    from .settings import Settings

    try:
        settings = load(Settings)
    except SettingsError as error:
        print(f"ifp/ontop supervisor: {error.message} The supervisor does not start.", file=sys.stderr)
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
    log_event("supervisor_started", mode=settings.ontop_mode, port=settings.ontop_supervisor_port)
    try:
        serve("supervisor.main:app", port=settings.ontop_supervisor_port)
    finally:
        service.manager.shutdown()
        log_event("supervisor_stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
