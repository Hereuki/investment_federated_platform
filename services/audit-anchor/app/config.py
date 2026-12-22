"""Settings of audit-anchor: environment variables only.

Names and values: docs/contracts/topology.yaml, service audit-anchor-<cell>;
docs/contracts/api/audit-service.md, section 9. A missing or wrong variable stops the
start with a plain message.

The service uses the settings helper of the shared package like every other in-house
service. Its memory limit is 64 MiB; README.md gives the measured figures.
"""

from pydantic import field_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

IFP_SERVICE = "audit-anchor"


class Settings(BaseSettings):
    # ANCHOR_FILE: the file anchor lines are appended to (volume <cell>-audit-anchor).
    anchor_file: str = "/anchor/anchor.log"

    @field_validator("ifp_service")
    @classmethod
    def _is_this_service(cls, value: str) -> str:
        if value != IFP_SERVICE:
            raise ValueError(f"must be {IFP_SERVICE} for this image")
        return value

    @field_validator("anchor_file")
    @classmethod
    def _is_a_path(cls, value: str) -> str:
        if not value.startswith("/") or value.endswith("/"):
            raise ValueError("must be the full path of a file")
        return value


def load_settings() -> Settings:
    return ifp_settings.load(Settings)
