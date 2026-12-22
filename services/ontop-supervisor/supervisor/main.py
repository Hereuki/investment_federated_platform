"""The application object the launcher serves: supervisor.main:app."""

from __future__ import annotations

from ifp_common.settings import load

from .app import build_app
from .manager import Manager
from .settings import Settings

settings = load(Settings)
manager = Manager(settings)
app = build_app(settings, manager)
