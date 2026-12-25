"""Settings of one steward loader (STEWARD_LOADER_ROLE steward_ro or steward_allwalls), from the
environment with ifp_common.settings. A wrong setting stops the start with a message that names
the variable and never shows a value.

One loader, one credential, one volume (drawing 07, steward route): the steward_ro loader holds
only IFP_PW_STEWARD_RO and writes only <cell>-steward-ro-load; the allwalls loader holds only
IFP_PW_STEWARD_ALLWALLS and writes only <cell>-steward-allwalls-load.
"""

from __future__ import annotations

import re

import pydantic

from ifp_common.settings import BaseSettings

ROLES = ("steward_ro", "steward_allwalls")
SERVICE_OF_ROLE = {"steward_ro": "steward-loader-ro", "steward_allwalls": "steward-loader-allwalls"}
CHANNEL = "ifp_steward_reload"
_HOST = re.compile(r"^[a-z0-9][a-z0-9.-]{0,62}$")


class Settings(BaseSettings):
    steward_loader_role: str
    record_db_host: str
    record_db_port: int = 5432
    record_db_name: str = "record"
    ifp_pw_steward_ro: pydantic.SecretStr | None = None
    ifp_pw_steward_allwalls: pydantic.SecretStr | None = None
    steward_load_dir: str = "/load"
    # an ingest run is many batches: wait this long after the last notice, then load once
    steward_quiet_seconds: int = 10
    # the copy is the current slice (current_date): reloaded at least this often
    steward_max_age_seconds: int = 86400
    # how often the instances' state is read while a load waits for a free standby
    steward_retry_seconds: int = 15
    steward_connect_wait_seconds: int = 300

    @pydantic.field_validator("steward_loader_role")
    @classmethod
    def _role(cls, value: str) -> str:
        if value not in ROLES:
            raise ValueError("must be steward_ro or steward_allwalls")
        return value

    @pydantic.field_validator("record_db_host")
    @classmethod
    def _host(cls, value: str) -> str:
        if not _HOST.fullmatch(value):
            raise ValueError("must be a host name")
        return value

    @pydantic.field_validator("steward_quiet_seconds", "steward_max_age_seconds", "steward_retry_seconds",
                              "steward_connect_wait_seconds")
    @classmethod
    def _positive(cls, value: int) -> int:
        if value < 1:
            raise ValueError("must be a whole number above 0")
        return value

    @pydantic.model_validator(mode="after")
    def _pairs(self) -> "Settings":
        if self.ifp_cell not in ("eu", "us"):
            raise ValueError("IFP_CELL must be eu or us for a steward loader")
        expected = SERVICE_OF_ROLE[self.steward_loader_role]
        if self.ifp_service != expected:
            raise ValueError(f"IFP_SERVICE must be {expected} when STEWARD_LOADER_ROLE is {self.steward_loader_role}")
        own, other = ((self.ifp_pw_steward_ro, self.ifp_pw_steward_allwalls) if self.steward_loader_role == "steward_ro"
                      else (self.ifp_pw_steward_allwalls, self.ifp_pw_steward_ro))
        name = "IFP_PW_" + self.steward_loader_role.upper()
        if own is None:
            raise ValueError(f"{name} is required")
        if other is not None:
            raise ValueError("a steward loader holds one credential only: the other steward password must not be set")
        return self

    def password(self) -> str:
        secret = self.ifp_pw_steward_ro if self.steward_loader_role == "steward_ro" else self.ifp_pw_steward_allwalls
        return secret.get_secret_value()
