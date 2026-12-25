"""Settings of the supervisor in steward mode, read from the environment with ifp_common.settings.
A missing or wrong setting stops the start (exit code 64 in __main__) with a plain message that
names the variable and never shows a value.

The names below are this branch's (46); the Neo4j supervisor contract (branch 41,
api/neo4j-supervisor.md) is to carry them.
"""

from __future__ import annotations

import re

import pydantic

from ifp_common.settings import BaseSettings

MODES = ("steward", "steward-allwalls")
# The PostgreSQL role whose copy an instance of the mode serves: the load stamp must name it.
STEWARD_ROLE = {"steward": "steward_ro", "steward-allwalls": "steward_allwalls"}
# The identity prefix of each mode (IFP_SERVICE is <prefix>-a or <prefix>-b).
SERVICE_PREFIX = {"steward": "neo4j-steward", "steward-allwalls": "neo4j-steward-allwalls"}
ALLOWED_CALLERS = ("steward-query",)
# The session audiences accepted, the first the new name; the Ontop name is accepted until
# branch 54 (session-service mints steward sessions for ontop-steward[-allwalls] today).
SESSION_AUDIENCES = {
    "steward": ("neo4j-steward", "ontop-steward"),
    "steward-allwalls": ("neo4j-steward-allwalls", "ontop-steward-allwalls"),
}

_SERVICE = re.compile(r"^(neo4j-steward(?:-allwalls)?)-([ab])$")


class Settings(BaseSettings):
    supervisor_mode: str
    steward_load_dir: str = "/load"
    steward_data_dir: str = "/steward"
    steward_poll_seconds: int = 2
    # Neo4j inside the container (topology.md 7: 1,152 MiB per steward instance)
    neo4j_heap_mb: int = 512
    neo4j_pagecache_mb: int = 64
    neo4j_tx_memory_mb: int = 128
    neo4j_start_timeout_seconds: int = 120
    neo4j_import_heap_mb: int = 256
    # guard 4: the limits of one steward query
    steward_query_timeout_seconds: int = 20
    steward_row_cap: int = 1000
    steward_max_query_chars: int = 8000
    steward_max_result_bytes: int = 8388608
    # how long a reload waits for running queries before Neo4j is stopped
    steward_drain_seconds: int = 25
    supervisor_port: int = 8000

    @pydantic.field_validator("supervisor_mode")
    @classmethod
    def _mode_is_known(cls, value: str) -> str:
        if value not in MODES:
            raise ValueError("must be steward or steward-allwalls")
        return value

    @pydantic.field_validator("steward_poll_seconds", "neo4j_heap_mb", "neo4j_pagecache_mb", "neo4j_tx_memory_mb",
                              "neo4j_start_timeout_seconds", "neo4j_import_heap_mb", "steward_query_timeout_seconds",
                              "steward_row_cap", "steward_max_query_chars", "steward_max_result_bytes",
                              "steward_drain_seconds")
    @classmethod
    def _positive(cls, value: int) -> int:
        if value < 1:
            raise ValueError("must be a whole number above 0")
        return value

    @pydantic.field_validator("supervisor_port")
    @classmethod
    def _port(cls, value: int) -> int:
        if not 1 <= value <= 65535:
            raise ValueError("must be a port number")
        return value

    @pydantic.model_validator(mode="after")
    def _mode_settings(self) -> "Settings":
        if self.ifp_cell not in ("eu", "us"):
            raise ValueError("IFP_CELL must be eu or us for a steward instance")
        match = _SERVICE.fullmatch(self.ifp_service)
        prefix = SERVICE_PREFIX[self.supervisor_mode]
        if match is None or match.group(1) != prefix:
            raise ValueError(f"IFP_SERVICE must be {prefix}-a or {prefix}-b when SUPERVISOR_MODE is {self.supervisor_mode}")
        if self.steward_query_timeout_seconds > 60:
            raise ValueError("STEWARD_QUERY_TIMEOUT_SECONDS must be 60 or less")
        if self.steward_row_cap > 10000:
            raise ValueError("STEWARD_ROW_CAP must be 10000 or less")
        return self

    @property
    def role(self) -> str:
        return STEWARD_ROLE[self.supervisor_mode]

    @property
    def instance(self) -> str:
        return self.ifp_service[-1]

    @property
    def session_audiences(self) -> tuple[str, ...]:
        return SESSION_AUDIENCES[self.supervisor_mode]
