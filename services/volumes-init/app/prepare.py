"""Make the folders and give them to the service user.

Rules:
- Only folders of the layout are touched. No file is created, changed or deleted.
- A folder that exists is kept. Its owner and mode are set again if they differ.
- A name of the layout that exists as a file or as a link is refused: this job never follows a
  link out of a volume.
- Running twice gives the same result as running once.
"""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from typing import Callable

from app.layout import Folder

OWNER_UID = 10001
OWNER_GID = 10001


class PrepareError(Exception):
    """A folder could not be created or changed. A plain message for the person who started
    the platform (exit code 1)."""


class MountError(Exception):
    """A mount point is missing: the job was started with the wrong volumes (exit code 2)."""


@dataclass
class Outcome:
    created: int = 0
    changed: int = 0  # existed with another owner or mode
    kept: int = 0  # existed and was already right


def check_mounts(root: str, names: tuple[str, ...], is_mount: Callable[[str], bool] = os.path.ismount) -> None:
    """Every expected volume must really be mounted. Without this check the folders would be
    made inside the container and be lost when it ends."""
    for name in names:
        path = os.path.join(root, name)
        if not os.path.isdir(path) or os.path.islink(path):
            raise MountError(
                f"No volume is mounted at {path}. Check the volumes of this job in the Compose file."
            )
        if not is_mount(path):
            raise MountError(
                f"{path} is a plain folder of the container, not a volume. "
                "Check the volumes of this job in the Compose file."
            )


def _set_owner_and_mode(path: str, mode: int, uid: int, gid: int) -> bool:
    """Returns True if something was changed."""
    info = os.lstat(path)
    changed = False
    if info.st_uid != uid or info.st_gid != gid:
        os.chown(path, uid, gid, follow_symlinks=False)
        changed = True
    if stat.S_IMODE(info.st_mode) != mode:
        os.chmod(path, mode)
        changed = True
    return changed


def prepare(root: str, layout: list[Folder], uid: int = OWNER_UID, gid: int = OWNER_GID) -> Outcome:
    outcome = Outcome()
    for folder in layout:
        path = os.path.join(root, folder.path)
        try:
            try:
                info = os.lstat(path)
            except FileNotFoundError:
                os.mkdir(path, folder.mode)
                _set_owner_and_mode(path, folder.mode, uid, gid)
                outcome.created += 1
                continue
            if stat.S_ISLNK(info.st_mode):
                raise PrepareError(
                    f"{path} is a link. This job does not follow links. "
                    'Remove it, or reset the volumes with "docker compose down -v".'
                )
            if not stat.S_ISDIR(info.st_mode):
                raise PrepareError(
                    f"{path} exists and is not a folder. "
                    'Remove it, or reset the volumes with "docker compose down -v".'
                )
            if _set_owner_and_mode(path, folder.mode, uid, gid):
                outcome.changed += 1
            else:
                outcome.kept += 1
        except PermissionError as exc:
            raise PrepareError(
                f"Not allowed to prepare {path}. This job must run as root (user 0:0) with the "
                "capabilities CHOWN, DAC_OVERRIDE and FOWNER. Check its entry in the Compose file."
            ) from exc
        except OSError as exc:
            if isinstance(exc, FileNotFoundError):
                raise PrepareError(f"The folder above {path} is missing.") from exc
            raise PrepareError(f"Could not prepare {path}: {exc.strerror or type(exc).__name__}.") from exc
    return outcome
