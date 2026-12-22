"""Settings of audit-service: environment variables only.

Names and values: docs/contracts/topology.yaml, service audit-service-<cell>.
A missing or wrong variable stops the start with a plain message.
"""

from pydantic import SecretStr, field_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

IFP_SERVICE = "audit-service"


class Settings(BaseSettings):
    # AUDIT_DB_HOST: Host name of this cell's audit database server.
    audit_db_host: str
    # AUDIT_DB_NAME: Name of the audit database.
    audit_db_name: str
    # IFP_PW_AUDIT_OWNER: Password of the database role audit_owner (applies the migrations).
    ifp_pw_audit_owner: SecretStr
    # IFP_PW_AUDIT_WRITER: Password of the database role audit_writer (appends events and
    # payloads).
    ifp_pw_audit_writer: SecretStr
    # ANCHOR_URL: Address of this cell's audit-anchor.
    anchor_url: str
    # AUDIT_ANCHOR_EVERY_EVENTS: An anchor is handed over after this many events.
    audit_anchor_every_events: int
    # AUDIT_ANCHOR_EVERY_SECONDS: An anchor is handed over at least this often, in seconds.
    audit_anchor_every_seconds: int

    @field_validator("ifp_service")
    @classmethod
    def _is_this_service(cls, value: str) -> str:
        if value != IFP_SERVICE:
            raise ValueError(f"must be {IFP_SERVICE} for this image")
        return value


def load_settings() -> Settings:
    return ifp_settings.load(Settings)
