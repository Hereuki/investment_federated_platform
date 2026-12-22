"""Settings of ingest-batch: environment variables only (api/ingest.md, A3).

Names and values: docs/contracts/topology.yaml, service ingest-batch-<cell>.
A missing or wrong variable stops the start with a plain message.
"""

from pydantic import SecretStr, field_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

IFP_SERVICE = "ingest-batch"


class Settings(BaseSettings):
    # RECORD_DB_HOST, RECORD_DB_PORT, RECORD_DB_NAME: this cell's record database.
    record_db_host: str
    record_db_name: str
    record_db_port: int = 5432
    # IFP_PW_RECORD_OWNER: role record_owner, used only to apply the migrations and fill ctl.wall.
    ifp_pw_record_owner: SecretStr
    # IFP_PW_INGEST_WRITER: role ingest_writer, everything else.
    ifp_pw_ingest_writer: SecretStr
    # CATALOG_URL, AUDIT_URL: this cell's catalog-api and audit-service.
    catalog_url: str
    audit_url: str
    # LANDING_DIRS: the landing roots, separated by a colon, read in this order.
    landing_dirs: str
    # INGEST_WAIT_SECONDS: how long to wait for a dependency before giving up.
    ingest_wait_seconds: int = 600
    # INGEST_GENERATED_DIR: the generated files of the image (a test may point elsewhere).
    ingest_generated_dir: str = "/app/generated"

    @field_validator("ifp_service")
    @classmethod
    def _is_this_service(cls, value: str) -> str:
        if value != IFP_SERVICE:
            raise ValueError(f"must be {IFP_SERVICE} for this image")
        return value


def load_settings() -> Settings:
    return ifp_settings.load(Settings)
