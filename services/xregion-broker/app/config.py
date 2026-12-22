"""Settings of xregion-broker: environment variables only.

Names and values: docs/contracts/topology.yaml, service xregion-broker.
A missing or wrong variable stops the start with a plain message.
"""

from pydantic import field_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

IFP_SERVICE = "xregion-broker"


class Settings(BaseSettings):
    # XR_SESSION_URL_EU: Address of the EU cell's session-service.
    xr_session_url_eu: str
    # XR_SESSION_URL_US: Address of the US cell's session-service.
    xr_session_url_us: str
    # XR_QUERY_URL_EU: Address of the EU cell's xregion-query.
    xr_query_url_eu: str
    # XR_QUERY_URL_US: Address of the US cell's xregion-query.
    xr_query_url_us: str

    @field_validator("ifp_service")
    @classmethod
    def _is_this_service(cls, value: str) -> str:
        if value != IFP_SERVICE:
            raise ValueError(f"must be {IFP_SERVICE} for this image")
        return value


def load_settings() -> Settings:
    return ifp_settings.load(Settings)
