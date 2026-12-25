"""preflight: say whether Docker has enough memory and disk. Run with: python -m app

It prints plain text for a person (docs/contracts/api/jobs.md, section 1) and nothing else.
It ALWAYS exits with code 0: a small machine gets a warning, not a refused start.
"""

from __future__ import annotations

import os
import sys

from app import check

MEMINFO_PATH = "/proc/meminfo"
DISK_PATH = "/"


def run(environ: dict[str, str], meminfo_path: str = MEMINFO_PATH, disk_path: str = DISK_PATH) -> list[str]:
    """Measure and return the lines to print."""
    return check.report(
        check.read_memory_bytes(meminfo_path),
        check.read_free_disk_bytes(disk_path),
        check.read_processors(),
        check.parse_minimum(environ.get("PREFLIGHT_MIN_MEMORY_GB"), check.DEFAULT_MIN_MEMORY_GB),
        check.parse_minimum(environ.get("PREFLIGHT_MIN_DISK_GB"), check.DEFAULT_MIN_DISK_GB),
        check.parse_minimum(environ.get("PREFLIGHT_MIN_CPUS"), check.DEFAULT_MIN_CPUS),
    )


def main() -> int:
    try:
        lines = run(dict(os.environ))
    except Exception:  # always exit 0
        lines = [check.COULD_NOT_READ_MEMORY]
    print("\n".join(lines), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
