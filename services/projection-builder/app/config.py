"""Settings of projection-builder: environment variables only.

Names and values: docs/contracts/topology.yaml, service projection-builder-<cell>.
A missing or wrong variable stops the start with a plain message.
"""

from pydantic import SecretStr, field_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

IFP_SERVICE = "projection-builder"


class Settings(BaseSettings):
    # RECORD_DB_HOST: Host name of this cell's record database server.
    record_db_host: str
    # RECORD_DB_NAME: Name of the record database.
    record_db_name: str
    # IFP_PW_BUILDER_READER: Password of the database role builder_reader (reads the record
    # tables under row-level security).
    ifp_pw_builder_reader: SecretStr
    # SERVING_DB_HOST: Host name of this cell's serving database server (the build tables).
    serving_db_host: str
    # SERVING_DB_NAME: Name of the serving database.
    serving_db_name: str
    # IFP_PW_BUILDER: Password of the database role builder (writes and locks a build).
    ifp_pw_builder: SecretStr
    # IFP_PW_BUILD_VERIFIER: Password of the database role build_verifier (the independent
    # publish check).
    ifp_pw_build_verifier: SecretStr
    # REGISTRY_URL: Address of this cell's registry-api.
    registry_url: str
    # SESSION_URL: Address of this cell's session-service.
    session_url: str
    # OPA_URL: Address of this cell's policy engine (opa).
    opa_url: str
    # CATALOG_URL: Address of this cell's catalog-api.
    catalog_url: str
    # AUDIT_URL: Address of this cell's audit-service.
    audit_url: str
    # EMBEDDING_URL: Address of this cell's embedding model server.
    embedding_url: str
    # SLOT_URL_TEMPLATE: Address of an Ontop slot; {nn} is replaced by the two-digit slot
    # number.
    slot_url_template: str
    # SLOTS_DIR: Folder with one sub-folder per slot; the builder writes each slot's assignment
    # file there.
    slots_dir: str
    # BUILD_CREDS_DIR: Folder with one credential file per live build (tokens.md, section 6).
    build_creds_dir: str
    # BUILD_ROW_CAP: The most rows one build may hold.
    build_row_cap: int

    @field_validator("ifp_service")
    @classmethod
    def _is_this_service(cls, value: str) -> str:
        if value != IFP_SERVICE:
            raise ValueError(f"must be {IFP_SERVICE} for this image")
        return value


def load_settings() -> Settings:
    return ifp_settings.load(Settings)
