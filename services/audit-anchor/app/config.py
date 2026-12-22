"""Settings of audit-anchor: environment variables only.

Names and values: docs/contracts/topology.yaml, service audit-anchor-<cell>.
A missing or wrong variable stops the start with a plain message.

This service has a memory limit of 32 MiB. The settings helper of the shared package loads
pydantic, which alone needs more than that. So the few settings are read by hand here, with
the same rules, the same message and the same log event as ifp_common.settings.
"""

from __future__ import annotations

import dataclasses
import os

from ifp_common.logging import log_event

IFP_SERVICE = "audit-anchor"
REGION_OF_CELL = {"eu": "EU", "us": "US", "global": "GLOBAL"}
LOG_LEVELS = ("debug", "info", "warning", "error")


class SettingsError(SystemExit):
    """A setting is missing or wrong. The message is plain and safe to print; exit code 1."""


@dataclasses.dataclass(frozen=True)
class Settings:
    ifp_cell: str  # IFP_CELL: eu, us or global
    ifp_region: str  # IFP_REGION: EU, US or GLOBAL; must match the cell
    ifp_service: str  # IFP_SERVICE: this image accepts only audit-anchor
    anchor_file: str  # ANCHOR_FILE: the file anchor lines are appended to (volume <cell>-audit-anchor)
    ifp_log_level: str = "info"  # IFP_LOG_LEVEL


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


def load_settings() -> Settings:
    """Read the settings. An empty variable counts as not set."""
    values = {name: (os.environ.get(name) or "").strip() for name in
              ("IFP_CELL", "IFP_REGION", "IFP_SERVICE", "ANCHOR_FILE", "IFP_LOG_LEVEL")}
    missing = [name for name in ("IFP_CELL", "IFP_REGION", "IFP_SERVICE", "ANCHOR_FILE") if not values[name]]
    invalid: list[str] = []

    cell, region = values["IFP_CELL"], values["IFP_REGION"]
    if cell and cell not in REGION_OF_CELL:
        invalid.append("IFP_CELL (must be eu, us or global)")
    elif cell and region and region != REGION_OF_CELL[cell]:
        invalid.append(f"IFP_REGION (must be {REGION_OF_CELL[cell]} when IFP_CELL is {cell})")
    if values["IFP_SERVICE"] and values["IFP_SERVICE"] != IFP_SERVICE:
        invalid.append(f"IFP_SERVICE (must be {IFP_SERVICE} for this image)")
    level = values["IFP_LOG_LEVEL"].lower() or "info"
    if level not in LOG_LEVELS:
        invalid.append("IFP_LOG_LEVEL (must be debug, info, warning or error)")

    if missing or invalid:
        _stop(missing, invalid)
    return Settings(cell, region, values["IFP_SERVICE"], values["ANCHOR_FILE"], level)
