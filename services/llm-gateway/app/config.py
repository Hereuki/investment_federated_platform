"""Settings of llm-gateway: environment variables only.

Names, defaults and meaning: docs/contracts/api/llm-gateway.md, section 3; the values the
platform gives: docs/contracts/topology.yaml, service llm-gateway-<cell>. The topology sets
the first fourteen; the others take their defaults. A missing or wrong variable stops the
start with a plain message.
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

    # ---- section 3 of the contract, with its defaults (the topology does not set them)
    # HOSTED_EFFORT: sent as output_config.effort.
    hosted_effort: Literal["low", "medium", "high", "max"] = "medium"
    # HOSTED_MAX_TOKENS: max_tokens of a hosted call.
    hosted_max_tokens: int = 4096
    # HOSTED_TIMEOUT_SECONDS: time limit of one hosted call.
    hosted_timeout_seconds: int = 120
    # HOSTED_REFUSAL_FALLBACK: default = the vendor's server-side fallback; off = none.
    hosted_refusal_fallback: Literal["default", "off"] = "default"
    # LOCAL_MAX_TOKENS: most tokens the local model may write.
    local_max_tokens: int = 512
    # LOCAL_TIMEOUT_SECONDS: time limit of one local call.
    local_timeout_seconds: int = 300
    # LOCAL_HEALTH_INTERVAL_SECONDS: how often GET /health of the llama.cpp server is asked; its
    # last answer is available.local (api/llm-gateway.md 5.3, branch 39).
    local_health_interval_seconds: int = 5
    # LOCAL_PROMPT_BUDGET_CHARS: largest transcript the local route accepts.
    local_prompt_budget_chars: int = 9000
    # LOCAL_RESULTS_RESERVE_CHARS: part of that budget kept free at open for this turn's envelopes.
    local_results_reserve_chars: int = 3000
    # LOCAL_FACTS_PER_ENVELOPE: most facts of one envelope shown to the local model.
    local_facts_per_envelope: int = 12
    # MAX_STEPS_PER_RUN: hard cap on steps of one run.
    max_steps_per_run: int = 8
    # MAX_ENVELOPES_PER_RUN: hard cap on envelopes handed back in one run.
    max_envelopes_per_run: int = 16
    # RUN_KEEP_SECONDS: how long a finished run stays readable in memory.
    run_keep_seconds: int = 900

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
            raise ValueError("must be eu or us: a gateway belongs to one cell")
        return value

    @field_validator("session_url", "opa_url", "audit_url", "local_llm_url", "hosted_base_url", "hosted_proxy_url")
    @classmethod
    def _is_an_address(cls, value: str) -> str:
        if not value.startswith(("http://", "https://")):
            raise ValueError("must be an address that starts with http:// or https://")
        return value.rstrip("/")

    @field_validator("hosted_max_tokens", "hosted_timeout_seconds", "local_max_tokens", "local_timeout_seconds",
                     "local_prompt_budget_chars", "local_facts_per_envelope", "max_steps_per_run",
                     "local_health_interval_seconds",
                     "max_envelopes_per_run", "run_keep_seconds")
    @classmethod
    def _positive(cls, value: int) -> int:
        if value < 1:
            raise ValueError("must be a whole number, at least 1")
        return value

    @field_validator("local_results_reserve_chars")
    @classmethod
    def _not_negative(cls, value: int) -> int:
        if value < 0:
            raise ValueError("must be a whole number, at least 0")
        return value

    @field_validator("max_envelopes_per_run")
    @classmethod
    def _at_most_sixteen(cls, value: int) -> int:
        if value > 16:
            raise ValueError("must be at most 16 (one hand-back holds at most 16 results)")
        return value

    def hosted_configured(self) -> bool:
        key = self.anthropic_api_key
        return key is not None and key.get_secret_value().strip() != ""


def load_settings() -> Settings:
    settings = ifp_settings.load(Settings)
    if settings.local_results_reserve_chars >= settings.local_prompt_budget_chars:
        raise ifp_settings.SettingsError(
            "llm-gateway cannot start: wrong value: LOCAL_RESULTS_RESERVE_CHARS must be smaller than "
            "LOCAL_PROMPT_BUDGET_CHARS.")
    return settings
