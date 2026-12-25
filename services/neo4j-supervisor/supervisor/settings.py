"""Settings of the Neo4j supervisor, slot mode (drawing 07, "Slot supervisor, slot mode"; the
contract is api/neo4j-supervisor.md, written by branch 41). Read from the environment with
ifp_common.settings. A missing or wrong setting stops the start (exit code 64 in __main__) with
a plain message that names the variable and never shows a value.

Steward mode comes with branch 46; this branch refuses any other mode, so a wrong pairing never
starts an instance that sees more than its name says.
"""

from __future__ import annotations

import re

import pydantic

from ifp_common.settings import BaseSettings

MODES = ("slot",)
# Who may call a slot (topology.yaml, allowed_calls: the same callers as an Ontop slot).
ALLOWED_CALLERS = ("query-api", "systems-query", "xregion-query", "projection-builder")
# The session audiences a slot accepts. During the migration the session token names
# "ontop-slot" (drawing 07, note 3); when session-service switches to "graph-slot" a slot
# accepts both for one token lifetime (600 s; 900 s for a build test).
SESSION_AUDIENCES = ("ontop-slot", "graph-slot")

# Neo4j slots of one cell: 10 inside the cap, the 2 extra spares and the second slots of the
# agent that switches (delivery plan, phase H, slot table: at most 14 slot containers).
_SLOT_NO = re.compile(r"^(0[1-9]|1[0-4])$")
_CPUSET = re.compile(r"^(auto|off|[0-9]+(-[0-9]+)?(,[0-9]+(-[0-9]+)?)*)$")


class Settings(BaseSettings):
    neo4j_mode: str
    # slot mode
    slot_no: str | None = None
    slot_dir: str = "/run/ifp/slot"          # <cell>-slots, sub-path slot-<nn>, read-only
    slot_data_dir: str = "/slot"             # the slot's own data volume, writable, uid 10001
    slot_poll_seconds: int = 1
    neo4j_session_audiences: str = "ontop-slot"
    # memory (topology.md 7.1, measured in branch 40: heap 768 MiB, page cache 64 MiB in 2,048 MiB)
    neo4j_heap_mb: int = 768
    neo4j_pagecache_mb: int = 64
    neo4j_import_heap_mb: int = 512
    neo4j_import_off_heap_mb: int = 256
    # time
    neo4j_query_timeout_seconds: int = 20    # the budget of one call (look-up, traversal, algorithm)
    neo4j_timeout_margin_seconds: int = 5    # db.transaction.timeout = budget + margin (neo4j.conf)
    neo4j_gds_lag_seconds: int = 5           # GDS stops up to ~5 s after the timeout (fact NSF-06)
    neo4j_confirm_seconds: int = 10          # after TERMINATE: how long to wait for the end
    neo4j_start_timeout_seconds: int = 180   # one JVM start, to the first answered query
    neo4j_import_timeout_seconds: int = 600  # step 1
    neo4j_load_cypher_timeout_seconds: int = 600  # steps 3 and 4
    neo4j_probe_seconds: int = 30            # the :Build re-check while ready
    neo4j_sweep_seconds: int = 5             # the projection sweeper
    # sizes
    neo4j_pool_max: int = 4
    neo4j_max_request_bytes: int = 4194304
    neo4j_max_deny: int = 200000
    neo4j_max_result_bytes: int = 8388608
    # FastRP at step 4 (fixed seed, concurrency 1; branch 40: the measured configuration)
    neo4j_fastrp_dimension: int = 256
    neo4j_fastrp_seed: int = 42
    # CPU: "auto" = taskset -c 4-<nproc-1> when the container sees 5 CPUs or more (fact NSF-10:
    # local-llm has cpuset 0-3); "off"; or an explicit list such as "4-11"
    neo4j_cpuset: str = "auto"
    # where things are
    neo4j_home: str = "/var/lib/neo4j"
    neo4j_conf_template: str = "/opt/ifp/neo4j-slot/neo4j.conf"
    templates_dir: str = "/opt/ifp/generated/templates"
    # the port of the supervisor; 8000 everywhere but in tests
    neo4j_supervisor_port: int = 8000

    @pydantic.field_validator("neo4j_mode")
    @classmethod
    def _mode_is_known(cls, value: str) -> str:
        if value not in MODES:
            raise ValueError("must be slot (steward mode comes with branch 46)")
        return value

    @pydantic.field_validator(
        "slot_poll_seconds", "neo4j_heap_mb", "neo4j_pagecache_mb", "neo4j_import_heap_mb",
        "neo4j_import_off_heap_mb", "neo4j_query_timeout_seconds", "neo4j_timeout_margin_seconds",
        "neo4j_confirm_seconds", "neo4j_start_timeout_seconds", "neo4j_import_timeout_seconds",
        "neo4j_load_cypher_timeout_seconds", "neo4j_probe_seconds", "neo4j_sweep_seconds",
        "neo4j_pool_max", "neo4j_max_request_bytes", "neo4j_max_deny", "neo4j_max_result_bytes",
        "neo4j_fastrp_dimension")
    @classmethod
    def _positive(cls, value: int) -> int:
        if value < 1:
            raise ValueError("must be a whole number above 0")
        return value

    @pydantic.field_validator("neo4j_gds_lag_seconds", "neo4j_fastrp_seed")
    @classmethod
    def _not_negative(cls, value: int) -> int:
        if value < 0:
            raise ValueError("must be a whole number, 0 or above")
        return value

    @pydantic.field_validator("neo4j_supervisor_port")
    @classmethod
    def _port(cls, value: int) -> int:
        if not 1 <= value <= 65535:
            raise ValueError("must be a port number")
        return value

    @pydantic.field_validator("neo4j_cpuset")
    @classmethod
    def _cpuset(cls, value: str) -> str:
        if not _CPUSET.fullmatch(value):
            raise ValueError("must be auto, off or a CPU list such as 4-11")
        return value

    @pydantic.field_validator("neo4j_session_audiences")
    @classmethod
    def _audiences(cls, value: str) -> str:
        names = [n.strip() for n in value.split(",") if n.strip()]
        if not names or any(n not in SESSION_AUDIENCES for n in names) or len(set(names)) != len(names):
            raise ValueError("must be ontop-slot, graph-slot or both, comma separated")
        return ",".join(names)

    @pydantic.model_validator(mode="after")
    def _mode_settings(self) -> "Settings":
        if self.ifp_cell not in ("eu", "us"):
            raise ValueError("IFP_CELL must be eu or us for a Neo4j slot")
        if self.slot_no is None or not _SLOT_NO.fullmatch(self.slot_no):
            raise ValueError("SLOT_NO must be 01 to 14 in mode slot")
        if self.ifp_service != f"neo4j-slot-{self.slot_no}":
            raise ValueError(f"IFP_SERVICE must be neo4j-slot-{self.slot_no} when SLOT_NO is {self.slot_no}")
        if self.neo4j_query_timeout_seconds + self.neo4j_timeout_margin_seconds > 25:
            # neo4j.conf fixes db.transaction.timeout=25s, the server's own stop.
            raise ValueError("NEO4J_QUERY_TIMEOUT_SECONDS + NEO4J_TIMEOUT_MARGIN_SECONDS must be 25 or less")
        return self

    # ------------------------------------------------------------------ derived values

    @property
    def slot_number(self) -> int:
        return int(self.slot_no)

    @property
    def allowed_callers(self) -> tuple[str, ...]:
        return ALLOWED_CALLERS

    @property
    def session_audiences(self) -> tuple[str, ...]:
        return tuple(self.neo4j_session_audiences.split(","))

    @property
    def wait_limit_seconds(self) -> int:
        """How long the supervisor waits for a call before it ends the transaction itself: the
        budget, the server's margin and the GDS lag."""
        return self.neo4j_query_timeout_seconds + self.neo4j_timeout_margin_seconds + self.neo4j_gds_lag_seconds
