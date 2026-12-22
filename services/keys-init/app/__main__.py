"""keys-init: make this cell's keys. Run with: python -m app

Exit codes (docs/contracts/api/jobs.md, section 3):
  0  every key file and keys.json exist (also when every key was already there)
  1  the volume is inconsistent (for example a public key without its private key);
     nothing was changed. Also: a setting is missing or wrong
  2  the volume is not writable, or a folder volumes-init should have made is missing
Messages go to stderr and never hold key material.
"""

from __future__ import annotations

import sys

from ifp_common import settings as ifp_settings
from ifp_common.logging import log_event, setup_logging
from ifp_common.settings import BaseSettings
from pydantic import field_validator

from app.make import KeysError, VolumeError, ensure_all

IFP_SERVICE = "keys-init"
SYSTEMS_DIR = "/app/systems"  # the repository folder systems/, copied into the image if it exists
EXIT_INCONSISTENT = 1
EXIT_VOLUME = 2


class Settings(BaseSettings):
    # KEYS_DIR: where Compose mounts the volume <cell>-keys for this job.
    keys_dir: str = "/keys"

    @field_validator("ifp_service")
    @classmethod
    def _is_this_service(cls, value: str) -> str:
        if value != IFP_SERVICE:
            raise ValueError(f"must be {IFP_SERVICE} for this image")
        return value

    @field_validator("ifp_cell")
    @classmethod
    def _is_a_cell(cls, value: str) -> str:
        if value == "global":
            raise ValueError("must be eu or us: keys belong to one cell")
        return value


def run(settings: Settings, systems_dir: str | None = SYSTEMS_DIR, **options) -> int:
    try:
        outcome = ensure_all(settings.ifp_cell, settings.keys_dir, systems_dir, **options)
    except KeysError as exc:
        volume = isinstance(exc, VolumeError)
        log_event("keys_volume_not_usable" if volume else "keys_inconsistent", "error")
        print(f"keys-init: {exc}", file=sys.stderr, flush=True)
        return EXIT_VOLUME if volume else EXIT_INCONSISTENT
    # Counts only. A key, or any part of one, is never logged.
    log_event("keys_ready", present=outcome.kept, created=len(outcome.created))
    return 0


def main() -> int:
    settings = ifp_settings.load(Settings)
    setup_logging()
    return run(settings)


if __name__ == "__main__":
    sys.exit(main())
