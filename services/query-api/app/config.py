"""Settings of query-api: environment variables only.

One image, four instances. QUERY_API_MODE says which instance a container is. Each mode has
its own identity (IFP_SERVICE) and its own list of settings:

    QUERY_API_MODE   IFP_SERVICE      container
    agents           query-api        query-api-<cell>       EP3, agents only
    steward          steward-query    steward-query-<cell>   free-form read-only SPARQL for stewards
    systems          systems-query    systems-query-<cell>   the door for other internal systems
    xregion          xregion-query    xregion-query-<cell>   aggregate-only answers

Names and values: docs/contracts/topology.yaml, the four services above.
A missing or wrong variable stops the start with a plain message.

The engine switch per contract, QUERY_ENGINE_<CONTRACT> (ontop | neo4j, default ontop), has a
name per contract, so it is read by app/engine.py, not here. The caps (the budget of a
traversal or algorithm, the lock's wait, the calls per session and per person) are no setting:
they come from policy/caps.yaml through generated/policy/data.json.
"""

import os
from typing import Literal

from pydantic import Field, SecretStr, model_validator

from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

IDENTITY_OF_MODE = {
    "agents": "query-api",
    "steward": "steward-query",
    "systems": "systems-query",
    "xregion": "xregion-query",
}


class QuerySettings(BaseSettings):
    """What all four modes share."""

    # QUERY_API_MODE: Which of the four instances this container is.
    query_api_mode: Literal["agents", "steward", "systems", "xregion"]
    # SESSION_URL: Address of this cell's session-service.
    session_url: str
    # OPA_URL: Address of this cell's policy engine (opa).
    opa_url: str
    # REGISTRY_URL: Address of this cell's registry-api.
    registry_url: str
    # AUDIT_URL: Address of this cell's audit-service.
    audit_url: str

    # ---- api/query-api.md, section 3, with their defaults (the topology does not set them)
    # QUERY_TIMEOUT_SECONDS: time limit of one operation.
    query_timeout_seconds: int = Field(default=20, ge=1, le=120)

    @model_validator(mode="after")
    def _identity_matches_mode(self) -> "QuerySettings":
        expected = IDENTITY_OF_MODE[self.query_api_mode]
        if self.ifp_service != expected:
            raise ValueError(f"IFP_SERVICE must be {expected} when QUERY_API_MODE is {self.query_api_mode}")
        if "graph_slot_url_template" in type(self).model_fields and self.graph_slot_url_template is None:
            # the settings are frozen: the default is set once, here
            object.__setattr__(self, "graph_slot_url_template", f"http://neo4j-slot-{{nn}}-{self.ifp_cell}:8000")
        if getattr(self, "graph_slot_url_template", None) is not None and "{nn}" not in self.graph_slot_url_template:
            raise ValueError("GRAPH_SLOT_URL_TEMPLATE must hold {nn}, the place of the slot number")
        return self


class AgentsSettings(QuerySettings):
    """query-api-<cell>: the instance the agents call."""

    # CATALOG_URL: Address of this cell's catalog-api.
    catalog_url: str
    # EMBEDDING_URL: Address of this cell's embedding model server.
    embedding_url: str
    # SLOT_URL_TEMPLATE: Address of an Ontop slot; {nn} is replaced by the two-digit slot number.
    slot_url_template: str
    # GRAPH_SLOT_URL_TEMPLATE: Address of a Neo4j slot supervisor; {nn} is replaced by the
    # two-digit slot number (drawing 07). Default http://neo4j-slot-{nn}-<cell>:8000.
    graph_slot_url_template: str | None = None
    # SERVING_DB_HOST: Host name of this cell's serving database server (the build tables).
    serving_db_host: str
    # SERVING_DB_NAME: Name of the serving database.
    serving_db_name: str
    # LIVE_DB_HOST: Host name of this cell's live database server (latest tick values).
    live_db_host: str
    # LIVE_DB_NAME: Name of the live database.
    live_db_name: str
    # IFP_PW_LIVE_READER: Password of the database role live_reader (reads the latest values).
    ifp_pw_live_reader: SecretStr
    # BUILD_CREDS_DIR: Folder with one credential file per live build (tokens.md, section 6).
    build_creds_dir: str
    # XREGION_URL: Address of the cross-region broker .
    xregion_url: str

    # ---- api/query-api.md, section 3, with their defaults (the topology does not set them)
    # QUERY_ENGINE: how a compiled graph template is run: through the build's slot (ontop) or
    # as the template's stored SQL on serving-db (translated_sql, the reserved fall-back).
    query_engine: Literal["ontop", "translated_sql"] = "ontop"
    # BUILD_DB_POOL_MAX: connections per build at most (the build's reader may have 8; the slot takes 4).
    build_db_pool_max: int = Field(default=4, ge=1, le=4)
    # LIVE_FRESH_SECONDS: a live value older than this has freshness_ok = false.
    live_fresh_seconds: int = Field(default=60, ge=1)
    # MCP_ALLOWED_HOSTS: host names the MCP library answers to.
    mcp_allowed_hosts: str = "*"


class StewardSettings(QuerySettings):
    """steward-query-<cell>: the steward route."""

    # STEWARD_ONTOP_URL: Address of the steward Ontop endpoint (rows behind no wall). Default
    # http://ontop-steward-<cell>:8000 (api/query-api.md 3); the endpoints leave the default start
    # in branch 53 and the setting goes in 54.
    steward_ontop_url: str | None = None
    # STEWARD_ALLWALLS_ONTOP_URL: Address of the all-walls steward Ontop endpoint. Default
    # http://ontop-steward-allwalls-<cell>:8000.
    steward_allwalls_ontop_url: str | None = None

    # ---- api/query-api.md, section 3, with its default (the topology does not set it)
    # STEWARD_ROW_LIMIT: most rows of one steward query.
    steward_row_limit: int = Field(default=1000, ge=1, le=10000)

    # ---- the steward engine switch (branch 46; drawing 07; api/query-api.md 3 and 8.2): the
    # default was ontop until branch 53, which sets neo4j. STEWARD_ENGINE=neo4j serves
    # POST /v1/steward/cypher on the steward copies (the ready instance with the newer load stamp);
    # ontop serves POST /v1/steward/sparql (until branch 54). The setting goes in 54.
    steward_engine: Literal["ontop", "neo4j"] = "neo4j"
    # STEWARD_NEO4J_URLS: the two instances of the steward_ro copy (a, b), comma separated.
    # Default http://neo4j-steward-a-<cell>:8000,http://neo4j-steward-b-<cell>:8000.
    steward_neo4j_urls: str | None = None
    # STEWARD_ALLWALLS_NEO4J_URLS: the two instances of the all-walls copy (a, b), comma separated.
    # Default the two neo4j-steward-allwalls-<a|b>-<cell> instances.
    steward_allwalls_neo4j_urls: str | None = None

    @model_validator(mode="after")
    def _neo4j_urls(self):
        # The defaults of api/query-api.md 3 name the cell's own containers; the settings are
        # frozen, so they are set once, here.
        cell = self.ifp_cell
        for name, value in (
                ("steward_ontop_url", f"http://ontop-steward-{cell}:8000"),
                ("steward_allwalls_ontop_url", f"http://ontop-steward-allwalls-{cell}:8000"),
                ("steward_neo4j_urls", f"http://neo4j-steward-a-{cell}:8000,http://neo4j-steward-b-{cell}:8000"),
                ("steward_allwalls_neo4j_urls",
                 f"http://neo4j-steward-allwalls-a-{cell}:8000,http://neo4j-steward-allwalls-b-{cell}:8000")):
            if getattr(self, name) is None:
                object.__setattr__(self, name, value)
        if self.steward_engine == "neo4j":
            for name in ("steward_neo4j_urls", "steward_allwalls_neo4j_urls"):
                urls = [u.strip() for u in (getattr(self, name) or "").split(",") if u.strip()]
                if len(urls) != 2 or not all(u.startswith(("http://", "https://")) for u in urls):
                    raise ValueError(f"{name.upper()} must name the two instances (a, b) when STEWARD_ENGINE is neo4j")
        return self


class SystemsSettings(QuerySettings):
    """systems-query-<cell>: the door for other registered internal systems."""

    # CATALOG_URL: Address of this cell's catalog-api.
    catalog_url: str
    # SLOT_URL_TEMPLATE: Address of an Ontop slot; {nn} is replaced by the two-digit slot number.
    slot_url_template: str
    # GRAPH_SLOT_URL_TEMPLATE: Address of a Neo4j slot supervisor; {nn} is replaced by the
    # two-digit slot number (drawing 07). Default http://neo4j-slot-{nn}-<cell>:8000.
    graph_slot_url_template: str | None = None
    # SERVING_DB_HOST: Host name of this cell's serving database server (the build tables).
    serving_db_host: str
    # SERVING_DB_NAME: Name of the serving database.
    serving_db_name: str
    # BUILD_CREDS_DIR: Folder with one credential file per live build (tokens.md, section 6).
    build_creds_dir: str

    # ---- api/query-api.md, section 3, with their defaults (the topology does not set them)
    # QUERY_ENGINE: how a compiled graph template is run: through the build's slot (ontop) or
    # as the template's stored SQL on serving-db (translated_sql, the reserved fall-back).
    query_engine: Literal["ontop", "translated_sql"] = "ontop"
    # BUILD_DB_POOL_MAX: connections per build at most (the build's reader may have 8; the slot takes 4).
    build_db_pool_max: int = Field(default=4, ge=1, le=4)
    # MCP_ALLOWED_HOSTS: host names the MCP library answers to.
    mcp_allowed_hosts: str = "*"


class XregionSettings(QuerySettings):
    """xregion-query-<cell>: aggregate-only answers for the cross-region broker."""

    # SLOT_URL_TEMPLATE: Address of an Ontop slot; {nn} is replaced by the two-digit slot number.
    slot_url_template: str
    # GRAPH_SLOT_URL_TEMPLATE: Address of a Neo4j slot supervisor; {nn} is replaced by the
    # two-digit slot number (drawing 07). Default http://neo4j-slot-{nn}-<cell>:8000.
    graph_slot_url_template: str | None = None
    # SERVING_DB_HOST: Host name of this cell's serving database server (the build tables).
    serving_db_host: str
    # SERVING_DB_NAME: Name of the serving database.
    serving_db_name: str
    # BUILD_CREDS_DIR: Folder with one credential file per live build (tokens.md, section 6).
    build_creds_dir: str


SETTINGS_OF_MODE: dict[str, type[QuerySettings]] = {
    "agents": AgentsSettings,
    "steward": StewardSettings,
    "systems": SystemsSettings,
    "xregion": XregionSettings,
}


def load_settings() -> QuerySettings:
    """Load the settings of the mode named by QUERY_API_MODE."""
    mode = os.environ.get("QUERY_API_MODE", "").strip()
    # A missing or unknown mode is reported by load() through the shared model.
    model = SETTINGS_OF_MODE.get(mode, QuerySettings)
    return ifp_settings.load(model)
