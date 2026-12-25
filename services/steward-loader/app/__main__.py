"""Start of one steward loader (a Compose job):  python -m app

The settings (a wrong one: exit 2), then one run of app.job (api/jobs.md, section 7).
"""

from __future__ import annotations

import sys

from ifp_common.logging import setup_logging
from ifp_common.settings import SettingsError, load

EXIT_BAD_SETTINGS = 2


def main() -> int:
    setup_logging()
    from .config import Settings
    from .job import run

    try:
        settings = load(Settings)
    except SettingsError as error:
        print(f"steward-loader: {error.message} The loader does not start.", file=sys.stderr)
        return EXIT_BAD_SETTINGS
    return run(settings)


if __name__ == "__main__":
    sys.exit(main())
