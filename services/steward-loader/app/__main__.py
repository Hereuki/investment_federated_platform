"""Start of one steward loader:  python -m app

The settings (a wrong one stops the start with exit code 64), then the loop of app.run: a copy
at start, after each ingest batch, and when the copy is older than STEWARD_MAX_AGE_SECONDS.
"""

from __future__ import annotations

import signal
import sys

from ifp_common.logging import log_event, setup_logging
from ifp_common.settings import SettingsError, load

EXIT_BAD_SETTINGS = 64


def main() -> int:
    setup_logging()
    from .config import Settings
    from .run import Loader

    try:
        settings = load(Settings)
    except SettingsError as error:
        print(f"steward-loader: {error.message} The loader does not start.", file=sys.stderr)
        return EXIT_BAD_SETTINGS
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    log_event("steward_loader_started", role=settings.steward_loader_role)
    Loader(settings).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
