"""first-builds: skeleton stub job. Run with: python -m app

The contract fixes two things already, and the stub keeps both:
- the job ALWAYS exits with code 0 once it has started (a failed build must not stop the start);
- it writes what happened to FIRST_BUILDS_STATUS_FILE, which the welcome job reads.

Only wrong settings stop it with another code: that is a wiring defect, not a build outcome.
"""

import sys

from ifp_common.logging import log_event, setup_logging, where
from ifp_common.stub import NOTHING_TO_DO_MESSAGE

from app.config import load_settings
from app.status import skeleton_status, write_status


def main() -> int:
    settings = load_settings()
    setup_logging()
    try:
        log_event("skeleton", message=NOTHING_TO_DO_MESSAGE)
        status = skeleton_status(settings.ifp_cell)
        write_status(settings.first_builds_status_file, status)
        log_event("status_written", **status["summary"])
    except Exception as exc:  # always exit 0: the welcome job reports what is missing
        log_event("status_not_written", "error", exception=type(exc).__name__, at=where(exc))
    return 0


if __name__ == "__main__":
    sys.exit(main())
