"""ask-service: the way in for people (docs/contracts/api/ask-service.md).

Started with: python -m ifp_common.serve app.main:app

Importing this module does the start-up work (app.startup): settings, keys, generated files,
migrations, interrupted turns. The server listens only after that, so /healthz answers 200
only when the service's own start-up work is done. release.loaded is written in the
background after the server listens.
"""

from ifp_common.audit import AuditClient
from ifp_common.keycloak import KeycloakVerifier, session_service_jwks
from ifp_common.logging import setup_logging

from app.api import create_ask_app
from app.clients import Neighbours
from app.config import load_settings
from app.events import EventHub
from app.routing import Router
from app.runtime import Runtime
from app.startup import APP_ROLE, prepare
from app.store import PgStore, connector

settings = load_settings()
setup_logging()
prepared = prepare(settings)
neighbours = Neighbours(settings)

runtime = Runtime(
    settings=settings,
    release=prepared.release,
    store=PgStore(connector(
        host=settings.platform_db_host, port=settings.platform_db_port, dbname=settings.db_name,
        user=APP_ROLE, password=settings.ifp_pw_ask_app.get_secret_value(),
    )),
    neighbours=neighbours,
    audit=AuditClient(settings.audit_url),
    keycloak=KeycloakVerifier(
        settings.keycloak_issuer, session_service_jwks(settings.session_url), settings.platform_audience,
        [f"ifp-portal-{settings.ifp_cell}"], cache_seconds=settings.keycloak_jwks_cache_seconds,
    ),
    keyset=prepared.keyset,
    question_key=prepared.question_key,
    hub=EventHub(settings.event_buffer_seconds),
    router=Router(prepared.release, settings.ifp_cell, neighbours.embed, settings.min_similarity()),
)
app = create_ask_app(runtime)
