"""Settings of oversight-service: environment variables only.

Names and values: docs/contracts/topology.yaml, service oversight-service-<cell>, and
docs/contracts/api/oversight-service.md, section 3. A missing or wrong variable stops the start
with a plain message.
"""

from typing import Literal

from pydantic import Field, field_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

IFP_SERVICE = "oversight-service"


class Settings(BaseSettings):
    # KEYCLOAK_ISSUER: The issuer written in Keycloak tokens (the address a browser sees).
    keycloak_issuer: str
    # PLATFORM_AUDIENCE: The audience a Keycloak token must carry to be accepted in this cell.
    platform_audience: str
    # SESSION_URL: Address of this cell's session-service.
    session_url: str
    # REGISTRY_URL: Address of this cell's registry-api.
    registry_url: str
    # CATALOG_URL: Address of this cell's catalog-api.
    catalog_url: str
    # AUDIT_URL: Address of this cell's audit-service.
    audit_url: str
    # STEWARD_QUERY_URL: Address of this cell's steward-query.
    steward_query_url: str

    # ---- api/oversight-service.md, section 3, with their defaults (the topology does not set them)
    # KEYCLOAK_JWKS_CACHE_SECONDS: how long Keycloak's keys (from session-service) are kept.
    keycloak_jwks_cache_seconds: int = Field(default=600, ge=1, le=3600)
    # EXECUTE_ATTEMPTS: tries to execute an approved action while its approval token lives.
    execute_attempts: int = Field(default=3, ge=1, le=10)
    # ROLE_GATE: "on" in every real start. "off" only for the barrier test of contract case 23
    # (the stack's wall-tests run), which shows that steward-query and audit-service refuse a
    # data steward behind the gate on their own. Logged at start when off.
    role_gate: Literal["on", "off"] = "on"
    # STEWARD_ENGINE: the steward engine switch (branch 46; api/oversight-service.md 3, 5.6). ontop
    # (until branch 54; the default start sets neo4j from branch 53): the console offers sparql;
    # neo4j: cypher over a steward copy. steward-query has the same value; goes in 54.
    steward_engine: Literal["ontop", "neo4j"] = "ontop"

    @field_validator("ifp_service")
    @classmethod
    def _is_this_service(cls, value: str) -> str:
        if value != IFP_SERVICE:
            raise ValueError(f"must be {IFP_SERVICE} for this image")
        return value

    @field_validator("session_url", "registry_url", "catalog_url", "audit_url", "steward_query_url", "keycloak_issuer")
    @classmethod
    def _is_an_address(cls, value: str) -> str:
        if not value.startswith(("http://", "https://")):
            raise ValueError("must be an address that starts with http:// or https://")
        return value.rstrip("/")


def load_settings() -> Settings:
    return ifp_settings.load(Settings)
