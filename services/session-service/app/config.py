"""Settings of session-service: environment variables only.

Names and values: docs/contracts/topology.yaml, service session-service-<cell>.
A missing or wrong variable stops the start with a plain message.
"""

from pydantic import SecretStr, field_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

IFP_SERVICE = "session-service"


class Settings(BaseSettings):
    # PLATFORM_DB_HOST: Host name of this cell's platform database server.
    platform_db_host: str
    # DB_NAME: Name of this service's own database on that server.
    db_name: str
    # IFP_PW_SESSION_OWNER: Password of the database role session_owner (applies the
    # migrations).
    ifp_pw_session_owner: SecretStr
    # IFP_PW_SESSION_APP: Password of the database role session_app (day-to-day work).
    ifp_pw_session_app: SecretStr
    # KEYCLOAK_ISSUER: The issuer written in Keycloak tokens (the address a browser sees).
    keycloak_issuer: str
    # KEYCLOAK_INTERNAL_URL: Address of Keycloak inside Docker, used to fetch its public keys.
    keycloak_internal_url: str
    # PLATFORM_AUDIENCE: The audience a Keycloak token must carry to be accepted in this cell.
    platform_audience: str
    # OPA_URL: Address of this cell's policy engine (opa).
    opa_url: str
    # AUDIT_URL: Address of this cell's audit-service.
    audit_url: str

    @field_validator("ifp_service")
    @classmethod
    def _is_this_service(cls, value: str) -> str:
        if value != IFP_SERVICE:
            raise ValueError(f"must be {IFP_SERVICE} for this image")
        return value


def load_settings() -> Settings:
    return ifp_settings.load(Settings)
