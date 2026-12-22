"""Settings of the supervisor, read from the environment (topology.yaml;
docs/contracts/api/ontop-supervisor.md, section 3). The skeleton reads the ones it uses."""

from __future__ import annotations

import dataclasses
import os

MODES = ("slot", "steward", "steward-allwalls")
PORT = 8000  # every in-house HTTP listener uses 8000 inside its container
DEFAULT_SLOT_DIR = "/run/ifp/slot"
STEWARD_ROLE = {"steward": "steward_ro", "steward-allwalls": "steward_allwalls"}


class SettingsError(ValueError):
    """A setting is missing or wrong. The message is plain and safe to print."""


@dataclasses.dataclass(frozen=True)
class Settings:
    service: str            # IFP_SERVICE, for example "ontop-slot-03"
    cell: str               # IFP_CELL: "eu" or "us"
    mode: str               # ONTOP_MODE: slot | steward | steward-allwalls
    slot_no: int | None     # SLOT_NO (slot mode only)
    slot_dir: str | None    # SLOT_DIR (slot mode only)
    port: int = PORT
    log_level: str = "info"


def load(environ: dict | None = None) -> Settings:
    env = os.environ if environ is None else environ

    def required(name: str) -> str:
        value = (env.get(name) or "").strip()
        if not value:
            raise SettingsError(f"{name} is not set")
        return value

    service = required("IFP_SERVICE")
    cell = required("IFP_CELL")
    if cell not in ("eu", "us"):
        raise SettingsError("IFP_CELL must be eu or us")
    mode = required("ONTOP_MODE")
    if mode not in MODES:
        raise SettingsError("ONTOP_MODE must be one of: " + ", ".join(MODES))

    slot_no = None
    slot_dir = None
    if mode == "slot":
        raw = required("SLOT_NO")
        if not raw.isdigit() or not 1 <= int(raw) <= 99:
            raise SettingsError("SLOT_NO must be a number from 01 to 99")
        slot_no = int(raw)
        slot_dir = (env.get("SLOT_DIR") or "").strip() or DEFAULT_SLOT_DIR
    else:
        # The mode and the database role must go together, so that a wrong pairing never
        # gives an endpoint that sees more than its name says.
        role = (env.get("RECORD_DB_USER") or "").strip()
        if role and role != STEWARD_ROLE[mode]:
            raise SettingsError(f"RECORD_DB_USER must be {STEWARD_ROLE[mode]} when ONTOP_MODE is {mode}")

    port_text = (env.get("ONTOP_SUPERVISOR_PORT") or str(PORT)).strip()
    if not port_text.isdigit() or not 1 <= int(port_text) <= 65535:
        raise SettingsError("ONTOP_SUPERVISOR_PORT must be a port number")

    level = (env.get("IFP_LOG_LEVEL") or "info").strip().lower()
    if level not in ("debug", "info", "warning", "error"):
        level = "info"
    return Settings(service, cell, mode, slot_no, slot_dir, int(port_text), level)
