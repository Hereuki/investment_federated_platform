"""Settings of session-service: environment variables only.

Names and values: docs/contracts/topology.yaml, service session-service-<cell>, and
api/session-service.md, section 3. A missing or wrong variable stops the start.
"""

from pydantic import SecretStr, field_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

IFP_SERVICE = "session-service"


class Settings(BaseSettings):
    platform_db_host: str  # PLATFORM_DB_HOST
    platform_db_port: int = 5432  # PLATFORM_DB_PORT
    db_name: str  # DB_NAME
    ifp_pw_session_owner: SecretStr  # IFP_PW_SESSION_OWNER (migrations only)
    ifp_pw_session_app: SecretStr  # IFP_PW_SESSION_APP
    keycloak_issuer: str  # KEYCLOAK_ISSUER: the expected iss
    keycloak_internal_url: str  # KEYCLOAK_INTERNAL_URL: where the JWKS is fetched
    platform_audience: str  # PLATFORM_AUDIENCE: the expected aud
    opa_url: str  # OPA_URL
    audit_url: str  # AUDIT_URL
    session_ttl_seconds: int = 600  # SESSION_TTL_SECONDS
    keycloak_jwks_cache_seconds: int = 600  # KEYCLOAK_JWKS_CACHE_SECONDS

    @field_validator("ifp_service")
    @classmethod
    def _is_this_service(cls, value: str) -> str:
        if value != IFP_SERVICE:
            raise ValueError(f"must be {IFP_SERVICE} for this image")
        return value


def load_settings() -> Settings:
    return ifp_settings.load(Settings)
