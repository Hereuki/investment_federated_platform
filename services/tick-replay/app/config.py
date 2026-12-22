"""Settings of tick-replay: environment variables only.

Names and values: docs/contracts/topology.yaml, service tick-replay-<cell>.
A missing or wrong variable stops the start with a plain message.
"""

from pydantic import field_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

IFP_SERVICE = "tick-replay"


class Settings(BaseSettings):
    # KAFKA_BOOTSTRAP: Address of this cell's Kafka broker.
    kafka_bootstrap: str
    # TICK_TOPIC: Name of the tick topic.
    tick_topic: str
    # TICK_RATE_PER_SECOND: How many ticks are published per second.
    tick_rate_per_second: float
    # SEED_VALUE: Seed of the synthetic tick generator.
    seed_value: int

    @field_validator("ifp_service")
    @classmethod
    def _is_this_service(cls, value: str) -> str:
        if value != IFP_SERVICE:
            raise ValueError(f"must be {IFP_SERVICE} for this image")
        return value


def load_settings() -> Settings:
    return ifp_settings.load(Settings)
