"""Docker's health check of an Ontop container:

    python /opt/ifp/supervisor/healthcheck.py

Exit 0 when the supervisor answers GET /readyz with 200 within 3 seconds, otherwise 1
(docs/contracts/api/ontop-supervisor.md, section 7). An idle slot is healthy; a slot with
an assignment file that is not valid is not.
"""

import os
import sys
import urllib.request


def main() -> int:
    port = os.environ.get("ONTOP_SUPERVISOR_PORT", "8000")
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/readyz", timeout=3) as response:
            return 0 if response.status == 200 else 1
    except Exception:  # any failure means "not healthy"
        return 1


if __name__ == "__main__":
    sys.exit(main())
