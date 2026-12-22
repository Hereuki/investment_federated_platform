"""Settings of projection-builder: environment variables only.

Names, values and defaults: docs/contracts/api/projection-builder.md, section 3, and
docs/contracts/topology.yaml, service projection-builder-<cell>.
A missing or wrong variable stops the start with a plain message.
"""

from pydantic import SecretStr, field_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

IFP_SERVICE = "projection-builder"


class Settings(BaseSettings):
    record_db_host: str
    record_db_port: int = 5432
    record_db_name: str = "record"
    ifp_pw_builder_reader: SecretStr
    serving_db_host: str
    serving_db_port: int = 5432
    serving_db_name: str = "serving"
    ifp_pw_builder: SecretStr
    ifp_pw_build_verifier: SecretStr
    registry_url: str
    session_url: str
    opa_url: str
    catalog_url: str
    audit_url: str
    embedding_url: str
    # {nn} is replaced by the two-digit slot number.
    slot_url_template: str
    slots_dir: str = "/run/ifp/slots"
    build_creds_dir: str = "/run/ifp/build-creds"
    build_row_cap: int = 50000
    builder_poll_seconds: int = 2
    builder_slot_ready_timeout_seconds: int = 180
    slot_drain_seconds: int = 30
    builder_embed_batch: int = 32
    builder_max_attempts: int = 3
    # The as-of date of every standing build; empty: today's date (UTC).
    ifp_demo_date: str | None = None
    # Where the generated files of the image are (generated-layout.md, 7.1).
    builder_generated_dir: str = "/app/generated"
    # Where the agents' test questions are (stand-in for generated/questions/, see README).
    builder_agents_dir: str = "/app/agents"

    @field_validator("ifp_service")
    @classmethod
    def _is_this_service(cls, value: str) -> str:
        if value != IFP_SERVICE:
            raise ValueError(f"must be {IFP_SERVICE} for this image")
        return value

    @field_validator("builder_embed_batch")
    @classmethod
    def _batch(cls, value: int) -> int:
        if not 1 <= value <= 32:
            raise ValueError("must be 1 to 32 (api/embedding.md, 3)")
        return value


def load_settings() -> Settings:
    return ifp_settings.load(Settings)
