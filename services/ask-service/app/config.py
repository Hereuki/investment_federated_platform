"""Settings of ask-service: environment variables only.

Names, defaults and meaning: docs/contracts/api/ask-service.md, section 3; the values the
platform gives: docs/contracts/topology.yaml, service ask-service-<cell>. The topology sets
the first sixteen; the others take their defaults. A missing or wrong variable stops the
start with a plain message.
"""

from decimal import Decimal, InvalidOperation

from pydantic import SecretStr, field_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

IFP_SERVICE = "ask-service"


class Settings(BaseSettings):
    # PLATFORM_DB_HOST: Host name of this cell's platform database server.
    platform_db_host: str
    # PLATFORM_DB_PORT: its port.
    platform_db_port: int = 5432
    # DB_NAME: Name of this service's own database on that server.
    db_name: str = "ask"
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
    # run ({scope} = the wall scope's slug).
    agent_url_template: str
    # XREGION_URL: Address of the cross-region broker.
    xregion_url: str

    # ---- section 3 of the contract, with its defaults (the topology does not set them)
    # RELAY_TIMEOUT_SECONDS: time limit of a call passed on to oversight-service (5.9).
    relay_timeout_seconds: int = 150
    # KEYCLOAK_JWKS_CACHE_SECONDS: how long Keycloak's keys are kept.
    keycloak_jwks_cache_seconds: int = 600
    # QUESTION_MAX_CHARS: longest question.
    question_max_chars: int = 2000
    # ROUTING_MIN_SIMILARITY: below this, automatic routing uses the role's default agent.
    routing_min_similarity: str = "0.60"
    # HISTORY_MAX_TURNS: earlier turns given to the gateway on a follow-up.
    history_max_turns: int = 5
    # TURN_TIMEOUT_SECONDS: longest agent run.
    turn_timeout_seconds: int = 540
    # BUILD_POLL_SECONDS: how often a requested build is looked at.
    build_poll_seconds: int = 5
    # BUILD_WAIT_MAX_SECONDS: longest wait for a requested build.
    build_wait_max_seconds: int = 1800
    # EVENT_BUFFER_SECONDS: how long a finished turn's events stay in memory.
    event_buffer_seconds: int = 600
    # MAX_RUNNING_TURNS_PER_PERSON: turns in progress per person.
    max_running_turns_per_person: int = 2

    @field_validator("ifp_service")
    @classmethod
    def _is_this_service(cls, value: str) -> str:
        if value != IFP_SERVICE:
            raise ValueError(f"must be {IFP_SERVICE} for this image")
        return value

    @field_validator("ifp_cell")
    @classmethod
    def _is_a_cell(cls, value: str) -> str:
        if value == "global":
            raise ValueError("must be eu or us: ask-service belongs to one cell")
        return value

    @field_validator("session_url", "registry_url", "query_url", "llm_gateway_url", "audit_url", "oversight_url",
                     "embedding_url", "xregion_url")
    @classmethod
    def _is_an_address(cls, value: str) -> str:
        if not value.startswith(("http://", "https://")):
            raise ValueError("must be an address that starts with http:// or https://")
        return value.rstrip("/")

    @field_validator("agent_url_template")
    @classmethod
    def _is_a_template(cls, value: str) -> str:
        if not value.startswith(("http://", "https://")) or "{agent}" not in value or "{scope}" not in value:
            raise ValueError("must be an address that starts with http:// and holds {agent} and {scope}")
        return value.rstrip("/")

    @field_validator("routing_min_similarity")
    @classmethod
    def _is_a_share(cls, value: str) -> str:
        try:
            number = Decimal(value)
        except (InvalidOperation, TypeError):
            raise ValueError("must be a decimal number between 0 and 1, for example 0.60") from None
        if not (Decimal(0) <= number <= Decimal(1)):
            raise ValueError("must be a decimal number between 0 and 1, for example 0.60")
        return value

    @field_validator("relay_timeout_seconds", "keycloak_jwks_cache_seconds", "question_max_chars",
                     "turn_timeout_seconds", "build_poll_seconds", "build_wait_max_seconds", "event_buffer_seconds",
                     "max_running_turns_per_person", "platform_db_port")
    @classmethod
    def _positive(cls, value: int) -> int:
        if value < 1:
            raise ValueError("must be a whole number, at least 1")
        return value

    @field_validator("history_max_turns")
    @classmethod
    def _history(cls, value: int) -> int:
        if not 0 <= value <= 5:
            raise ValueError("must be a whole number from 0 to 5 (the gateway takes at most five turns)")
        return value

    @field_validator("question_max_chars")
    @classmethod
    def _question(cls, value: int) -> int:
        if value > 2000:
            raise ValueError("must be at most 2000 (the gateway and the agents take at most 2000 characters)")
        return value

    def min_similarity(self) -> float:
        return float(Decimal(self.routing_min_similarity))


def load_settings() -> Settings:
    return ifp_settings.load(Settings)
