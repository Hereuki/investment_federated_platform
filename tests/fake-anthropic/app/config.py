"""Settings of fake-anthropic: environment variables only.

Names and values: docs/contracts/topology.yaml, service fake-anthropic-<cell> (no variable of
its own: the topology gives it only the common ones). What it accepts is fixed by
docs/contracts/api/llm-gateway.md, section 8, and written here as constants, not settings: the
stand-in must not be configurable into accepting what the vendor refuses.

A missing or wrong variable stops the start with a plain message.
"""

from pydantic import field_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

IFP_SERVICE = "fake-anthropic"

# Section 8 of the contract: the only key, model and fallback beta the fake accepts.
FAKE_KEY = "fake-key"
MODEL = "claude-opus-5-5"
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class Settings(BaseSettings):
    # No settings of its own: only the common ones (IFP_CELL, IFP_REGION, IFP_SERVICE, ...).

    @field_validator("ifp_service")
    @classmethod
    def _is_this_service(cls, value: str) -> str:
        if value != IFP_SERVICE:
            raise ValueError(f"must be {IFP_SERVICE} for this image")
        return value


def load_settings() -> Settings:
    return ifp_settings.load(Settings)
