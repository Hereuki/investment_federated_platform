"""The landing root: the data products of a scope, and the completion marker.

Layout of a landing root (docs/contracts/generated-layout.md, section 3.6):

    <landing root>/<product id>/<object>.jsonl
    <landing root>/<product id>/_manifest.json      written last for that product
    <landing root>/_seed.json                       written last of all (this job's marker)

The products are the batch data products of the scope, found in the data-products folder
(setting SEED_PRODUCTS_DIR, default /app/data-products). Their generators are run by
seedlib's runner (docs/contracts/api/ingest.md, part B): products in id order, a product that
is already complete is skipped, each manifest is written last.

`_seed.json` is this job's own file. It says which run filled the root:

    {"version": 1, "scope": "cell", "cell": "eu", "seed": 20261221,
     "products": ["derived.factor_exposures", ...], "rows": 1234, "complete": true}

"rows" is the sum of the rows in the products' manifests. The reader (ingest-batch) looks at
product folders only and ignores a folder without `_manifest.json`; a file in the root is not
a product folder.

The list of products is part of what "the same run" means. A volume that an older version of
this job marked complete with another list (for example the empty list of the skeleton) is
not skipped: it is refused with the "reset the volumes" message, so it is never taken for
filled when it holds other products than this version makes.
"""

from __future__ import annotations

import importlib
import json
import os
import stat
import sys
from dataclasses import dataclass
from typing import Callable

MARKER = "_seed.json"
MARKER_MODE = 0o644
MANIFEST = "_manifest.json"
PROBE = ".seed-data-write-test"
DEFAULT_PRODUCTS_DIR = "/app/data-products"

# (product id, discovered entry) pairs of each scope, in id order. Filled on first use from
# the data-products folder (see _products).
PRODUCTS: dict[str, tuple] = {}

RESET_HINT = 'To make the data again, reset the volumes: "docker compose down -v".'


class SeedError(Exception):
    """A plain message for the person who started the platform."""


class GeneratorFailed(SeedError):
    """A generator raised an error. Its folder has no manifest, so ingestion ignores it."""


@dataclass(frozen=True)
class Outcome:
    skipped: bool
    products: int
    rows: int


def products_dir() -> str:
    return os.environ.get("SEED_PRODUCTS_DIR") or DEFAULT_PRODUCTS_DIR


def _runner():
    """seedlib's runner, imported from <data-products>/_lib. The generators import seedlib too."""
    lib = os.path.join(products_dir(), "_lib")
    if not os.path.isfile(os.path.join(lib, "seedlib", "__init__.py")):
        raise SeedError(f"The data products are missing: no seedlib under {lib}. The image is incomplete.")
    if lib not in sys.path:
        sys.path.insert(0, lib)
    return importlib.import_module("seedlib.runner")


def _products(scope: str) -> tuple:
    if scope not in PRODUCTS:
        runner = _runner()
        try:
            entries = runner.discover(products_dir())
        except (runner.SettingsError, OSError) as exc:
            raise SeedError(f"The data products under {products_dir()} cannot be read: {exc}") from exc
        PRODUCTS[scope] = tuple(
            (entry["id"], entry)
            for entry in entries
            if entry["ingest"] == "batch" and runner.in_scope(entry, scope)
        )
    return PRODUCTS[scope]


def _marker_content(scope: str, cell: str | None, seed: int, rows: int = 0) -> dict:
    return {
        "version": 1,
        "scope": scope,
        "cell": cell,
        "seed": seed,
        "products": [product for product, _ in _products(scope)],
        "rows": rows,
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


def _not_writable(out_dir: str, exc: OSError) -> SeedError:
    if isinstance(exc, PermissionError):
        return SeedError(
            f"Not allowed to write into {out_dir}. The folder must belong to the user of this job "
            "(uid 10001). The job volumes-init makes it; check that it ran first."
        )
    return SeedError(f"Could not write into {out_dir} ({exc.strerror or type(exc).__name__}).")


def _manifest_rows(out_dir: str, product: str) -> int:
    path = os.path.join(out_dir, product, MANIFEST)
    try:
        with open(path, encoding="utf-8") as handle:
            manifest = json.load(handle)
        return sum(int(item["rows"]) for item in manifest["files"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise SeedError(f"{path} cannot be read after the run ({type(exc).__name__}). {RESET_HINT}") from exc


def write_landing(
    out_dir: str,
    scope: str,
    cell: str | None,
    seed: int,
    region: str | None = None,
    log: Callable[[str], None] = print,
) -> Outcome:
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

    # The folder must be writable before any generator runs, so the message is the plain one.
    probe = os.path.join(out_dir, PROBE)
    try:
        with open(probe, "wb"):
            pass
        os.remove(probe)
    except OSError as exc:
        raise _not_writable(out_dir, exc) from exc

    code = _runner().run(
        scope=scope, cell=cell, region=region, seed=seed,
        out_dir=out_dir, products_dir=products_dir(), log=log,
    )
    if code == 1:
        raise GeneratorFailed(
            "A data-product generator failed; its folder has no manifest. See the lines above. "
            "The marker is not written, so the next run tries again."
        )
    if code != 0:
        raise SeedError(f"The generators could not run (code {code}). See the lines above.")

    wanted["rows"] = sum(_manifest_rows(out_dir, product) for product in wanted["products"])
    temporary = marker_path + ".tmp"
    try:
        with open(temporary, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(wanted, handle, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, MARKER_MODE)
        os.replace(temporary, marker_path)
    except OSError as exc:
        raise _not_writable(out_dir, exc) from exc
    return Outcome(False, len(wanted["products"]), wanted["rows"])
