"""Settings of sample-system: environment variables only.

Names and values: docs/contracts/topology.yaml, service sample-system-<cell>.
A missing or wrong variable stops the start with a plain message.
"""

from pydantic import SecretStr, field_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

IFP_SERVICE = "sys-sample-dashboard"


class Settings(BaseSettings):
    # DOOR_URL: Address of this cell's systems door.
    door_url: str
    # SYSTEM_CLIENT_ID: Keycloak client of this system.
    system_client_id: str = "sys-sample-dashboard"
    # SYSTEM_CLIENT_SECRET: Client secret of that Keycloak client.
    system_client_secret: SecretStr
    # SAMPLE_INTERVAL_SECONDS: Seconds between two rounds of calls.
    sample_interval_seconds: int = 60

    @field_validator("ifp_service")
    @classmethod
    def _is_this_service(cls, value: str) -> str:
        if value != IFP_SERVICE:
            raise ValueError(f"must be {IFP_SERVICE} for this image")
        return value


def load_settings() -> Settings:
    return ifp_settings.load(Settings)
