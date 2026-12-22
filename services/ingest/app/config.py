"""Settings of ingest-batch: environment variables only (docs/contracts/api/ingest.md, A3).

Names and values: docs/contracts/topology.yaml, service ingest-batch-<cell>.
A missing or wrong variable stops the start with a plain message (exit code 1).
"""

from pydantic import SecretStr, field_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

IFP_SERVICE = "ingest-batch"


class Settings(BaseSettings):
    # RECORD_DB_HOST, RECORD_DB_PORT, RECORD_DB_NAME: this cell's record database.
    record_db_host: str
    record_db_port: int = 5432
    record_db_name: str = "record"
    # IFP_PW_RECORD_OWNER: role record_owner, used only to apply the migrations and add walls.
    ifp_pw_record_owner: SecretStr
    # IFP_PW_INGEST_WRITER: role ingest_writer, everything else.
    ifp_pw_ingest_writer: SecretStr
    # CATALOG_URL, AUDIT_URL: this cell's catalog-api and audit-service.
    catalog_url: str
    audit_url: str
    # LANDING_DIRS: landing roots separated by ":", read in this order.
    landing_dirs: str = "/landing/global:/landing/cell"
    # INGEST_WAIT_SECONDS: how long to wait for a dependency before giving up (exit code 3).
    ingest_wait_seconds: int = 600
    # INGEST_INSERT_ROWS: source lines per chunk, inserted with one statement per table.
    ingest_insert_rows: int = 1000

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
            raise ValueError("must be eu or us: ingestion runs in a cell")
        return value

    @field_validator("record_db_port")
    @classmethod
    def _is_a_port(cls, value: int) -> int:
        if not 0 < value < 65536:
            raise ValueError("must be a port number")
        return value

    @field_validator("ingest_wait_seconds", "ingest_insert_rows")
    @classmethod
    def _positive(cls, value: int) -> int:
        if value < 1:
            raise ValueError("must be a whole number from 1 up")
        return value

    @field_validator("landing_dirs")
    @classmethod
    def _full_paths(cls, value: str) -> str:
        parts = [part for part in value.split(":") if part]
        if not parts or not all(part.startswith("/") for part in parts):
            raise ValueError("must be full paths separated by a colon")
        return value


def load_settings() -> Settings:
    return ifp_settings.load(Settings)
