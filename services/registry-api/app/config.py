"""Settings of registry-api: environment variables only.

Names and values: docs/contracts/api/registry-api.md, section 3, and docs/contracts/topology.yaml
(service registry-api-<cell>). A missing or wrong variable stops the start with a plain message.
"""

from pydantic import SecretStr, field_validator, model_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

IFP_SERVICE = "registry-api"
MAX_SLOTS = 99  # slot identities are ontop-slot-01 ... ontop-slot-99 (until branch 54) and neo4j-slot-01 ...
# The pools a build of a projection is published to (drawing 07; api/registry-api.md, section 3):
# REGISTRY_ENGINE_<PROJECTION> = ontop (until branch 54), both (while its agent switches) or neo4j.
ENGINES = {"ontop": ("ontop",), "both": ("ontop", "neo4j"), "neo4j": ("neo4j",)}
PROJECTIONS = ("research", "risk", "client", "trading", "ops")


class Settings(BaseSettings):
    # PLATFORM_DB_HOST: host name of this cell's platform database server.
    platform_db_host: str
    # PLATFORM_DB_PORT: its port.
    platform_db_port: int = 5432
    # DB_NAME: name of this service's own database on that server.
    db_name: str = "registry"
    # IFP_PW_REGISTRY_OWNER: password of the database role registry_owner (migrations only).
    ifp_pw_registry_owner: SecretStr
    # IFP_PW_REGISTRY_APP: password of the database role registry_app (everything else).
    ifp_pw_registry_app: SecretStr
    # AUDIT_URL: address of this cell's audit-service.
    audit_url: str
    # REGISTRY_SLOT_COUNT: rows of reg.slot; must equal the number of slot containers.
    registry_slot_count: int = 10
    # REGISTRY_GRAPH_SLOT_COUNT: rows of reg.slot with pool 'neo4j'; must equal the number of Neo4j
    # slot containers (from branch 44: 2, the extra spares; goes in 54).
    registry_graph_slot_count: int = 0
    # REGISTRY_ENGINE_<PROJECTION>: ontop (default until branch 54), both or neo4j (goes in 54).
    registry_engine_research: str = "ontop"
    registry_engine_risk: str = "ontop"
    registry_engine_client: str = "ontop"
    registry_engine_trading: str = "ontop"
    registry_engine_ops: str = "ontop"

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
            raise ValueError("must be eu or us: a registry belongs to one cell")
        return value

    @field_validator("platform_db_port")
    @classmethod
    def _port_in_range(cls, value: int) -> int:
        if not 1 <= value <= 65535:
            raise ValueError("must be a port number from 1 to 65535")
        return value

    @field_validator("registry_slot_count")
    @classmethod
    def _slots_in_range(cls, value: int) -> int:
        if not 1 <= value <= MAX_SLOTS:
            raise ValueError(f"must be a whole number from 1 to {MAX_SLOTS}")
        return value

    @field_validator("registry_graph_slot_count")
    @classmethod
    def _graph_slots_in_range(cls, value: int) -> int:
        if not 0 <= value <= MAX_SLOTS:
            raise ValueError(f"must be a whole number from 0 to {MAX_SLOTS}")
        return value

    @field_validator("registry_engine_research", "registry_engine_risk", "registry_engine_client",
                     "registry_engine_trading", "registry_engine_ops")
    @classmethod
    def _is_an_engine(cls, value: str) -> str:
        if value not in ENGINES:
            raise ValueError("must be ontop, both or neo4j")
        return value

    @model_validator(mode="after")
    def _neo4j_needs_a_pool(self) -> "Settings":
        for projection in PROJECTIONS:
            if "neo4j" in self.engines_of(projection) and self.registry_graph_slot_count < 1:
                raise ValueError(f"REGISTRY_ENGINE_{projection.upper()} publishes to the Neo4j pool, but "
                                 "REGISTRY_GRAPH_SLOT_COUNT is 0")
        return self

    def engine_of(self, projection: str) -> str:
        """The engine of a projection: ontop, both or neo4j. A projection without a setting: ontop."""
        if projection not in PROJECTIONS:
            return "ontop"
        return getattr(self, f"registry_engine_{projection}")

    def engines_of(self, projection: str) -> tuple[str, ...]:
        """The pools a build of this projection is published to."""
        return ENGINES[self.engine_of(projection)]

    @field_validator("audit_url")
    @classmethod
    def _is_an_address(cls, value: str) -> str:
        if not value.startswith(("http://", "https://")):
            raise ValueError("must be an address that starts with http:// or https://")
        return value.rstrip("/")


def load_settings() -> Settings:
    return ifp_settings.load(Settings)
