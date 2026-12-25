"""The application object for ifp_common.serve ("steward.main:app"), made by configure()."""

from __future__ import annotations

app = None
instance = None


def configure(settings) -> None:
    global app, instance
    from ifp_common.walls import WallScopes

    from .app import build_app
    from .instance import Instance

    instance = Instance(settings)
    app = build_app(settings, instance)
    app.state.wall_scopes = WallScopes.load()
