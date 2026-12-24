"""Settings of contract-tests: environment variables only.

Names and values: docs/contracts/topology.yaml, service contract-tests-<cell>.
A missing or wrong variable stops the start with a plain message.
"""

from pydantic import SecretStr, field_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

IFP_SERVICE = "sys-sample-dashboard"


class Settings(BaseSettings):
    door_url: str  # DOOR_URL: the systems door as an outside system sees it (http://localhost:<port>)
    system_client_id: str  # SYSTEM_CLIENT_ID: the Keycloak client of the registered system
    system_client_secret: SecretStr  # SYSTEM_CLIENT_SECRET: its client secret (never logged)

    @field_validator("ifp_service")
    @classmethod
    def _is_this_service(cls, value: str) -> str:
        if value != IFP_SERVICE:
            raise ValueError(f"must be {IFP_SERVICE} for this image")
        return value

    @field_validator("door_url")
    @classmethod
    def _is_http(cls, value: str) -> str:
        if not value.startswith("http://"):
            raise ValueError("must be an http:// address")
        return value.rstrip("/")


def load_settings() -> Settings:
    return ifp_settings.load(Settings)
