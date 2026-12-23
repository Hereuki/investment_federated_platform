"""oversight-service: steward and compliance actions (docs/contracts/api/oversight-service.md).

Started with: python -m ifp_common.serve app.main:app

Importing this module does the start-up work (app.startup): settings, keys, generated files.
The server listens only after that, so /healthz answers 200 only when it is done.
release.loaded is written in the background afterwards, retried until audit-service takes it.
"""

from ifp_common.logging import setup_logging

from app.api import create_oversight_app
from app.config import load_settings
from app.startup import build_runtime

settings = load_settings()
setup_logging()
app = create_oversight_app(build_runtime(settings))
