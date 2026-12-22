"""Settings of tick-ingest: environment variables only.

Names and values: docs/contracts/topology.yaml, service tick-ingest-<cell>.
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
    # RECORD_DB_NAME: Name of the record database.
    record_db_name: str
    # IFP_PW_TICK_WRITER: Password of the database role tick_writer (appends tick history).
    ifp_pw_tick_writer: SecretStr
    # LIVE_DB_HOST: Host name of this cell's live database server (latest tick values).
    live_db_host: str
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

    @field_validator("ifp_service")
    @classmethod
    def _is_this_service(cls, value: str) -> str:
        if value != IFP_SERVICE:
            raise ValueError(f"must be {IFP_SERVICE} for this image")
        return value


def load_settings() -> Settings:
    return ifp_settings.load(Settings)
