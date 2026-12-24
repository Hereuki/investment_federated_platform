"""e2e: the browser suite through the real front door. Run with: python -m app [pytest arguments]

It reads its settings (a wrong one stops the start with a plain message), then runs the cases of
/app/suite with pytest and exits with pytest's code: 0 only when every case that ran passed.
Extra arguments go to pytest, for example `-k web_12` or `-x`:

    IFP_LOCAL_ROUTE=stub docker compose --profile test run --rm e2e -k web_12
"""

import sys

import pytest

from ifp_common.logging import log_event, setup_logging

from app.config import load_settings

SUITE = "/app/suite"


def pytest_arguments(extra: list[str]) -> list[str]:
    # -p no:cacheprovider: the root file system is read-only; -rfEsxX: one line per case that
    # did not simply pass, with its reason (skipped and expected failures name theirs).
    return ["-p", "no:cacheprovider", "-q", "-rfEsxX", "--color=no", SUITE, *extra]


def main(argv: list[str] | None = None) -> int:
    settings = load_settings()
    setup_logging()
    extra = list(sys.argv[1:] if argv is None else argv)
    log_event("e2e_started", "info", gate=settings.e2e_gate, arguments=len(extra))
    code = int(pytest.main(pytest_arguments(extra)))
    log_event("e2e_finished", "info" if code == 0 else "error", exit_code=code)
    return code


if __name__ == "__main__":
    sys.exit(main())
