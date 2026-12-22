"""Settings of catalog-api: environment variables only.

Names and values: docs/contracts/topology.yaml, service catalog-api-<cell>.
A missing or wrong variable stops the start with a plain message.
"""

from pydantic import SecretStr, field_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

IFP_SERVICE = "catalog-api"


class Settings(BaseSettings):
    # PLATFORM_DB_HOST: Host name of this cell's platform database server.
    platform_db_host: str
    # DB_NAME: Name of this service's own database on that server.
    db_name: str
    # IFP_PW_CATALOG_OWNER: Password of the database role catalog_owner (applies the
    # migrations).
    ifp_pw_catalog_owner: SecretStr
    # IFP_PW_CATALOG_APP: Password of the database role catalog_app (day-to-day work).
    ifp_pw_catalog_app: SecretStr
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
