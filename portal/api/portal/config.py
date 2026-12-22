"""Settings of the portal image: environment variables only.

One image, two containers. IFP_SERVICE says which one:

    IFP_SERVICE      container               what it does
    portal           portal-<cell>           serves the portal on port 8000
    portal-migrate   portal-migrate-<cell>   creates or upgrades the portal tables, then exits

Names and values: docs/contracts/topology.yaml, the two services above.
A missing or wrong variable stops the start with a plain message.
"""

import os
from typing import Literal

from pydantic import SecretStr, field_validator

from ifp_common import settings as ifp_settings
from ifp_common.logging import log_event
from ifp_common.settings import BaseSettings

SERVE = "portal"
MIGRATE = "portal-migrate"


class DatabaseSettings(BaseSettings):
    """What both containers need: the database."""

    # PORTAL_DB_HOST: Host name of this cell's portal database server.
    portal_db_host: str
    # PORTAL_DB_NAME: Name of the portal database.
    portal_db_name: str
    # PORTAL_DB_USER: The database role to sign in as: portal_app (portal) or portal_owner
    # (portal-migrate). Its password is read from IFP_PW_<ROLE>.
    portal_db_user: str
    # PORTAL_DB_ENGINE: postgresql in every container. sqlite is for the unit tests only;
    # PORTAL_DB_NAME is then a file name.
    portal_db_engine: Literal["postgresql", "sqlite"] = "postgresql"

    @field_validator("ifp_service")
    @classmethod
    def _is_one_of_the_two(cls, value: str) -> str:
        if value not in (SERVE, MIGRATE):
            raise ValueError(f"must be {SERVE} or {MIGRATE} for this image")
        return value


class PortalSettings(DatabaseSettings):
    """What the serving container needs on top."""

    # PORTAL_PUBLIC_URL: The address a browser uses for this cell's portal.
    portal_public_url: str
    # ASK_URL: Address of this cell's ask-service, the portal's only platform address.
    ask_url: str
    # KEYCLOAK_ISSUER: The issuer written in Keycloak tokens (the address a browser sees).
    keycloak_issuer: str
    # KEYCLOAK_INTERNAL_URL: Address of Keycloak inside Docker, for the token traffic.
    keycloak_internal_url: str
    # OIDC_CLIENT_ID: The portal's Keycloak client in this cell.
    oidc_client_id: str
    # OIDC_CLIENT_SECRET: The secret of that client.
    oidc_client_secret: SecretStr
    # PLATFORM_AUDIENCE: The audience of the token the portal exchanges for platform calls.
    platform_audience: str
    # SESSION_COOKIE_NAME: Name of the session cookie. It carries the cell.
    session_cookie_name: str
    # CSRF_COOKIE_NAME: Name of the CSRF cookie. It carries the cell.
    csrf_cookie_name: str
    # COOKIE_SECURE: true to mark cookies "Secure" (HTTPS only). Off in this demo.
    cookie_secure: bool

    # Further settings with built-in defaults (docs/contracts/api/portal.md, section 3).
    session_idle_seconds: int = 1800
    session_max_seconds: int = 28800
    portal_question_max_chars: int = 2000
    portal_cell_links: str = "eu=http://localhost:8080,us=http://localhost:8081"
    ask_timeout_seconds: float = 10.0
    stream_silence_seconds: float = 45.0


def load() -> DatabaseSettings:
    """The settings of this container: all of them when serving, the database only when migrating."""
    serving = os.environ.get("IFP_SERVICE", "").strip() != MIGRATE
    settings = ifp_settings.load(PortalSettings if serving else DatabaseSettings)
    if settings.portal_db_engine == "postgresql":
        ifp_settings.db_password(settings.portal_db_user)  # stops the start if it is missing
    return settings


def database_password(settings: DatabaseSettings) -> str:
    return ifp_settings.db_password(settings.portal_db_user)


def django_secret_key(keys_dir: str) -> str:
    """Django's secret key: the file keys-init wrote (tokens.md, section 1.4).

    Skeleton only: if the file is not there, a random key is made for this process and a
    warning is logged. Nothing is signed with it yet. The portal branch must turn the missing
    file into a refusal to start.
    """
    path = os.path.join(keys_dir, "own", "django-secret.key")
    try:
        with open(path, encoding="ascii") as handle:
            key = handle.read().strip()
        if len(key) >= 50:
            return key
        reason = "too_short"
    except OSError as exc:
        reason = type(exc).__name__
    if os.environ.get("IFP_SERVICE", "").strip() == SERVE:
        log_event("portal.django_secret_not_read", "warning", reason=reason)
    import secrets

    return secrets.token_urlsafe(64)
