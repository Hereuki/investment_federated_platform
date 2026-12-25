"""Start of the supervisor in steward mode:  python -m steward  (working folder /opt/ifp).

The image's entry point is python -m supervisor (branch 42); for NEO4J_MODE steward or
steward-allwalls it hands over to this module (integration/phase-h: one line in
supervisor/__main__.py, see services/neo4j-supervisor/steward/README.md).

Order: the settings (a wrong one stops the start with exit code 2, api/neo4j-supervisor.md 3); public/keys.json, waited for
until keys-init has written it; the registered wall scopes (the image's policy data); the
instance (its thread watches the load folder; no Java runs until a copy is there); then the
listener on port 8000. On SIGTERM the listener stops, then Neo4j (SIGTERM, SIGKILL after 30 s), within the stop period.
"""

from __future__ import annotations

import sys
import time

from ifp_common.keys import KeySet
from ifp_common.logging import log_event, setup_logging
from ifp_common.serve import serve
from ifp_common.settings import SettingsError, load

EXIT_BAD_SETTINGS = 2
KEYS_RETRY_SECONDS = 2


def main() -> int:
    setup_logging()
    from .settings import PORT, Settings

    try:
        settings = load(Settings)
    except SettingsError as error:
        print(f"ifp/neo4j-steward supervisor: {error.message} The supervisor does not start.", file=sys.stderr)
        return EXIT_BAD_SETTINGS

    from . import main as service

    service.configure(settings)
    while True:
        try:
            service.app.state.keyset = KeySet.load(settings.ifp_keys_dir)
            break
        except Exception as exc:  # keys-init has not written the index yet
            log_event("keys_not_ready", "warning", exception=type(exc).__name__)
            time.sleep(KEYS_RETRY_SECONDS)
    service.instance.start()
    log_event("supervisor_started", mode=settings.neo4j_mode, instance=settings.instance, port=PORT)
    try:
        serve("steward.main:app", port=PORT)
    finally:
        service.instance.shutdown()
        log_event("supervisor_stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
