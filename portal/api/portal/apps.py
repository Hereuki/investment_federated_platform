"""The Django application of the portal project itself. It has no tables.

It does two things:
- after every "migrate" it gives the role of the serving container (portal_app) its rights on
  the tables the owner role (portal_owner) created. The database image creates the two roles
  and the database only (deploy/db/portal/);
- it logs an exception nobody handled by its type and place only (never its message).
"""

import re
import sys

from django.apps import AppConfig
from django.conf import settings
from django.core.signals import got_request_exception
from django.db import connections
from django.db.models.signals import post_migrate

from ifp_common.logging import log_event, where

_ROLE_NAME = re.compile(r"^[a-z][a-z0-9_]*$")


def grant_app_role(sender, using: str = "default", **kwargs) -> None:
    """SELECT, INSERT, UPDATE, DELETE on every table of schema public for portal_app
    (data-model.md, section 7). PostgreSQL only. Safe to run again.
    """
    connection = connections[using]
    if connection.vendor != "postgresql":
        return
    role = settings.PORTAL_APP_ROLE
    if not _ROLE_NAME.match(role):
        raise ValueError("PORTAL_APP_ROLE is not a role name")
    quoted = connection.ops.quote_name(role)
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_user")
        if cursor.fetchone()[0] == role:
            return  # migrate was run as the app role itself: nothing to grant
        cursor.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [role])
        if cursor.fetchone() is None:
            log_event("portal_migrate.app_role_missing", "warning")
            return
        cursor.execute(f"GRANT USAGE ON SCHEMA public TO {quoted}")
        cursor.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {quoted}")
        cursor.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {quoted}")
    log_event("portal_migrate.app_role_granted")


def log_unhandled_exception(sender, request=None, **kwargs) -> None:
    """Django calls this for an exception nobody handled, just before it answers 500."""
    exc = sys.exc_info()[1]
    if exc is not None:
        log_event("internal_error", "error", exception=type(exc).__name__, at=where(exc))


class PortalConfig(AppConfig):
    name = "portal"
    verbose_name = "Portal"

    def ready(self) -> None:
        # Django sends post_migrate once for each installed application that has tables.
        # The grants are safe to repeat.
        post_migrate.connect(grant_app_role, dispatch_uid="portal.grant_app_role")
        got_request_exception.connect(log_unhandled_exception, dispatch_uid="portal.log_unhandled_exception")
