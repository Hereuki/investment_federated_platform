"""tick-ingest: EP1 for ticks (docs/contracts/api/stream.md, section 6).

Started with: python -m ifp_common.serve app.main:app

Importing this module does the start-up work of stream.md 6.5, before the server listens (so
/healthz answers 200 only once it is done): settings; the generated files; the own assertion
key; the migrations of live-db and this cell's walls and region (as live_owner); ctl.wall (as
tick_writer); the consumer. Then, in the background: release.loaded (tried again until
audit-service takes it) and only after it the stream loop.

Nobody calls tick-ingest: it serves GET /healthz and GET /readyz on port 8000 for Docker and
404 on every other path. /readyz checks kafka, record_db, live_db and audit.
"""

from app.startup import build_app

app = build_app()
