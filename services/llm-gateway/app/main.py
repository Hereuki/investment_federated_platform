"""llm-gateway: enforcement point EP4, the only way to a language model
(docs/contracts/api/llm-gateway.md).

Started with: python -m ifp_common.serve app.main:app

Importing this module does the start-up work (app.startup): settings, keys, generated files.
The server listens only after that, so /healthz answers 200 only when the service's own
start-up work is done. release.loaded is written in the background after the server listens,
and runs whose session ended are closed every 30 seconds.
"""

from ifp_common.audit import AuditClient
from ifp_common.http import service_client
from ifp_common.logging import setup_logging

from app.api import Runtime, create_gateway_app
from app.backends import LlamaPlaceholder, StubBackend, hosted_placeholder
from app.config import load_settings
from app.routing import Router
from app.startup import prepare

settings = load_settings()
setup_logging()
prepared = prepare(settings)

runtime = Runtime(
    settings=settings,
    release=prepared.release,
    router=Router(settings.opa_url),
    audit=AuditClient(settings.audit_url),
    session_client=service_client("session-service", settings.session_url),
    keyset=prepared.keyset,
    question_key=prepared.question_key,
    backends={
        "local": StubBackend() if settings.local_route == "stub" else LlamaPlaceholder(settings.local_llm_url),
        "hosted": hosted_placeholder(settings.hosted_model),
    },
)
app = create_gateway_app(runtime)
