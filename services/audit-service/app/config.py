"""Settings of audit-service: environment variables only.

Names, kinds and defaults: docs/contracts/api/audit-service.md, section 3; the values the
platform gives are in docs/contracts/topology.yaml, service audit-service-<cell>.
A missing or wrong variable stops the start with a plain message.
"""

from pydantic import SecretStr, field_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

IFP_SERVICE = "audit-service"


class Settings(BaseSettings):
    # AUDIT_DB_HOST: host name of this cell's audit database server.
    audit_db_host: str
    # AUDIT_DB_PORT
    audit_db_port: int = 5432
    # AUDIT_DB_NAME: name of the audit database.
    audit_db_name: str = "audit"
    # IFP_PW_AUDIT_OWNER: password of the database role audit_owner (migrations only).
    ifp_pw_audit_owner: SecretStr
    # IFP_PW_AUDIT_WRITER: password of the database role audit_writer (everything else).
    ifp_pw_audit_writer: SecretStr
    # ANCHOR_URL: address of this cell's audit-anchor.
    anchor_url: str
    # AUDIT_ANCHOR_EVERY_EVENTS: write an anchor after this many new events.
    audit_anchor_every_events: int = 100
    # AUDIT_ANCHOR_EVERY_SECONDS: or after this many seconds, if there is a new event that is
    # not itself anchor.written.
    audit_anchor_every_seconds: int = 60
    # AUDIT_MAX_PAYLOAD_BYTES: largest single payload.
    audit_max_payload_bytes: int = 1048576
    # AUDIT_MAX_PAYLOADS_PER_EVENT
    audit_max_payloads_per_event: int = 16
    # AUDIT_MAX_FIELDS_BYTES: largest "fields" object, as canonical JSON.
    audit_max_fields_bytes: int = 8192
    # AUDIT_OPEN_GRACE_SECONDS: an "opened" event younger than this is not yet reported as
    # unclosed by the verify command. 0 reports every unclosed one.
    audit_open_grace_seconds: int = 900
    # AUDIT_IDEMPOTENCY_SECONDS: how long a repeated idempotency_key returns the first answer.
    audit_idempotency_seconds: int = 120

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
            raise ValueError("must be eu or us: the audit trail belongs to one cell")
        return value

    @field_validator("audit_db_port")
    @classmethod
    def _is_a_port(cls, value: int) -> int:
        if not 1 <= value <= 65535:
            raise ValueError("must be a port number")
        return value

    @field_validator("audit_anchor_every_events", "audit_anchor_every_seconds", "audit_max_payload_bytes",
                     "audit_max_payloads_per_event", "audit_max_fields_bytes", "audit_idempotency_seconds")
    @classmethod
    def _is_positive(cls, value: int) -> int:
        if value < 1:
            raise ValueError("must be a whole number above 0")
        return value

    @field_validator("audit_open_grace_seconds")
    @classmethod
    def _is_not_negative(cls, value: int) -> int:
        if value < 0:
            raise ValueError("must be 0 or more")
        return value

    @field_validator("anchor_url")
    @classmethod
    def _is_an_address(cls, value: str) -> str:
        if not value.startswith("http://") or " " in value:
            raise ValueError("must be an http:// address inside the platform")
        return value.rstrip("/")


def load_settings() -> Settings:
    return ifp_settings.load(Settings)
