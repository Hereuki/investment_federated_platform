"""Settings of the supervisor (api/ontop-supervisor.md, section 3)."""

from __future__ import annotations

import re

import pydantic

from ifp_common.settings import BaseSettings

MODES = ("slot", "steward", "steward-allwalls")
STEWARD_ROLE = {"steward": "steward_ro", "steward-allwalls": "steward_allwalls"}
# Who may call, per mode (section 2).
ALLOWED_CALLERS = {
    "slot": ("query-api", "systems-query", "xregion-query", "projection-builder"),
    "steward": ("steward-query",),
    "steward-allwalls": ("steward-query",),
}
SESSION_AUDIENCE = {"slot": "ontop-slot", "steward": "ontop-steward", "steward-allwalls": "ontop-steward-allwalls"}


class Settings(BaseSettings):
    ontop_mode: str
    java_heap_mb: int = 384
    ontop_pool_max: int = 4
    ontop_query_timeout_seconds: int = 20
    ontop_start_timeout_seconds: int = 120
    ontop_probe_seconds: int = 30
    ontop_max_query_bytes: int = 65536
    ontop_max_result_bytes: int = 8388608
    # slot mode
    slot_no: str | None = None
    slot_dir: str = "/run/ifp/slot"
    slot_poll_seconds: int = 1
    serving_db_host: str | None = None
    serving_db_port: int = 5432
    serving_db_name: str = "serving"
    # steward modes (not built in the demo branch: only the pairing rule is enforced)
    record_db_user: str | None = None

    @pydantic.field_validator("ontop_mode")
    @classmethod
    def _mode_is_known(cls, value: str) -> str:
        if value not in MODES:
            raise ValueError("must be slot, steward or steward-allwalls")
        return value

    @pydantic.field_validator("java_heap_mb", "ontop_pool_max", "ontop_query_timeout_seconds",
                              "ontop_start_timeout_seconds", "ontop_probe_seconds",
                              "ontop_max_query_bytes", "ontop_max_result_bytes", "slot_poll_seconds",
                              "serving_db_port")
    @classmethod
    def _positive(cls, value: int) -> int:
        if value < 1:
            raise ValueError("must be a whole number above 0")
        return value

    @pydantic.model_validator(mode="after")
    def _mode_settings(self) -> "Settings":
        if self.ontop_mode == "slot":
            if self.slot_no is None or not re.fullmatch(r"0[1-9]|10", self.slot_no):
                raise ValueError("SLOT_NO must be 01 to 10 in mode slot")
            if not self.serving_db_host:
                raise ValueError("SERVING_DB_HOST is required in mode slot")
        elif self.record_db_user is not None and self.record_db_user != STEWARD_ROLE[self.ontop_mode]:
            raise ValueError(f"RECORD_DB_USER must be {STEWARD_ROLE[self.ontop_mode]} when ONTOP_MODE is {self.ontop_mode}")
        return self

    @property
    def slot_number(self) -> int | None:
        return int(self.slot_no) if self.slot_no else None
