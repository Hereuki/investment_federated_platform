"""Settings of projection-builder: environment variables only (api/projection-builder.md, 3).

Names and values: docs/contracts/topology.yaml, service projection-builder-<cell>.
A missing or wrong variable stops the start with a plain message that never shows a value.
"""

import datetime

from pydantic import SecretStr, field_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

IFP_SERVICE = "projection-builder"


class Settings(BaseSettings):
    # The system of record, read as builder_reader under row-level security.
    record_db_host: str
    record_db_port: int = 5432
    record_db_name: str = "record"
    ifp_pw_builder_reader: SecretStr
    # Where builds live: builder makes and fills a schema, build_verifier checks it.
    serving_db_host: str
    serving_db_port: int = 5432
    serving_db_name: str = "serving"
    ifp_pw_builder: SecretStr
    ifp_pw_build_verifier: SecretStr
    # Callees.
    registry_url: str
    session_url: str
    opa_url: str
    catalog_url: str
    audit_url: str
    embedding_url: str
    # http://ontop-slot-{nn}-<cell>:8000; {nn} is the slot number with two digits.
    slot_url_template: str
    # GRAPH_SLOT_URL_TEMPLATE (from branch 44): http://neo4j-slot-{nn}-<cell>:8000, the Neo4j
    # pool; empty = this cell has no Neo4j pool. Goes in 54 (its value moves into SLOT_URL_TEMPLATE).
    graph_slot_url_template: str = ""
    # Where the generated files are (the export plans under builder/); fixed in the image.
    generated_dir: str = "/app/generated"
    slots_dir: str = "/run/ifp/slots"
    build_creds_dir: str = "/run/ifp/build-creds"
    build_row_cap: int = 50000
    builder_poll_seconds: float = 2
    builder_slot_ready_timeout_seconds: float = 180
    slot_drain_seconds: float = 30
    builder_embed_batch: int = 32
    builder_max_attempts: int = 3
    # The as-of date of every standing build; not set (empty): today's date (UTC).
    ifp_demo_date: datetime.date | None = None
    standing_rebuild_after_hours: float = 84
    builder_refresh_seconds: float = 3600
    # How long a dependency that is down at start-up is waited for, per call, before the
    # loop goes round again (the loop itself never gives up).
    builder_wait_seconds: float = 10

    @field_validator("ifp_service")
    @classmethod
    def _is_this_service(cls, value: str) -> str:
        if value != IFP_SERVICE:
            raise ValueError(f"must be {IFP_SERVICE} for this image")
        return value

    @field_validator("slot_url_template")
    @classmethod
    def _has_slot_number(cls, value: str) -> str:
        if "{nn}" not in value:
            raise ValueError("must hold {nn}, the slot number with two digits")
        return value

    @field_validator("graph_slot_url_template")
    @classmethod
    def _graph_slot_number(cls, value: str) -> str:
        if value and "{nn}" not in value:
            raise ValueError("must hold {nn}, the slot number with two digits, or be empty")
        return value

    @field_validator("builder_embed_batch")
    @classmethod
    def _batch(cls, value: int) -> int:
        if not 1 <= value <= 32:
            raise ValueError("must be 1 to 32 (api/embedding.md, 3)")
        return value

    @field_validator("build_row_cap", "builder_max_attempts")
    @classmethod
    def _positive(cls, value: int) -> int:
        if value < 1:
            raise ValueError("must be at least 1")
        return value

    @field_validator("builder_poll_seconds", "builder_slot_ready_timeout_seconds", "slot_drain_seconds",

                     "standing_rebuild_after_hours", "builder_refresh_seconds", "builder_wait_seconds")
    @classmethod
    def _not_negative(cls, value: float) -> float:
        if value < 0:
            raise ValueError("must not be negative")
        return value


def load_settings() -> Settings:
    return ifp_settings.load(Settings)
