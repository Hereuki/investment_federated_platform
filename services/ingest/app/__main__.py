"""ingest-batch: python -m app is python -m app.cli run (see app/cli.py)."""

import sys

from app.cli import main

if __name__ == "__main__":
    sys.exit(main(["run"] + sys.argv[1:]))
