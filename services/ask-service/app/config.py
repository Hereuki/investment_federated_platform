"""Settings of ask-service: environment variables only.

Names and values: docs/contracts/topology.yaml, service ask-service-<cell>.
A missing or wrong variable stops the start with a plain message.
"""

from pydantic import SecretStr, field_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

IFP_SERVICE = "ask-service"


class Settings(BaseSettings):
    # PLATFORM_DB_HOST: Host name of this cell's platform database server.
    platform_db_host: str
    # DB_NAME: Name of this service's own database on that server.
    db_name: str
    # IFP_PW_ASK_OWNER: Password of the database role ask_owner (applies the migrations).
    ifp_pw_ask_owner: SecretStr
    # IFP_PW_ASK_APP: Password of the database role ask_app (day-to-day work).
    ifp_pw_ask_app: SecretStr
    # KEYCLOAK_ISSUER: The issuer written in Keycloak tokens (the address a browser sees).
    keycloak_issuer: str
    # PLATFORM_AUDIENCE: The audience a Keycloak token must carry to be accepted in this cell.
    platform_audience: str
    # SESSION_URL: Address of this cell's session-service.
    session_url: str
    # REGISTRY_URL: Address of this cell's registry-api.
    registry_url: str
    # QUERY_URL: Address of this cell's query-api (the agents instance).
    query_url: str
    # LLM_GATEWAY_URL: Address of this cell's llm-gateway.
    llm_gateway_url: str
    # AUDIT_URL: Address of this cell's audit-service.
    audit_url: str
    # OVERSIGHT_URL: Address of this cell's oversight-service.
    oversight_url: str
    # EMBEDDING_URL: Address of this cell's embedding model server.
    embedding_url: str
    # AGENT_URL_TEMPLATE: Address of an agent container; {agent} and {scope} are replaced per
    # run.
    agent_url_template: str
    # XREGION_URL: Address of the cross-region broker.
    xregion_url: str
    # Optional settings of api/ask-service.md, section 3 (not set by the topology).
    keycloak_jwks_cache_seconds: int = 600
    question_max_chars: int = 2000
    turn_timeout_seconds: int = 540
    event_buffer_seconds: int = 600
    max_running_turns_per_person: int = 2

    @field_validator("ifp_service")
    @classmethod
    def _is_this_service(cls, value: str) -> str:
        if value != IFP_SERVICE:
            raise ValueError(f"must be {IFP_SERVICE} for this image")
        return value


def load_settings() -> Settings:
    return ifp_settings.load(Settings)
