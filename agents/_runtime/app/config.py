"""Settings of the agent runtime: environment variables only (api/agent-runtime.md, section 3).

One agent container serves exactly one agent and one wall scope. Its identity says both:
IFP_SERVICE = agent-<agent>-<scope>, for example agent-risk-m001.

Names and values: docs/contracts/topology.yaml, service agent-<agent>-<scope>-<cell>.
A missing or wrong variable stops the start with a plain message.
"""

from typing import Literal

from pydantic import Field, model_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

AGENTS = ("research", "risk", "client", "trading", "ops")


class Settings(BaseSettings):
    # AGENT_ID: Which of the five agents this container is.
    agent_id: Literal["research", "risk", "client", "trading", "ops"]
    # AGENT_WALL_SCOPE: The one wall scope this container serves, for example eu-m001.
    agent_wall_scope: str
    # AGENT_SURFACE: How the agent calls the query API: mcp or rest.
    agent_surface: Literal["mcp", "rest"]
    # QUERY_URL: Address of this cell's query-api (the agents instance).
    query_url: str
    # LLM_GATEWAY_URL: Address of this cell's llm-gateway.
    llm_gateway_url: str
    # AGENT_IMAGE: Set inside each agent image (agents/<agent>/Dockerfile) to the agent the
    # image was built for. Not set in the bare runtime image. Compose never sets it.
    agent_image: str | None = None
    # AGENT_MAX_CONCURRENT_RUNS: runs in progress at once.
    agent_max_concurrent_runs: int = Field(2, ge=1, le=8)
    # AGENT_RUN_TIMEOUT_SECONDS: a run is abandoned after this (a session lives 600 seconds).
    agent_run_timeout_seconds: int = Field(540, ge=5, le=600)
    # The most operations a guided run calls is a cap, not a setting: agent_guided_max_operations
    # in policy/caps.yaml (drawing 07, branch 45), read by app.main.Runtime from the caps file.

    @model_validator(mode="after")
    def _one_agent_one_scope(self) -> "Settings":
        prefix = self.ifp_cell + "-"
        if not self.agent_wall_scope.startswith(prefix) or self.agent_wall_scope == prefix:
            raise ValueError(f"AGENT_WALL_SCOPE must be a wall scope of cell {self.ifp_cell}, like {prefix}m001")
        scope = self.agent_wall_scope[len(prefix):]
        expected = f"agent-{self.agent_id}-{scope}"
        if self.ifp_service != expected:
            raise ValueError(f"IFP_SERVICE must be {expected} for this agent and wall scope")
        if self.agent_image is not None and self.agent_image != self.agent_id:
            raise ValueError(f"AGENT_ID must be {self.agent_image}: this image was built for that agent")
        return self

    @property
    def scope_slug(self) -> str:
        """The scope without its cell: m001 for eu-m001."""
        return self.agent_wall_scope[len(self.ifp_cell) + 1:]


# Settings that became caps in branch 45 (api/agent-runtime.md 3, case 20): a Compose file that
# still sets one is refused, the variable named.
RETIRED = {"AGENT_GUIDED_MAX_OPERATIONS": "agent_guided_max_operations"}


def load_settings() -> Settings:
    import os

    for name, cap in RETIRED.items():
        if os.environ.get(name, "").strip():
            raise ifp_settings.SettingsError(
                f"the agent runtime cannot start: the setting {name} is gone since branch 45; the number is the "
                f"cap {cap} of policy/caps.yaml.")
    return ifp_settings.load(Settings)
