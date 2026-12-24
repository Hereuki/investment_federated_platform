"""query-api: one image, four instances (app/config.py; api/query-api.md, section 2).

Started with: python -m ifp_common.serve app.main:app

Mode agents (query-api-<cell>) is the real EP3 over REST (app/api.py); mode systems
(systems-query-<cell>, branch 33) is the same sequence for the registered systems
(app/systems.py). Importing this module does its start-up work (app/startup.py): settings,
keys, generated files. The server listens only after that, so /healthz answers 200 only when
the start-up work is done; release.loaded is written in the background afterwards, retried
until audit-service takes it.

Mode steward (steward-query-<cell>, branch 31) is the steward route of section 8
(app/steward.py), with the same start-up rule. The mode xregion (branch 34) is still the
skeleton stub: /healthz and /readyz answer 200, every other path 501 not_implemented.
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
elif settings.query_api_mode == "steward":
    from app.steward import build_steward_app

    app = build_steward_app(settings)
else:
    app = create_stub_app(settings)
