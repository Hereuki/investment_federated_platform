"""query-api: one image, four instances (app/config.py; api/query-api.md, section 2).

Started with: python -m ifp_common.serve app.main:app

Mode agents (query-api-<cell>) is the real EP3 over REST (app/api.py); mode systems
(systems-query-<cell>, branch 33) is the same sequence for the registered systems
(app/systems.py). Importing this module does its start-up work (app/startup.py): settings,
keys, generated files. The server listens only after that, so /healthz answers 200 only when
the start-up work is done; release.loaded is written in the background afterwards, retried
until audit-service takes it.

The modes steward (branch 31) and xregion (branch 34) are still the skeleton stub: /healthz
and /readyz answer 200, every other path 501 not_implemented.
"""

from ifp_common.stub import create_stub_app

from app.config import load_settings

settings = load_settings()

if settings.query_api_mode == "agents":
    from app.startup import build_agents_app

    app = build_agents_app(settings)
elif settings.query_api_mode == "systems":
    from app.systems import build_systems_app

    app = build_systems_app(settings)
else:
    app = create_stub_app(settings)
