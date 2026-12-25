"""Settings of one steward loader (api/jobs.md, section 7), from the environment with
ifp_common.settings. A wrong setting stops the start with exit code 2 and a message that names
the variable and never shows a value.

One loader, one credential, one volume (drawing 07, steward route): steward-loader-ro holds only
IFP_PW_STEWARD_RO and writes only <cell>-steward-ro-copy; steward-loader-allwalls holds only
IFP_PW_STEWARD_ALLWALLS and writes only <cell>-steward-allwalls-copy.
"""

from __future__ import annotations

import re

import pydantic

from ifp_common.settings import BaseSettings

ROLES = ("steward_ro", "steward_allwalls")
SERVICE_OF_ROLE = {"steward_ro": "steward-loader-ro", "steward_allwalls": "steward-loader-allwalls"}
_HOST = re.compile(r"^[a-z0-9][a-z0-9.-]{0,62}$")


class Settings(BaseSettings):
    steward_copy_role: str
    record_db_host: str
    record_db_port: int = 5432
    record_db_name: str = "record"
    record_db_user: str
    ifp_pw_steward_ro: pydantic.SecretStr | None = None
    ifp_pw_steward_allwalls: pydantic.SecretStr | None = None
    copy_dir: str = "/copy"
    # how long the first connection is tried (the contract: at least 60 s)
    record_connect_wait_seconds: int = 60

    @pydantic.field_validator("steward_copy_role", "record_db_user")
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

    @pydantic.field_validator("record_connect_wait_seconds")
    @classmethod
    def _wait(cls, value: int) -> int:
        if value < 60:
            raise ValueError("must be 60 or more")
        return value

    @pydantic.model_validator(mode="after")
    def _pairs(self) -> "Settings":
        if self.ifp_cell not in ("eu", "us"):
            raise ValueError("IFP_CELL must be eu or us for a steward loader")
        expected = SERVICE_OF_ROLE[self.steward_copy_role]
        if self.ifp_service != expected:
            raise ValueError(f"IFP_SERVICE must be {expected} when STEWARD_COPY_ROLE is {self.steward_copy_role}")
        if self.record_db_user != self.steward_copy_role:
            raise ValueError(f"RECORD_DB_USER must be {self.steward_copy_role} for this loader")
        own, other = ((self.ifp_pw_steward_ro, self.ifp_pw_steward_allwalls) if self.record_db_user == "steward_ro"
                      else (self.ifp_pw_steward_allwalls, self.ifp_pw_steward_ro))
        if own is None:
            raise ValueError(f"IFP_PW_{self.record_db_user.upper()} is required")
        if other is not None:
            raise ValueError("a steward loader holds one credential only: the other steward password must not be set")
        return self

    def password(self) -> str:
        secret = self.ifp_pw_steward_ro if self.record_db_user == "steward_ro" else self.ifp_pw_steward_allwalls
        return secret.get_secret_value()
