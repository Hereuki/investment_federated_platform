"""Settings of the supervisor (api/ontop-supervisor.md, section 3), read from the environment
with ifp_common.settings. A missing or wrong setting stops the start (exit code 64 in
__main__) with a plain message that names the variable and never shows a value.
"""

from __future__ import annotations

import re

import pydantic

from ifp_common.settings import BaseSettings

MODES = ("slot", "steward", "steward-allwalls")
STEWARD_ROLE = {"steward": "steward_ro", "steward-allwalls": "steward_allwalls"}
# The identity of each mode (IFP_SERVICE); a slot is ontop-slot-<SLOT_NO>.
STEWARD_SERVICE = {"steward": "ontop-steward", "steward-allwalls": "ontop-steward-allwalls"}
# Who may call, per mode (section 2; topology.yaml, allowed_calls).
ALLOWED_CALLERS = {
    "slot": ("query-api", "systems-query", "xregion-query", "projection-builder"),
    "steward": ("steward-query",),
    "steward-allwalls": ("steward-query",),
}
# The audience name a session token must carry, per mode (tokens.md, 3.2).
SESSION_AUDIENCE = {"slot": "ontop-slot", "steward": "ontop-steward", "steward-allwalls": "ontop-steward-allwalls"}

_SLOT_NO = re.compile(r"^(0[1-9]|10)$")
_HOST = re.compile(r"^[a-z0-9][a-z0-9.-]{0,62}$")
_DB_NAME = re.compile(r"^[a-z][a-z0-9_]{0,62}$")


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
    # steward modes
    record_db_host: str | None = None
    record_db_port: int = 5432
    record_db_name: str = "record"
    record_db_user: str | None = None
    ifp_pw_steward_ro: pydantic.SecretStr | None = None
    ifp_pw_steward_allwalls: pydantic.SecretStr | None = None
    # the port of the supervisor; 8000 everywhere but in tests
    ontop_supervisor_port: int = 8000

    @pydantic.field_validator("ontop_mode")
    @classmethod
    def _mode_is_known(cls, value: str) -> str:
        if value not in MODES:
            raise ValueError("must be slot, steward or steward-allwalls")
        return value

    @pydantic.field_validator("java_heap_mb", "ontop_pool_max", "ontop_query_timeout_seconds",
                              "ontop_start_timeout_seconds", "ontop_probe_seconds",
                              "ontop_max_query_bytes", "ontop_max_result_bytes", "slot_poll_seconds")
    @classmethod
    def _positive(cls, value: int) -> int:
        if value < 1:
            raise ValueError("must be a whole number above 0")
        return value

    @pydantic.field_validator("serving_db_port", "record_db_port", "ontop_supervisor_port")
    @classmethod
    def _port(cls, value: int) -> int:
        if not 1 <= value <= 65535:
            raise ValueError("must be a port number")
        return value

    @pydantic.field_validator("serving_db_host", "record_db_host")
    @classmethod
    def _host(cls, value: str | None) -> str | None:
        if value is not None and not _HOST.fullmatch(value):
            raise ValueError("must be a host name")
        return value

    @pydantic.field_validator("serving_db_name", "record_db_name")
    @classmethod
    def _db_name(cls, value: str) -> str:
        if not _DB_NAME.fullmatch(value):
            raise ValueError("must be a database name")
        return value

    @pydantic.model_validator(mode="after")
    def _mode_settings(self) -> "Settings":
        if self.ifp_cell not in ("eu", "us"):
            raise ValueError("IFP_CELL must be eu or us for an Ontop endpoint")
        if self.ontop_mode == "slot":
            if self.slot_no is None or not _SLOT_NO.fullmatch(self.slot_no):
                raise ValueError("SLOT_NO must be 01 to 10 in mode slot")
            if self.ifp_service != f"ontop-slot-{self.slot_no}":
                raise ValueError(f"IFP_SERVICE must be ontop-slot-{self.slot_no} when SLOT_NO is {self.slot_no}")
            if not self.serving_db_host:
                raise ValueError("SERVING_DB_HOST is required in mode slot")
            return self
        mode = self.ontop_mode
        role = STEWARD_ROLE[mode]
        if self.ifp_service != STEWARD_SERVICE[mode]:
            raise ValueError(f"IFP_SERVICE must be {STEWARD_SERVICE[mode]} when ONTOP_MODE is {mode}")
        # The mode and the database role must go together, so that a wrong pairing never gives
        # an endpoint that sees more than its name says.
        if self.record_db_user != role:
            raise ValueError(f"RECORD_DB_USER must be {role} when ONTOP_MODE is {mode}")
        if not self.record_db_host:
            raise ValueError(f"RECORD_DB_HOST is required in mode {mode}")
        if self.record_password() is None:
            raise ValueError(f"IFP_PW_{role.upper()} is required in mode {mode}")
        return self

    # ------------------------------------------------------------------ derived values

    @property
    def slot_number(self) -> int | None:
        return int(self.slot_no) if self.slot_no else None

    @property
    def allowed_callers(self) -> tuple[str, ...]:
        return ALLOWED_CALLERS[self.ontop_mode]

    @property
    def session_audience(self) -> str:
        return SESSION_AUDIENCE[self.ontop_mode]

    def record_password(self) -> str | None:
        """The password of the steward role of this mode (never logged)."""
        secret = self.ifp_pw_steward_ro if self.ontop_mode == "steward" else self.ifp_pw_steward_allwalls
        return secret.get_secret_value() if secret is not None else None
