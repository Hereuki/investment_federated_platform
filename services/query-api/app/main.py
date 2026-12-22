"""query-api, in any of its four modes (see app/config.py).

Mode agents (query-api-<cell>) serves the REST surface of the graph templates at demo depth
(app/agents.py). The other three modes are still the skeleton stub: GET /healthz and
GET /readyz answer 200, every other path 501 not_implemented.
"""

from ifp_common.stub import create_stub_app

from app.config import load_settings

settings = load_settings()
if settings.query_api_mode == "agents":
    from app.agents import create

    app = create(settings)
else:
    app = create_stub_app(settings)
