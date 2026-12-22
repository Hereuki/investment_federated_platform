"""Settings come from environment variables only (README.md, section 3; tokens.md, 8.2).

A service declares its settings as a subclass of BaseSettings, with lower_snake field names.
load() fills each field from the UPPER_SNAKE environment variable of the same name.

    class Settings(BaseSettings):
        audit_url: str                       # AUDIT_URL, required
        registry_slot_count: int             # REGISTRY_SLOT_COUNT, required, a whole number
        ifp_pw_registry_app: SecretStr       # IFP_PW_REGISTRY_APP, required, never printed
        hosted_model: str = "none"           # HOSTED_MODEL, optional

    settings = load(Settings)

Rules:
- An empty value counts as "not set".
- A missing required variable, or a value of the wrong kind, stops the process with a plain
  message that names the variable. The message never shows a value.
- Declare passwords and other secrets as pydantic.SecretStr, so they are never printed.
"""

from __future__ import annotations

import os
import re
from typing import TypeVar

import pydantic

from ifp_common.logging import log_event

REGION_OF_CELL = {"eu": "EU", "us": "US", "global": "GLOBAL"}
LOG_LEVELS = ("debug", "info", "warning", "error")
_SERVICE_NAME = re.compile(r"^[a-z][a-z0-9-]*$")
_ROLE_NAME = re.compile(r"^[a-z][a-z0-9_]*$")


class SettingsError(SystemExit):
    """Raised when settings are missing or wrong. As a SystemExit it stops the process:
    Python prints the message on stderr and exits with code 1."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class BaseSettings(pydantic.BaseModel):
    """The settings every in-house service has. Every service subclasses this."""

    model_config = pydantic.ConfigDict(frozen=True)

    ifp_cell: str  # IFP_CELL: eu, us, or global (services that exist once)
    ifp_region: str  # IFP_REGION: EU, US, or GLOBAL
    ifp_service: str  # IFP_SERVICE: the service's own name without the cell suffix
    ifp_keys_dir: str = "/run/ifp/keys"  # IFP_KEYS_DIR
    ifp_log_level: str = "info"  # IFP_LOG_LEVEL: debug, info, warning, error

    @pydantic.field_validator("ifp_cell")
    @classmethod
    def _cell_is_known(cls, value: str) -> str:
        if value not in REGION_OF_CELL:
            raise ValueError("must be eu, us or global")
        return value

    @pydantic.field_validator("ifp_service")
    @classmethod
    def _service_is_a_name(cls, value: str) -> str:
        if not _SERVICE_NAME.fullmatch(value):
            raise ValueError("must be a service name: lower-case letters, digits and dashes")
        return value

    @pydantic.field_validator("ifp_log_level")
    @classmethod
    def _level_is_known(cls, value: str) -> str:
        if value not in LOG_LEVELS:
            raise ValueError("must be debug, info, warning or error")
        return value

    @pydantic.model_validator(mode="after")
    def _region_matches_cell(self) -> "BaseSettings":
        expected = REGION_OF_CELL[self.ifp_cell]
        if self.ifp_region != expected:
            # Reported against IFP_REGION by load().
            raise ValueError(f"IFP_REGION must be {expected} when IFP_CELL is {self.ifp_cell}")
        return self


T = TypeVar("T", bound=BaseSettings)


def env_name(field_name: str) -> str:
    """The environment variable of a settings field: lower_snake -> UPPER_SNAKE."""
    return field_name.upper()


def _stop(missing: list[str], invalid: list[str]) -> None:
    service = os.environ.get("IFP_SERVICE") or "This service"
    parts = []
    if missing:
        parts.append("missing required setting " + ", ".join(missing))
    if invalid:
        parts.append("wrong value: " + "; ".join(invalid))
    message = (
        f"{service} cannot start: " + " and ".join(parts) + ". "
        "Settings are environment variables. The service README lists them; "
        "docs/contracts/topology.yaml gives their values."
    )
    log_event("settings_invalid", "error", missing=missing, invalid=[item.split(" ")[0] for item in invalid])
    raise SettingsError(message)


def load(model: type[T]) -> T:
    """Read UPPER_SNAKE environment variables into the model's lower_snake fields.

    A missing required variable stops the process with a plain message.
    """
    values: dict[str, str] = {}
    for field_name in model.model_fields:
        raw = os.environ.get(env_name(field_name))
        if raw is None or raw.strip() == "":
            continue  # empty counts as "not set"
        values[field_name] = raw

    try:
        return model.model_validate(values)
    except pydantic.ValidationError as exc:
        missing: list[str] = []
        invalid: list[str] = []
        for error in exc.errors(include_input=False, include_url=False, include_context=False):
            location = error.get("loc") or ()
            name = env_name(str(location[0])) if location else ""
            if error.get("type") == "missing":
                missing.append(name)
                continue
            reason = str(error.get("msg", "not valid"))
            if reason.startswith("Value error, "):
                reason = reason[len("Value error, "):]
            invalid.append(f"{name} ({reason})" if name else reason)
        _stop(missing, invalid)
        raise  # not reached: _stop always raises


def db_password(role: str) -> str:
    """The password of a database role, from IFP_PW_<ROLE> (tokens.md, section 7.1).

    db_password("session_app") reads IFP_PW_SESSION_APP. A missing variable stops the process.
    """
    if not _ROLE_NAME.fullmatch(role):
        raise ValueError("a database role name is lower-case letters, digits and underscores")
    name = "IFP_PW_" + role.upper()
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        _stop([name], [])
    return value  # type: ignore[return-value]
