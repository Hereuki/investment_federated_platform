"""llm-egress: skeleton stub.

It reads its settings, answers GET /healthz and GET /readyz with 200, and answers every
other path with 501 not_implemented. The real service replaces create_stub_app() by
ifp_common.app.create_app() and adds its routes.

Already as in docs/contracts/api/llm-egress.md: the settings with their defaults; exit code 2
for an EGRESS_ALLOW that is not one host:port pair; and the readiness answer
{"status": "ready", "checks": {"config": true}} (the internet is not probed).
"""

from ifp_common.stub import create_stub_app

from app.config import load_settings

settings = load_settings()


async def _config_is_valid() -> bool:
    return True  # load_settings() has stopped the start otherwise


app = create_stub_app(settings, ready_checks={"config": _config_is_valid})
