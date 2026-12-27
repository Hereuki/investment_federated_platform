"""Settings of registry-api: environment variables only.

Names and values: docs/contracts/api/registry-api.md, section 3, and docs/contracts/topology.yaml
(service registry-api-<cell>). A missing or wrong variable stops the start with a plain message.
"""

from pydantic import SecretStr, field_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

IFP_SERVICE = "registry-api"
MAX_SLOTS = 99  # slot identities are neo4j-slot-01 ... neo4j-slot-99


class Settings(BaseSettings):
    # PLATFORM_DB_HOST: host name of this cell's platform database server.
    platform_db_host: str
    # PLATFORM_DB_PORT: its port.
    platform_db_port: int = 5432
    # DB_NAME: name of this service's own database on that server.
    db_name: str = "registry"
    # IFP_PW_REGISTRY_OWNER: password of the database role registry_owner (migrations only).
    ifp_pw_registry_owner: SecretStr
    # IFP_PW_REGISTRY_APP: password of the database role registry_app (everything else).
    ifp_pw_registry_app: SecretStr
    # AUDIT_URL: address of this cell's audit-service.
    audit_url: str
    # REGISTRY_SLOT_COUNT: rows of reg.slot; must equal the number of Neo4j slot containers and
    # caps.slots_per_cell of the policy data (10: 8 live + 2 spare).
    registry_slot_count: int = 10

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
            raise ValueError("must be eu or us: a registry belongs to one cell")
        return value

    @field_validator("platform_db_port")
    @classmethod
    def _port_in_range(cls, value: int) -> int:
        if not 1 <= value <= 65535:
            raise ValueError("must be a port number from 1 to 65535")
        return value

    @field_validator("registry_slot_count")
    @classmethod
    def _slots_in_range(cls, value: int) -> int:
        if not 1 <= value <= MAX_SLOTS:
            raise ValueError(f"must be a whole number from 1 to {MAX_SLOTS}")
        return value

    @field_validator("audit_url")
    @classmethod
    def _is_an_address(cls, value: str) -> str:
        if not value.startswith(("http://", "https://")):
            raise ValueError("must be an address that starts with http:// or https://")
        return value.rstrip("/")


def load_settings() -> Settings:
    return ifp_settings.load(Settings)
