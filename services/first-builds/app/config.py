"""Settings of first-builds: environment variables only.

Names, values and defaults: docs/contracts/api/jobs.md, section 5, and
docs/contracts/topology.yaml, service first-builds-<cell>.
A missing or wrong variable stops the start with a plain message.
"""

from pydantic import field_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

IFP_SERVICE = "first-builds"


class Settings(BaseSettings):
    # REGISTRY_URL: Address of this cell's registry-api.
    registry_url: str
    # FIRST_BUILDS_TIMEOUT_SECONDS: The longest time to wait for the builds in all, in seconds.
    # The stub does not wait.
    first_builds_timeout_seconds: int = 900
    # FIRST_BUILDS_STATUS_FILE: The file the outcome is written to (volume <cell>-status, read
    # by the welcome job).
    first_builds_status_file: str = "/status/first-builds.json"
    # FIRST_BUILDS_POLL_SECONDS: The pause between two polls of the registry. Not used by the stub.
    first_builds_poll_seconds: int = 5

    @field_validator("ifp_service")
    @classmethod
    def _is_this_service(cls, value: str) -> str:
        if value != IFP_SERVICE:
            raise ValueError(f"must be {IFP_SERVICE} for this image")
        return value


def load_settings() -> Settings:
    return ifp_settings.load(Settings)
