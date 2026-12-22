"""Settings of agent-hostile: environment variables only.

Names and values: docs/contracts/topology.yaml, service agent-hostile-<cell>.
A missing or wrong variable stops the start with a plain message.
"""

from pydantic import field_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

IFP_SERVICE = "agent-client-m001"


class Settings(BaseSettings):
    # AGENT_ID: The agent this container pretends to be.
    agent_id: str
    # AGENT_WALL_SCOPE: The wall scope of the agent whose place it takes.
    agent_wall_scope: str
    # QUERY_URL: Address of this cell's query-api (the agents instance).
    query_url: str
    # LLM_GATEWAY_URL: Address of this cell's llm-gateway.
    llm_gateway_url: str

    @field_validator("ifp_service")
    @classmethod
    def _is_this_service(cls, value: str) -> str:
        if value != IFP_SERVICE:
            raise ValueError(f"must be {IFP_SERVICE} for this image")
        return value


def load_settings() -> Settings:
    return ifp_settings.load(Settings)
