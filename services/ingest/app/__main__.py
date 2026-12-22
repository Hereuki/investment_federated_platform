"""ingest-batch: python -m app is the same as python -m app.cli run."""

import sys

from app.cli import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or ["run"]))
