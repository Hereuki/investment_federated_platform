"""volumes-init: make the folder layout of the shared volumes. Run with: python -m app

Exit codes (docs/contracts/api/jobs.md, section 2):
  0  every folder exists with the right owner and mode (also when all was already there)
  1  a folder could not be created or changed (the message names it)
  2  bad settings: an unknown scope, a wrong number, a mount point that is missing
"""

from __future__ import annotations

import os
import sys

from ifp_common import settings as ifp_settings
from ifp_common.logging import log_event, setup_logging
from ifp_common.settings import BaseSettings
from pydantic import field_validator, model_validator

from app import layout
from app.prepare import MountError, PrepareError, check_mounts, prepare

IFP_SERVICE = "volumes-init"
VOLUMES_ROOT = "/vol"
EXIT_NOT_PREPARED = 1
EXIT_BAD_SETTINGS = 2


class Settings(BaseSettings):
    # VOLUMES_INIT_SCOPE: "global" (the volumes that exist once) or "cell" (one cell's volumes).
    volumes_init_scope: str
    # VOLUMES_INIT_SLOTS: how many slot folders to make (scope cell only), 1 to 99.
    volumes_init_slots: int = 10
    # VOLUMES_INIT_GRAPH_SLOTS: how many Neo4j slot folders neo4j-slot-<nn> to make (scope cell
    # only), 0 to 99 (from branch 44; topology.md 9.4).
    volumes_init_graph_slots: int = 0
    # VOLUMES_INIT_UID, VOLUMES_INIT_GID: the owner to set.
    volumes_init_uid: int = 10001
    volumes_init_gid: int = 10001

    @field_validator("ifp_service")
    @classmethod
    def _is_this_service(cls, value: str) -> str:
        if value != IFP_SERVICE:
            raise ValueError(f"must be {IFP_SERVICE} for this image")
        return value

    @field_validator("volumes_init_scope")
    @classmethod
    def _scope_is_known(cls, value: str) -> str:
        if value not in ("global", "cell"):
            raise ValueError("must be global or cell")
        return value

    @field_validator("volumes_init_slots")
    @classmethod
    def _slots_in_range(cls, value: int) -> int:
        if not 1 <= value <= layout.MAX_SLOTS:
            raise ValueError(f"must be a whole number from 1 to {layout.MAX_SLOTS}")
        return value

    @field_validator("volumes_init_graph_slots")
    @classmethod
    def _graph_slots_in_range(cls, value: int) -> int:
        if not 0 <= value <= layout.MAX_SLOTS:
            raise ValueError(f"must be a whole number from 0 to {layout.MAX_SLOTS}")
        return value

    @field_validator("volumes_init_uid", "volumes_init_gid")
    @classmethod
    def _owner_is_not_root(cls, value: int) -> int:
        if not 1 <= value <= 65534:
            raise ValueError("must be a whole number from 1 to 65534")
        return value

    @model_validator(mode="after")
    def _scope_fits(self) -> "Settings":
        if self.volumes_init_scope == "cell" and self.ifp_cell == "global":
            raise ValueError("VOLUMES_INIT_SCOPE cell needs IFP_CELL eu or us")
        if self.volumes_init_scope == "global" and self.ifp_cell != "global":
            raise ValueError("VOLUMES_INIT_SCOPE global needs IFP_CELL global")
        return self


def run(settings: Settings, root: str = VOLUMES_ROOT, is_mount=os.path.ismount,
        identities_file: str = layout.IDENTITIES_FILE) -> int:
    scope = settings.volumes_init_scope
    uid, gid = settings.volumes_init_uid, settings.volumes_init_gid
    try:
        identities = layout.load_identities(identities_file) if scope == "cell" else ()
        wanted = layout.folders(scope, settings.volumes_init_slots, identities, settings.volumes_init_graph_slots)
        check_mounts(root, layout.mounts(scope), is_mount)
    except (MountError, ValueError) as exc:
        log_event("volumes_init.bad_settings", "error", scope=scope)
        print(f"volumes-init: {exc}", file=sys.stderr, flush=True)
        return EXIT_BAD_SETTINGS
    try:
        if os.geteuid() != 0:
            raise PrepareError(
                "This job must run as root (user 0:0) with the capabilities CHOWN, DAC_OVERRIDE "
                "and FOWNER, because it gives the folders to another user. "
                "Check its entry in the Compose file."
            )
        outcome = prepare(root, wanted, uid, gid)
    except PrepareError as exc:
        log_event("volumes_init.failed", "error", scope=scope)
        print(f"volumes-init: {exc}", file=sys.stderr, flush=True)
        return EXIT_NOT_PREPARED
    log_event(
        "volumes_init.done",
        scope=scope,
        folders=len(wanted),
        created=outcome.created,
        changed=outcome.changed,
        kept=outcome.kept,
        owner=f"{uid}:{gid}",
    )
    return 0


def main() -> int:
    try:
        settings = ifp_settings.load(Settings)
    except ifp_settings.SettingsError as exc:
        print(f"volumes-init: {exc.message}", file=sys.stderr, flush=True)
        return EXIT_BAD_SETTINGS
    setup_logging()
    return run(settings)


if __name__ == "__main__":
    sys.exit(main())
