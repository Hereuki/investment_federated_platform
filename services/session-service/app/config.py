"""Settings of session-service: environment variables only.

Names and values: docs/contracts/api/session-service.md, section 3, and
docs/contracts/topology.yaml (service session-service-<cell>). A missing or wrong variable
stops the start with a plain message.
"""

from pydantic import SecretStr, field_validator, model_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

IFP_SERVICE = "session-service"


class Settings(BaseSettings):
    # PLATFORM_DB_HOST: host name of this cell's platform database server.
    platform_db_host: str
    # PLATFORM_DB_PORT: its port.
    platform_db_port: int = 5432
    # DB_NAME: name of this service's own database on that server.
    db_name: str = "session"
    # IFP_PW_SESSION_OWNER: password of the database role session_owner (migrations only).
    ifp_pw_session_owner: SecretStr
    # IFP_PW_SESSION_APP: password of the database role session_app (everything else).
    ifp_pw_session_app: SecretStr
    # KEYCLOAK_ISSUER: the issuer written in Keycloak tokens (the address a browser sees).
    # Compared with the claim iss; never fetched.
    keycloak_issuer: str
    # KEYCLOAK_INTERNAL_URL: address of Keycloak inside Docker, used to fetch its public keys.
    keycloak_internal_url: str
    # PLATFORM_AUDIENCE: the audience a Keycloak token must carry to be accepted in this cell.
    platform_audience: str
    # OPA_URL: address of this cell's policy engine (opa).
    opa_url: str
    # AUDIT_URL: address of this cell's audit-service.
    audit_url: str
    # SESSION_TTL_SECONDS: life of a session token (caps.session_ttl_seconds).
    session_ttl_seconds: int = 600
    # BUILD_TEST_TTL_SECONDS: life of a build_test session token.
    build_test_ttl_seconds: int = 900
    # APPROVAL_MAX_AUTH_AGE_SECONDS: "recent sign-in" for approval actions.
    approval_max_auth_age_seconds: int = 900
    # APPROVAL_PENDING_SECONDS: how long a request waits for a decision.
    approval_pending_seconds: int = 1800
    # APPROVAL_USE_SECONDS: how long an approved restriction or erasure may be used.
    approval_use_seconds: int = 600
    # ALL_WALLS_WINDOW_SECONDS: length of an all-walls window.
    all_walls_window_seconds: int = 1800
    # APPROVAL_TOKEN_TTL_SECONDS: life of an approval token.
    approval_token_ttl_seconds: int = 120
    # KEYCLOAK_JWKS_CACHE_SECONDS: how long the JWKS is kept.
    keycloak_jwks_cache_seconds: int = 600

    @field_validator("ifp_service")
    @classmethod
    def _is_this_service(cls, value: str) -> str:
        if value != IFP_SERVICE:
            raise ValueError(f"must be {IFP_SERVICE} for this image")
        return value

    @field_validator("ifp_cell")
    @classmethod
    def _is_a_cell(cls, value: str) -> str:
        if value == "global":
            raise ValueError("must be eu or us: a session service belongs to one cell")
        return value

    @field_validator("platform_db_port")
    @classmethod
    def _port_in_range(cls, value: int) -> int:
        if not 1 <= value <= 65535:
            raise ValueError("must be a port number from 1 to 65535")
        return value

    @field_validator("keycloak_internal_url", "opa_url", "audit_url", "keycloak_issuer")
    @classmethod
    def _is_an_address(cls, value: str) -> str:
        if not value.startswith(("http://", "https://")):
            raise ValueError("must be an address that starts with http:// or https://")
        return value.rstrip("/")

    @field_validator("session_ttl_seconds")
    @classmethod
    def _session_ttl(cls, value: int) -> int:
        # tokens.md, 3.1: exp = iat + 600 at most; every verifier refuses a longer one.
        if not 1 <= value <= 600:
            raise ValueError("must be a whole number of seconds from 1 to 600")
        return value

    @field_validator("build_test_ttl_seconds")
    @classmethod
    def _build_test_ttl(cls, value: int) -> int:
        if not 1 <= value <= 900:
            raise ValueError("must be a whole number of seconds from 1 to 900")
        return value

    @field_validator("approval_token_ttl_seconds")
    @classmethod
    def _approval_ttl(cls, value: int) -> int:
        if not 1 <= value <= 120:
            raise ValueError("must be a whole number of seconds from 1 to 120")
        return value

    @field_validator("approval_max_auth_age_seconds", "approval_pending_seconds", "approval_use_seconds",
                     "all_walls_window_seconds", "keycloak_jwks_cache_seconds")
    @classmethod
    def _positive(cls, value: int) -> int:
        if value < 1:
            raise ValueError("must be a whole number of seconds, at least 1")
        return value

    @model_validator(mode="after")
    def _audience_of_this_cell(self) -> "Settings":
        if self.platform_audience != f"ifp-platform-{self.ifp_cell}":
            raise ValueError(f"PLATFORM_AUDIENCE must be ifp-platform-{self.ifp_cell} in cell {self.ifp_cell}")
        return self


def load_settings() -> Settings:
    return ifp_settings.load(Settings)
