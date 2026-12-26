"""Settings of the Neo4j supervisor (api/neo4j-supervisor.md, section 3), read from the
environment with ifp_common.settings. A missing or wrong setting stops the start (exit code 2 in
__main__) with a plain message that names the variable and never shows a value.

Slot mode is built in branch 42. The steward modes (`steward`, `steward-allwalls`) come with
branch 46: until then the supervisor refuses to start in them, so a wrong pairing never starts
an instance that sees more than its name says.

The budget of a traversal or an algorithm is not a setting: it is `caps.graph_budget_seconds` of
generated/policy/data.json (caps.py). The import's thread count is not a setting either: always 1.
"""

from __future__ import annotations

import re

import pydantic

from ifp_common.session import SLOT_SESSION_AUDIENCES
from ifp_common.settings import BaseSettings

MODES = ("slot", "steward", "steward-allwalls")
BUILT_MODES = ("slot",)
# Who may call a slot (topology.yaml, allowed_calls 103 to 106).
ALLOWED_CALLERS = ("query-api", "systems-query", "xregion-query", "projection-builder")
# The session audience of a slot (tokens.md 3.2): "graph-slot"; the former name "ontop-slot"
# passes the verifier too and is then held to its window (app.py, slot_audience_check).
SESSION_AUDIENCE = SLOT_SESSION_AUDIENCES

_SLOT_NO = re.compile(r"^(0[1-9]|10)$")


class Settings(BaseSettings):
    neo4j_mode: str
    slot_data_dir: str = "/slot"
    neo4j_heap_mb: int = 768
    neo4j_pagecache_mb: int = 64
    neo4j_start_timeout_seconds: int = 180
    neo4j_check_seconds: int = 30
    query_timeout_seconds: int = 20
    run_margin_seconds: int = 5
    run_confirm_seconds: int = 10
    run_max_result_bytes: int = 8388608
    run_max_body_bytes: int = 1048576
    sweep_seconds: int = 10
    # slot mode
    slot_no: str | None = None
    slot_dir: str = "/run/ifp/slot"
    slot_poll_seconds: int = 1
    # the port of the supervisor; 8000 everywhere but in tests
    neo4j_supervisor_port: int = 8000

    @pydantic.field_validator("neo4j_mode")
    @classmethod
    def _mode_is_known(cls, value: str) -> str:
        if value not in MODES:
            raise ValueError("must be slot, steward or steward-allwalls")
        if value not in BUILT_MODES:
            raise ValueError("steward modes come with branch 46; this image serves slot mode only")
        return value

    @pydantic.field_validator(
        "neo4j_heap_mb", "neo4j_pagecache_mb", "neo4j_start_timeout_seconds", "neo4j_check_seconds",
        "query_timeout_seconds", "run_margin_seconds", "run_confirm_seconds", "run_max_result_bytes",
        "run_max_body_bytes", "sweep_seconds", "slot_poll_seconds")
    @classmethod
    def _positive(cls, value: int) -> int:
        if value < 1:
            raise ValueError("must be a whole number above 0")
        return value

    @pydantic.field_validator("neo4j_supervisor_port")
    @classmethod
    def _port(cls, value: int) -> int:
        if not 1 <= value <= 65535:
            raise ValueError("must be a port number")
        return value

    @pydantic.model_validator(mode="after")
    def _mode_settings(self) -> "Settings":
        if self.ifp_cell not in ("eu", "us"):
            raise ValueError("IFP_CELL must be eu or us for a Neo4j slot")
        if self.slot_no is None or not _SLOT_NO.fullmatch(self.slot_no):
            raise ValueError("SLOT_NO must be 01 to 10 in mode slot")
        if self.ifp_service != f"neo4j-slot-{self.slot_no}":
            raise ValueError(f"IFP_SERVICE must be neo4j-slot-{self.slot_no} when SLOT_NO is {self.slot_no}")
        return self

    @property
    def slot_number(self) -> int:
        return int(self.slot_no)

    @property
    def allowed_callers(self) -> tuple[str, ...]:
        return ALLOWED_CALLERS

    @property
    def session_audience(self) -> tuple[str, ...]:
        return SESSION_AUDIENCE
