"""Settings of tick-ingest: environment variables only (docs/contracts/api/stream.md, 6.1).

Names and values: docs/contracts/topology.yaml, service tick-ingest-<cell>. The variables with a
default are not set by the topology; their defaults are those of stream.md, 6.1.
A missing or wrong variable stops the start with a plain message.
"""

from pydantic import SecretStr, field_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

IFP_SERVICE = "tick-ingest"


class Settings(BaseSettings):
    # KAFKA_BOOTSTRAP: Address of this cell's Kafka broker.
    kafka_bootstrap: str
    # TICK_TOPIC: Name of the tick topic.
    tick_topic: str
    # TICK_GROUP_ID: Kafka consumer group of this service.
    tick_group_id: str
    # RECORD_DB_HOST: Host name of this cell's record database server.
    record_db_host: str
    # RECORD_DB_PORT: its port.
    record_db_port: int = 5432
    # RECORD_DB_NAME: Name of the record database.
    record_db_name: str
    # IFP_PW_TICK_WRITER: Password of the database role tick_writer (appends tick history).
    ifp_pw_tick_writer: SecretStr
    # LIVE_DB_HOST: Host name of this cell's live database server (latest tick values).
    live_db_host: str
    # LIVE_DB_PORT: its port.
    live_db_port: int = 5432
    # LIVE_DB_NAME: Name of the live database.
    live_db_name: str
    # IFP_PW_LIVE_OWNER: Password of the database role live_owner (applies the migrations of the
    # live database).
    ifp_pw_live_owner: SecretStr
    # IFP_PW_LIVE_WRITER: Password of the database role live_writer (updates the latest values).
    ifp_pw_live_writer: SecretStr
    # AUDIT_URL: Address of this cell's audit-service.
    audit_url: str
    # CATALOG_URL: Address of this cell's catalog-api.
    catalog_url: str

    # ---- stream.md 6.1, with their defaults (the topology does not set them)
    # TICK_WINDOW_SECONDS: a window closes after this long ...
    tick_window_seconds: int = 5
    # TICK_WINDOW_MAX: ... or after this many messages.
    tick_window_max: int = 500
    # TICK_MAX_FUTURE_SECONDS: how far a tick's event time may lie ahead of the clock.
    tick_max_future_seconds: int = 5
    # TICK_FRESHNESS_SECONDS: how often catalog-api is told about the load.
    tick_freshness_seconds: int = 30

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
            raise ValueError("must be eu or us: tick ingestion runs in a cell")
        return value

    @field_validator("record_db_port", "live_db_port")
    @classmethod
    def _is_a_port(cls, value: int) -> int:
        if not 0 < value < 65536:
            raise ValueError("must be a port number")
        return value

    @field_validator("tick_window_seconds", "tick_window_max", "tick_freshness_seconds")
    @classmethod
    def _positive(cls, value: int) -> int:
        if value < 1:
            raise ValueError("must be a whole number from 1 up")
        return value

    @field_validator("tick_max_future_seconds")
    @classmethod
    def _not_negative(cls, value: int) -> int:
        if value < 0:
            raise ValueError("must be a whole number from 0 up")
        return value


def load_settings() -> Settings:
    return ifp_settings.load(Settings)
