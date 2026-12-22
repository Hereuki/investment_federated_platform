"""catalog-api: the thin catalog of one cell (docs/contracts/api/catalog-api.md).

Started with: python -m ifp_common.serve app.main:app

Importing this module does the start-up work (app.startup): settings, keys, migrations. The
server listens only after that, so /healthz answers 200 only when the service's own start-up
work is done. The audit event release.loaded is written in the background after the server
listens; until then every /v1/ route answers 503 catalog_api_unavailable.
"""

from ifp_common.audit import AuditClient
from ifp_common.logging import setup_logging

from app import db
from app.api import Runtime, create_catalog_app
from app.config import load_settings
from app.startup import APP_ROLE, prepare
from app.store import PgStore

settings = load_settings()
setup_logging()
keyset = prepare(settings)

runtime = Runtime(
    settings=settings,
    store=PgStore(db.Database(db.connector(
        host=settings.platform_db_host, port=settings.platform_db_port, dbname=settings.db_name,
        user=APP_ROLE, password=settings.ifp_pw_catalog_app.get_secret_value(),
    ))),
    audit=AuditClient(settings.audit_url),
)
app = create_catalog_app(runtime, keyset=keyset)
