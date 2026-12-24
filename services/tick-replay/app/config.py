"""Settings of tick-replay: environment variables only (docs/contracts/api/stream.md, 5.1).

Names and values: docs/contracts/topology.yaml, service tick-replay-<cell>. The variables with a
default are not set by the topology.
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
    # TICK_RATE_PER_SECOND: How many ticks are published per second over all series (the speed of
    # the replay); 0 publishes nothing.
    tick_rate_per_second: int
    # SEED_VALUE: Seed of the synthetic tick generator.
    seed_value: int

    # ---- not set by the topology (docs/test-plans/tick-replay.md, "What it must do" 4 and 5)
    # TICK_AWKWARD: also send the awkward cases the consumer must handle: one late tick, one
    # repeated tick, one tick for an unknown instrument and one malformed message, each once
    # after a start and each named in the run report. Off on the platform; on in the tests.
    tick_awkward: bool = False
    # TICK_LIMIT: stop after this many ticks of the walk and report; 0 = run for ever.
    tick_limit: int = 0

    @field_validator("ifp_service")
    @classmethod
    def _is_this_service(cls, value: str) -> str:
        if value != IFP_SERVICE:
            raise ValueError(f"must be {IFP_SERVICE} for this image")
        return value

    @field_validator("ifp_cell")
    @classmethod
    def _is_a_cell(cls, value: str) -> str:
        if value not in ("eu", "us"):
            raise ValueError("must be eu or us: the tick replay runs in a cell")
        return value

    @field_validator("tick_rate_per_second", "tick_limit")
    @classmethod
    def _not_negative(cls, value: int) -> int:
        if value < 0:
            raise ValueError("must be a whole number from 0 up")
        return value


def load_settings() -> Settings:
    return ifp_settings.load(Settings)
