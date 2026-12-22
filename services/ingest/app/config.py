"""Settings of ingest: environment variables only.

Names and values: docs/contracts/topology.yaml, service ingest-batch-<cell>.
A missing or wrong variable stops the start with a plain message.
"""

from pydantic import SecretStr, field_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

IFP_SERVICE = "ingest-batch"


class Settings(BaseSettings):
    # RECORD_DB_HOST: Host name of this cell's record database server.
    record_db_host: str
    # RECORD_DB_NAME: Name of the record database.
    record_db_name: str
    # IFP_PW_RECORD_OWNER: Password of the database role record_owner (applies the record-table
    # migrations).
    ifp_pw_record_owner: SecretStr
    # IFP_PW_INGEST_WRITER: Password of the database role ingest_writer (appends tagged rows,
    # writes the quarantine).
    ifp_pw_ingest_writer: SecretStr
    # CATALOG_URL: Address of this cell's catalog-api.
    catalog_url: str
    # AUDIT_URL: Address of this cell's audit-service.
    audit_url: str
    # LANDING_DIRS: The folders with landing files, separated by a colon.
    landing_dirs: str

    @field_validator("ifp_service")
    @classmethod
    def _is_this_service(cls, value: str) -> str:
        if value != IFP_SERVICE:
            raise ValueError(f"must be {IFP_SERVICE} for this image")
        return value


def load_settings() -> Settings:
    return ifp_settings.load(Settings)
