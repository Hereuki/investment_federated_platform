"""Settings of oversight-service: environment variables only.

Names and values: docs/contracts/topology.yaml, service oversight-service-<cell>.
A missing or wrong variable stops the start with a plain message.
"""

from pydantic import field_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

IFP_SERVICE = "oversight-service"


class Settings(BaseSettings):
    # KEYCLOAK_ISSUER: The issuer written in Keycloak tokens (the address a browser sees).
    keycloak_issuer: str
    # PLATFORM_AUDIENCE: The audience a Keycloak token must carry to be accepted in this cell.
    platform_audience: str
    # SESSION_URL: Address of this cell's session-service.
    session_url: str
    # REGISTRY_URL: Address of this cell's registry-api.
    registry_url: str
    # CATALOG_URL: Address of this cell's catalog-api.
    catalog_url: str
    # AUDIT_URL: Address of this cell's audit-service.
    audit_url: str
    # STEWARD_QUERY_URL: Address of this cell's steward-query.
    steward_query_url: str

    @field_validator("ifp_service")
    @classmethod
    def _is_this_service(cls, value: str) -> str:
        if value != IFP_SERVICE:
            raise ValueError(f"must be {IFP_SERVICE} for this image")
        return value


def load_settings() -> Settings:
    return ifp_settings.load(Settings)
