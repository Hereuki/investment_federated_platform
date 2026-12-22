"""Start of the supervisor:  python -m supervisor  (working folder /opt/ifp).

Order (api/ontop-supervisor.md, section 8): read public/keys.json (wait until it exists),
start the slot watcher, listen on port 8000. On SIGTERM the launcher of ifp_common stops the
server; the Java child is stopped here before the process ends with exit code 0.
"""

from __future__ import annotations

import sys
import time

from ifp_common.keys import KeySet
from ifp_common.logging import log_event
from ifp_common.serve import serve


def main() -> int:
    from . import main as service  # loads the settings; a wrong setting stops the start here

    while True:
        try:
            service.app.state.keyset = KeySet.load(service.settings.ifp_keys_dir)
            break
        except Exception as exc:  # keys-init has not written the index yet
            log_event("keys_not_ready", "warning", exception=type(exc).__name__)
            time.sleep(2)
    service.manager.start()
    try:
        serve("supervisor.main:app")
    finally:
        service.manager.shutdown()
        log_event("supervisor_stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
