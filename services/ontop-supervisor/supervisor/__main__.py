"""Start of the supervisor:  python -m supervisor  (working folder /opt/ifp)."""

from __future__ import annotations

import signal
import sys
import threading

from . import assignment, log, server, settings


def main() -> int:
    try:
        config = settings.load()
    except settings.SettingsError as error:
        print(f"ifp/ontop supervisor: {error}. The supervisor does not start.", file=sys.stderr)
        return 64

    log.setup(config.service, config.cell, config.log_level)
    httpd = server.make_server(config)

    def stop(signum, _frame):
        log.log_event("supervisor.stopping", signal=signum)
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    slot = assignment.read_state(config.slot_dir, config.slot_no)
    log.log_event(
        "supervisor.started",
        mode=config.mode,
        port=config.port,
        slot_no=config.slot_no,
        slot_state=slot["state"],
        generation=slot["generation"],
        java="not_started",
        skeleton=True,
    )
    if slot["state"] == assignment.ASSIGNED:
        log.log_event("assignment.ignored", "warning", reason="skeleton_serves_no_build", generation=slot["generation"])
    elif slot["state"] == assignment.INVALID:
        log.log_event("assignment.invalid", "warning")

    try:
        httpd.serve_forever(poll_interval=0.25)
    finally:
        httpd.server_close()
    log.log_event("supervisor.stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
