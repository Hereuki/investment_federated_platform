"""contract-tests: generated requests against every OpenAPI document an outside system can reach
(app/suite.py). Run with: python -m app

It reads its settings first; a missing or wrong setting stops the start with a plain message.
One line per check; exit code 0 when every check holds.
"""

import sys

from app.config import load_settings
from app.suite import run


def main() -> int:
    return run(load_settings())


if __name__ == "__main__":
    sys.exit(main())
