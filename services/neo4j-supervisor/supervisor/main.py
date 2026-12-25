"""The application object the launcher serves: supervisor.main:app.

__main__ calls configure() once with the loaded settings before the launcher imports `app`.
"""

from __future__ import annotations

import fastapi

from .app import build_app
from .manager import Manager
from .release import Release
from .settings import Settings

settings: Settings | None = None
manager: Manager | None = None
app: fastapi.FastAPI | None = None


def configure(loaded: Settings) -> None:
    global settings, manager, app
    settings = loaded
    release = Release()
    manager = Manager(loaded, release)
    app = build_app(loaded, manager, release)
