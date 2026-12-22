"""The landing root and its completion marker.

Layout of a landing root (docs/contracts/generated-layout.md, section 3.6):

    <landing root>/<product id>/<object>.jsonl
    <landing root>/<product id>/_manifest.json      written last for that product
    <landing root>/_seed.json                       written last of all (this job's marker)

`_seed.json` is this job's own file. It says which run filled the root:

    {"version": 1, "scope": "cell", "cell": "eu", "seed": 20261221,
     "products": [], "rows": 0, "complete": true}

The reader (ingest-batch) looks at product folders only and ignores a folder without
`_manifest.json`; a file in the root is not a product folder.

SKELETON: PRODUCTS is empty, so no product folder is written. When the data products exist,
their generators are called here (generated-layout.md, section 3.5) and listed in the marker.

The list of products is part of what "the same run" means. A volume that an older version of
this job marked complete with another list (for example the empty list of the skeleton) is
not skipped: it is refused with the "reset the volumes" message, so it is never taken for
filled when it holds none of the products of this version.
"""

from __future__ import annotations

import json
import os
import stat
from dataclasses import dataclass

MARKER = "_seed.json"
MARKER_MODE = 0o644

# (product id, generator) pairs of each scope. Empty in the skeleton.
PRODUCTS: dict[str, tuple] = {"global": (), "cell": ()}

RESET_HINT = 'To make the data again, reset the volumes: "docker compose down -v".'


class SeedError(Exception):
    """A plain message for the person who started the platform."""


@dataclass(frozen=True)
class Outcome:
    skipped: bool
    products: int
    rows: int


def _marker_content(scope: str, cell: str | None, seed: int) -> dict:
    return {
        "version": 1,
        "scope": scope,
        "cell": cell,
        "seed": seed,
        "products": [product for product, _ in PRODUCTS[scope]],
        "rows": 0,
        "complete": True,
    }


def _read_marker(path: str) -> dict | None:
    """The marker, None if there is none. A marker that cannot be read is refused: this job
    does not guess what an earlier run wrote."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise SeedError(f"{path} exists and is not a plain file. {RESET_HINT}")
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        raise SeedError(f"{path} cannot be read ({type(exc).__name__}). {RESET_HINT}") from exc
    if not isinstance(data, dict):
        raise SeedError(f"{path} is not a marker of this job. {RESET_HINT}")
    return data


def _count(products) -> int:
    return len(products) if isinstance(products, list) else 0


def write_landing(out_dir: str, scope: str, cell: str | None, seed: int) -> Outcome:
    if os.path.islink(out_dir) or not os.path.isdir(out_dir):
        raise SeedError(
            f"No volume is mounted at {out_dir}. Check SEED_OUT_DIR and the volumes of this job "
            "in the Compose file."
        )
    wanted = _marker_content(scope, cell, seed)
    marker_path = os.path.join(out_dir, MARKER)
    existing = _read_marker(marker_path)
    if existing is not None:
        same_run = all(existing.get(key) == wanted[key] for key in ("version", "scope", "cell", "seed"))
        if same_run and existing.get("products") != wanted["products"]:
            raise SeedError(
                f"{out_dir} was filled by another version of this job: it holds "
                f"{_count(existing.get('products'))} data products, this version makes "
                f"{len(wanted['products'])}. Data of two runs is never mixed. {RESET_HINT}"
            )
        if same_run and existing.get("complete") is True:
            return Outcome(True, len(existing.get("products") or []), int(existing.get("rows") or 0))
        raise SeedError(
            f"{out_dir} was filled by another run (scope {existing.get('scope')}, cell "
            f"{existing.get('cell')}, seed {existing.get('seed')}); this run is scope {scope}, cell {cell}, "
            f"seed {seed}. Data of two runs is never mixed. {RESET_HINT}"
        )

    # The products would be generated here, each into its own folder, _manifest.json last.

    temporary = marker_path + ".tmp"
    try:
        with open(temporary, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(wanted, handle, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, MARKER_MODE)
        os.replace(temporary, marker_path)
    except PermissionError as exc:
        raise SeedError(
            f"Not allowed to write into {out_dir}. The folder must belong to the user of this job "
            "(uid 10001). The job volumes-init makes it; check that it ran first."
        ) from exc
    except OSError as exc:
        raise SeedError(f"Could not write into {out_dir} ({exc.strerror or type(exc).__name__}).") from exc
    return Outcome(False, len(wanted["products"]), 0)
