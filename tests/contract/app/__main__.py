"""contract-tests: skeleton stub job. Run with: python -m app

It reads its settings, logs one line ("skeleton: nothing to do yet") and exits with code 0.
"""

import sys

from ifp_common.stub import run_stub_job

from app.config import load_settings


def main() -> int:
    settings = load_settings()
    return run_stub_job(settings)


if __name__ == "__main__":
    sys.exit(main())
