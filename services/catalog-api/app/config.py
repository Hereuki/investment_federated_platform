"""Settings of catalog-api: environment variables only.

Names and values: docs/contracts/api/catalog-api.md, section 3, and docs/contracts/topology.yaml
(service catalog-api-<cell>). A missing or wrong variable stops the start with a plain message.
"""

from pydantic import SecretStr, field_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

IFP_SERVICE = "catalog-api"


class Settings(BaseSettings):
    # PLATFORM_DB_HOST: host name of this cell's platform database server.
    platform_db_host: str
    # PLATFORM_DB_PORT: its port.
    platform_db_port: int = 5432
    # DB_NAME: name of this service's own database on that server.
    db_name: str = "catalog"
    # IFP_PW_CATALOG_OWNER: password of the database role catalog_owner (migrations only).
    ifp_pw_catalog_owner: SecretStr
    # IFP_PW_CATALOG_APP: password of the database role catalog_app (everything else).
    ifp_pw_catalog_app: SecretStr
    # AUDIT_URL: address of this cell's audit-service.
    audit_url: str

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
            raise ValueError("must be eu or us: a catalog belongs to one cell")
        return value

    @field_validator("platform_db_port")
    @classmethod
    def _port_in_range(cls, value: int) -> int:
        if not 1 <= value <= 65535:
            raise ValueError("must be a port number from 1 to 65535")
        return value

    @field_validator("audit_url")
    @classmethod
    def _is_an_address(cls, value: str) -> str:
        if not value.startswith(("http://", "https://")):
            raise ValueError("must be an address that starts with http:// or https://")
        return value.rstrip("/")


def load_settings() -> Settings:
    return ifp_settings.load(Settings)
