"""Settings of the supervisor in steward mode (api/neo4j-supervisor.md, section 3), read from the
environment with ifp_common.settings. A wrong setting stops the start (exit code 2 in __main__)
with a plain message that names the variable and never shows a value.
"""

from __future__ import annotations

import re

import pydantic

from ifp_common.settings import BaseSettings

MODES = ("steward", "steward-allwalls")
# The PostgreSQL role whose copy an instance of the mode serves: STEWARD_COPY_ROLE and the stamp.
ROLE_OF_MODE = {"steward": "steward_ro", "steward-allwalls": "steward_allwalls"}
# The identity prefix of each mode (IFP_SERVICE is <prefix>-a or <prefix>-b).
SERVICE_PREFIX = {"steward": "neo4j-steward", "steward-allwalls": "neo4j-steward-allwalls"}
ALLOWED_CALLERS = ("steward-query",)
# The session audience of each mode (section 2; tokens.md 3.2): shared by a and b.
SESSION_AUDIENCE = {"steward": "neo4j-steward", "steward-allwalls": "neo4j-steward-allwalls"}
PORT = 8000

_SERVICE = re.compile(r"^(neo4j-steward(?:-allwalls)?)-([ab])$")


class Settings(BaseSettings):
    neo4j_mode: str
    steward_copy_role: str
    steward_instance: str
    copy_dir: str = "/run/ifp/copy"
    copy_poll_seconds: int = 5
    slot_data_dir: str = "/slot"
    neo4j_heap_mb: int = 512
    neo4j_pagecache_mb: int = 64
    neo4j_start_timeout_seconds: int = 180
    neo4j_check_seconds: int = 30
    query_timeout_seconds: int = 20
    run_margin_seconds: int = 5
    run_max_result_bytes: int = 8388608
    run_max_body_bytes: int = 1048576
    steward_row_limit: int = 1000
    steward_tx_memory_mb: int = 256
    # The import JVM's heap (not a contract setting; the importer of branch 40 ran with 512 MiB).
    neo4j_import_heap_mb: int = 256

    @pydantic.field_validator("neo4j_mode")
    @classmethod
    def _mode_is_known(cls, value: str) -> str:
        if value not in MODES:
            raise ValueError("must be steward or steward-allwalls for this entry point")
        return value

    @pydantic.field_validator("steward_instance")
    @classmethod
    def _instance(cls, value: str) -> str:
        if value not in ("a", "b"):
            raise ValueError("must be a or b")
        return value

    @pydantic.field_validator("copy_poll_seconds", "neo4j_heap_mb", "neo4j_pagecache_mb", "neo4j_start_timeout_seconds",
                              "neo4j_check_seconds", "query_timeout_seconds", "run_margin_seconds",
                              "run_max_result_bytes", "run_max_body_bytes", "steward_row_limit", "steward_tx_memory_mb",
                              "neo4j_import_heap_mb")
    @classmethod
    def _positive(cls, value: int) -> int:
        if value < 1:
            raise ValueError("must be a whole number above 0")
        return value

    @pydantic.model_validator(mode="after")
    def _mode_settings(self) -> "Settings":
        if self.ifp_cell not in ("eu", "us"):
            raise ValueError("IFP_CELL must be eu or us for a steward instance")
        role = ROLE_OF_MODE[self.neo4j_mode]
        if self.steward_copy_role != role:
            raise ValueError(f"STEWARD_COPY_ROLE must be {role} when NEO4J_MODE is {self.neo4j_mode}")
        prefix = SERVICE_PREFIX[self.neo4j_mode]
        expected = f"{prefix}-{self.steward_instance}"
        if self.ifp_service != expected:
            raise ValueError(f"IFP_SERVICE must be {expected} when NEO4J_MODE is {self.neo4j_mode} "
                             f"and STEWARD_INSTANCE is {self.steward_instance}")
        if self.query_timeout_seconds > 60:
            raise ValueError("QUERY_TIMEOUT_SECONDS must be 60 or less")
        if self.steward_row_limit > 10000:
            raise ValueError("STEWARD_ROW_LIMIT must be 10000 or less")
        return self

    @property
    def role(self) -> str:
        return self.steward_copy_role

    @property
    def instance(self) -> str:
        return self.steward_instance

    @property
    def session_audience(self) -> str:
        return SESSION_AUDIENCE[self.neo4j_mode]
