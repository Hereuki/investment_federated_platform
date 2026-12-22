"""query-api: skeleton stub, in any of its four modes (see app/config.py).

It reads its settings, answers GET /healthz and GET /readyz with 200, and answers every
other path with 501 not_implemented. The real service replaces create_stub_app() by
ifp_common.app.create_app() and adds the routes of its mode.
"""

from ifp_common.stub import create_stub_app

from app.config import load_settings

settings = load_settings()
app = create_stub_app(settings)
