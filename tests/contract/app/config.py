"""Settings of contract-tests: environment variables only.

Names and values: docs/contracts/topology.yaml, service contract-tests-<cell>.
A missing or wrong variable stops the start with a plain message.
"""

from pydantic import field_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

IFP_SERVICE = "sys-sample-dashboard"


class Settings(BaseSettings):
    # No settings of its own yet: only the common ones (IFP_CELL, IFP_REGION, IFP_SERVICE, ...).

    @field_validator("ifp_service")
    @classmethod
    def _is_this_service(cls, value: str) -> str:
        if value != IFP_SERVICE:
            raise ValueError(f"must be {IFP_SERVICE} for this image")
        return value


def load_settings() -> Settings:
    return ifp_settings.load(Settings)
