"""Settings of e2e: environment variables only.

Names and values: docs/contracts/topology.yaml, service e2e (only the common ones are set there;
the suite's own settings below all have defaults, the addresses a person uses).
A missing or wrong variable stops the start with a plain message.
"""

from pydantic import field_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

IFP_SERVICE = "e2e"


class Settings(BaseSettings):
    # The front door as a person's browser sees it. The job shares the network namespace of
    # edge, so these are edge's own ports.
    e2e_eu_url: str = "http://localhost:8080"  # E2E_EU_URL
    e2e_us_url: str = "http://localhost:8081"  # E2E_US_URL
    e2e_signin_url: str = "http://localhost:8082"  # E2E_SIGNIN_URL
    # How long one question may take, from Send to the filed answer (the stub answers in
    # seconds; the local model on CPU takes minutes).
    e2e_answer_timeout_s: int = 300  # E2E_ANSWER_TIMEOUT_S
    # Cases that change what other people of a shared platform see or use up a daily quota
    # (WEB-14's build on request) run only when this is true: the merge gate.
    e2e_gate: bool = False  # E2E_GATE
    # The person whose build-on-request quota the gate's WEB-14 may use (3 a day).
    e2e_build_user: str = "rob.risk"  # E2E_BUILD_USER

    @field_validator("ifp_service")
    @classmethod
    def _is_this_service(cls, value: str) -> str:
        if value != IFP_SERVICE:
            raise ValueError(f"must be {IFP_SERVICE} for this image")
        return value

    @field_validator("e2e_eu_url", "e2e_us_url", "e2e_signin_url")
    @classmethod
    def _is_an_origin(cls, value: str) -> str:
        if not value.startswith(("http://", "https://")) or value.rstrip("/").count("/") != 2:
            raise ValueError("must be an origin such as http://localhost:8080")
        return value.rstrip("/")

    @field_validator("e2e_answer_timeout_s")
    @classmethod
    def _is_positive(cls, value: int) -> int:
        if value < 10:
            raise ValueError("must be at least 10")
        return value


def load_settings() -> Settings:
    return ifp_settings.load(Settings)
