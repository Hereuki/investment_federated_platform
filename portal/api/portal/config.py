"""Settings of the portal image: environment variables only (docs/contracts/api/portal.md, 3).

One image, two containers. IFP_SERVICE says which one:

    IFP_SERVICE      container               what it does
    portal           portal-<cell>           serves the portal on port 8000
    portal-migrate   portal-migrate-<cell>   creates or upgrades the portal tables, then exits

Names and values: docs/contracts/topology.yaml, the two services above.
A missing or wrong variable stops the start with a plain message.

The serving container also needs its three key files (tokens.md, 1.4), read from
<IFP_KEYS_DIR>/own: assertion.key, django-secret.key, token-enc.key. A missing or malformed one
stops the start. The migration job has no key files.
"""

import os
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit

from pydantic import SecretStr, field_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings, SettingsError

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
    """What the serving container needs on top (the wiring variables of topology.yaml, then the
    settings with defaults built into the image)."""

    # PORTAL_PUBLIC_URL: The address a browser uses for this cell's portal. Builds the
    # redirect address of the sign-in and the one trusted origin.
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

    # ---- defaults built into the image (portal.md, 3, second table)
    # SESSION_IDLE_SECONDS: a web session unused for this long ends.
    session_idle_seconds: int = 1800
    # SESSION_MAX_SECONDS: a web session ends this long after sign-in.
    session_max_seconds: int = 28800
    # PORTAL_QUESTION_MAX_CHARS: longest question accepted.
    portal_question_max_chars: int = 2000
    # PORTAL_CELL_LINKS: the links of the cell switch, "<cell>=<url>,<cell>=<url>".
    portal_cell_links: str = "eu=http://localhost:8080,us=http://localhost:8081"
    # PORTAL_ALLOWED_HOSTS: host names Django accepts. Default localhost,127.0.0.1,edge,portal-<cell>.
    portal_allowed_hosts: str = ""
    # ASK_TIMEOUT_SECONDS: time limit of a call to ask-service (not of an event stream).
    ask_timeout_seconds: float = 10.0
    # RELAY_TIMEOUT_SECONDS: time limit of a relayed steward or oversight call.
    relay_timeout_seconds: float = 150.0
    # STREAM_SILENCE_SECONDS: an upstream event stream silent for this long is treated as lost.
    stream_silence_seconds: float = 45.0
    # PORTAL_DEV_DOCS: true serves the browsable API page at /api/docs.
    portal_dev_docs: bool = False

    @field_validator("portal_public_url", "ask_url", "keycloak_issuer", "keycloak_internal_url")
    @classmethod
    def _is_an_http_address(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("must be an http:// or https:// address")
        return value.rstrip("/")

    @field_validator("session_idle_seconds", "session_max_seconds", "portal_question_max_chars")
    @classmethod
    def _is_positive(cls, value: int) -> int:
        if value < 1:
            raise ValueError("must be a positive whole number")
        return value

    @field_validator("ask_timeout_seconds", "relay_timeout_seconds", "stream_silence_seconds")
    @classmethod
    def _is_a_positive_time(cls, value: float) -> float:
        if value <= 0:
            raise ValueError("must be a positive number of seconds")
        return value

    @field_validator("portal_cell_links")
    @classmethod
    def _links_are_cell_addresses(cls, value: str) -> str:
        cell_links(value)  # raises ValueError when malformed
        return value

    # ---- derived values
    def allowed_hosts(self) -> list[str]:
        names = [name.strip() for name in self.portal_allowed_hosts.split(",") if name.strip()]
        if not names:
            names = ["localhost", "127.0.0.1", "edge", f"portal-{self.ifp_cell}"]
        public = urlsplit(self.portal_public_url).hostname
        if public and public not in names:
            names.append(public)
        return names

    def realm_url(self, internal: bool) -> str:
        """The realm's address: as a browser sees it (KEYCLOAK_ISSUER), or inside Docker
        (KEYCLOAK_INTERNAL_URL + the issuer's path). keycloak-realm.md, 9."""
        if not internal:
            return self.keycloak_issuer
        return self.keycloak_internal_url + urlsplit(self.keycloak_issuer).path.rstrip("/")

    @property
    def login_cookie_name(self) -> str:
        return f"ifp_{self.ifp_cell}_login"

    @property
    def redirect_uri(self) -> str:
        return self.portal_public_url + "/api/v1/auth/callback"

    @property
    def platform_scope(self) -> str:
        return f"ifp-aud-platform-{self.ifp_cell}"


def cell_links(value: str) -> list[tuple[str, str]]:
    """'eu=http://localhost:8080,us=http://localhost:8081' -> [('eu', ...), ('us', ...)]."""
    links = []
    for part in value.split(","):
        cell, sep, url = part.strip().partition("=")
        if not sep or cell not in ("eu", "us") or urlsplit(url).scheme not in ("http", "https"):
            raise ValueError("must be <cell>=<address>,<cell>=<address> with cells eu and us")
        links.append((cell, url.rstrip("/")))
    return links


@dataclass(frozen=True)
class Keys:
    """The serving container's key material, read once at start."""

    django_secret: str
    token_enc: bytes


def load() -> DatabaseSettings:
    """The settings of this container: all of them when serving, the database only when migrating."""
    serving = os.environ.get("IFP_SERVICE", "").strip() != MIGRATE
    settings = ifp_settings.load(PortalSettings if serving else DatabaseSettings)
    if settings.portal_db_engine == "postgresql":
        ifp_settings.db_password(settings.portal_db_user)  # stops the start if it is missing
    return settings


def database_password(settings: DatabaseSettings) -> str:
    return ifp_settings.db_password(settings.portal_db_user)


def load_keys(keys_dir: str) -> Keys:
    """The three key files of the serving container (tokens.md, 1.4). Each is checked as the
    shared library checks key files (owner, mode 0400, shape). A missing or malformed file stops
    the start with a plain message: the portal does not start without them (portal.md, 12)."""
    from ifp_common import keys

    try:
        keys.load_private_key("assertion", keys_dir)
        django_secret = keys.load_secret("django-secret", keys_dir).decode("ascii")
        token_enc = keys.load_secret("token-enc", keys_dir)
    except keys.KeyFileError as exc:
        raise SettingsError(f"portal cannot start: {exc.detail} keys-init-<cell> writes the key files.") from None
    return Keys(django_secret=django_secret, token_enc=token_enc)
