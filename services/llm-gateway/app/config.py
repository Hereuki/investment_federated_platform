"""Settings of llm-gateway: environment variables only.

Names and values: docs/contracts/topology.yaml, service llm-gateway-<cell>.
A missing or wrong variable stops the start with a plain message.
"""

from typing import Literal

from pydantic import SecretStr, field_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

IFP_SERVICE = "llm-gateway"


class Settings(BaseSettings):
    # SESSION_URL: Address of this cell's session-service.
    session_url: str
    # OPA_URL: Address of this cell's policy engine (opa).
    opa_url: str
    # AUDIT_URL: Address of this cell's audit-service.
    audit_url: str
    # LOCAL_ROUTE: Which local model answers: the llama.cpp server, or the built-in stub model.
    local_route: Literal["llama", "stub"]
    # LOCAL_LLM_URL: Address of this cell's local model server.
    local_llm_url: str
    # LOCAL_PLAN_MODE: Plan mode of the local route.
    local_plan_mode: Literal["guided", "model"]
    # HOSTED_PLAN_MODE: Plan mode of the hosted route.
    hosted_plan_mode: Literal["guided", "model"]
    # ANTHROPIC_API_KEY: Key of the hosted model. Empty or not set = the hosted route answers
    # "not configured". Never has a default.
    anthropic_api_key: SecretStr | None = None
    # HOSTED_BASE_URL: Address of the hosted model API.
    hosted_base_url: str
    # HOSTED_MODEL: Name of the hosted model.
    hosted_model: str
    # HOSTED_PROXY_URL: Address of llm-egress, the only way towards the internet.
    hosted_proxy_url: str
    # CELL_SYNTHETIC_DEMO: true if this cell uses the synthetic-demo allowance for model
    # routing.
    cell_synthetic_demo: bool
    # Optional limits of api/llm-gateway.md, section 3 (not set by the topology).
    max_steps_per_run: int = 8
    max_envelopes_per_run: int = 16
    local_facts_per_envelope: int = 12
    run_keep_seconds: int = 900

    @field_validator("ifp_service")
    @classmethod
    def _is_this_service(cls, value: str) -> str:
        if value != IFP_SERVICE:
            raise ValueError(f"must be {IFP_SERVICE} for this image")
        return value


def load_settings() -> Settings:
    return ifp_settings.load(Settings)
