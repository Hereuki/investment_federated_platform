"""session-service: turns a verified Keycloak token into the platform's own session token
(docs/contracts/api/session-service.md).

Started with: python -m ifp_common.serve app.main:app

Importing this module does the start-up work (app.startup): settings, keys, generated files,
migrations. The server listens only after that, so /healthz answers 200 only when the
service's own start-up work is done. release.loaded is written in the background after the
server listens, and expired sessions are closed once a minute.
"""

from ifp_common.audit import AuditClient
from ifp_common.keycloak import KeycloakVerifier
from ifp_common.logging import setup_logging

from app.api import Runtime, create_session_app
from app.config import load_settings
from app.opa import PolicyEngine
from app.startup import APP_ROLE, prepare
from app.store import PgStore, connector

settings = load_settings()
setup_logging()
prepared = prepare(settings)

runtime = Runtime(
    settings=settings,
    policy=prepared.policy,
    store=PgStore(connector(
        host=settings.platform_db_host, port=settings.platform_db_port, dbname=settings.db_name,
        user=APP_ROLE, password=settings.ifp_pw_session_app.get_secret_value(),
    )),
    audit=AuditClient(settings.audit_url),
    opa=PolicyEngine(settings.opa_url),
    keycloak=KeycloakVerifier(
        settings.keycloak_issuer, settings.keycloak_internal_url, settings.platform_audience,
        [f"ifp-portal-{settings.ifp_cell}"] + prepared.policy.system_clients(),
        cache_seconds=settings.keycloak_jwks_cache_seconds,
    ),
    keyset=prepared.keyset,
)
app = create_session_app(runtime)
