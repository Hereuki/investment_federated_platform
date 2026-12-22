"""Run the generators and write the landing files with their manifests.

This is the one entry point of the jobs ref-publish (scope global) and
seed-data-<cell> (scope cell). It follows docs/contracts/api/ingest.md, part
B: products in id order, a product that is already complete is skipped, the
manifest is written last and by rename.

From a shell, with data-products/_lib on the Python path:

    python -m seedlib --scope global --seed 20261221 --out /landing
    python -m seedlib --scope cell --cell eu --region EU --seed 20261221 --out /landing

Each option has a setting that is read when the option is not given:
SEED_SCOPE, IFP_CELL, IFP_REGION, SEED_VALUE, SEED_OUT_DIR, SEED_PRODUCTS_DIR.

From Python:

    from seedlib import runner
    code = runner.run(scope="cell", cell="eu", region="EU", seed=20261221, out_dir="/landing")

Exit codes: 0 every product of the scope is complete; 1 a generator raised an
error (its folder has no manifest, so ingestion ignores it); 2 bad settings,
or the output folder cannot be written.

It reaches no network and no database.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import pathlib
import shutil
import sys
import traceback

from . import miniyaml, planted

FAMILIES = ("market", "reference", "alternative", "internal", "derived")
PRODUCT_FILES = ("contract.odcs.yaml", "mapping.yaml", "product.yaml", "generator.py")
MANIFEST = "_manifest.json"

EXIT_OK = 0
EXIT_GENERATOR_FAILED = 1
EXIT_BAD_SETTINGS = 2


class SettingsError(ValueError):
    """The run was asked for something it cannot do."""


def default_products_dir() -> pathlib.Path:
    """The data-products folder this package lives in (data-products/_lib/seedlib)."""
    return pathlib.Path(__file__).resolve().parents[2]


def discover(products_dir: pathlib.Path | None = None) -> list[dict]:
    """Every data product under the folder, in id order.

    Each entry has: id, family, folder, residency (global, cell or column),
    ingest (batch or stream) and contract_version.
    """
    root = pathlib.Path(products_dir) if products_dir else default_products_dir()
    found = []
    for family in FAMILIES:
        family_dir = root / family
        if not family_dir.is_dir():
            continue
        for folder in sorted(path for path in family_dir.iterdir() if path.is_dir()):
            product_file = folder / "product.yaml"
            contract_file = folder / "contract.odcs.yaml"
            if not product_file.is_file() or not contract_file.is_file():
                raise SettingsError(f"{folder}: product.yaml or contract.odcs.yaml is missing")
            product = miniyaml.top_level(product_file.read_text(encoding="utf-8"), str(product_file))
            contract = miniyaml.top_level(contract_file.read_text(encoding="utf-8"), str(contract_file))
            ident = f"{family}.{folder.name}"
            if product.get("product") != ident:
                raise SettingsError(f"{product_file}: product is {product.get('product')!r}, the folder says {ident!r}")
            residency = product.get("residency")
            ingest = product.get("ingest")
            if not isinstance(residency, dict) or residency.get("kind") not in ("global", "cell", "column"):
                raise SettingsError(f"{product_file}: residency must be written as {{ kind: global | cell | column }}")
            if not isinstance(ingest, dict) or ingest.get("mode") not in ("batch", "stream"):
                raise SettingsError(f"{product_file}: ingest must be written as {{ mode: batch | stream }}")
            version = contract.get("version")
            if not isinstance(version, str) or not version:
                raise SettingsError(f"{contract_file}: version is missing")
            found.append(
                {
                    "id": ident,
                    "family": family,
                    "folder": folder,
                    "residency": residency["kind"],
                    "ingest": ingest["mode"],
                    "contract_version": version,
                }
            )
    return sorted(found, key=lambda entry: entry["id"])


def in_scope(entry: dict, scope: str) -> bool:
    """Scope global: residency rule global. Scope cell: rule cell or column."""
    if scope == "global":
        return entry["residency"] == "global"
    return entry["residency"] in ("cell", "column")


def load_generator(entry: dict):
    """Import the generator of one product from its file and return its generate function."""
    path = entry["folder"] / "generator.py"
    name = "ifp_generator_" + entry["id"].replace(".", "_")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not callable(getattr(module, "generate", None)):
        raise SettingsError(f"{path}: there is no function generate(cell, region, seed, out_dir)")
    return module.generate


def _file_facts(path: pathlib.Path) -> dict:
    raw = path.read_bytes()
    return {"name": path.name, "rows": raw.count(b"\n"), "sha256": hashlib.sha256(raw).hexdigest()}


def read_manifest(folder: pathlib.Path) -> dict | None:
    path = folder / MANIFEST
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None


def is_complete(folder: pathlib.Path, entry: dict, seed: int) -> bool:
    manifest = read_manifest(folder)
    return bool(
        manifest
        and manifest.get("complete") is True
        and manifest.get("seed") == seed
        and manifest.get("contract_version") == entry["contract_version"]
    )


def write_manifest(folder: pathlib.Path, entry: dict, cell: str | None, seed: int) -> dict:
    """Count and hash the landing files of one product and write _manifest.json last, by rename."""
    manifest = {
        "product": entry["id"],
        "contract_version": entry["contract_version"],
        "cell": cell,
        "seed": seed,
        "files": [_file_facts(path) for path in sorted(folder.glob("*.jsonl"))],
        "complete": True,
    }
    temporary = folder / (MANIFEST + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(manifest, indent=2) + "\n")
    os.replace(temporary, folder / MANIFEST)
    return manifest


def _empty(folder: pathlib.Path) -> None:
    if folder.is_dir():
        for child in folder.iterdir():
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()
    folder.mkdir(parents=True, exist_ok=True)


def _check_settings(scope, cell, region, seed, out_dir) -> None:
    if scope not in ("global", "cell"):
        raise SettingsError(f"the scope must be global or cell, not {scope!r}")
    if not isinstance(seed, int) or isinstance(seed, bool):
        raise SettingsError("the seed must be a whole number")
    if scope == "cell":
        if cell not in planted.CELLS:
            raise SettingsError(f"scope cell needs a cell, one of {sorted(planted.CELLS)}; got {cell!r}")
        if region != planted.CELLS[cell]:
            raise SettingsError(f"cell {cell} has the region {planted.CELLS[cell]}; got {region!r}")
    elif cell is not None or region is not None:
        raise SettingsError("scope global takes no cell and no region")
    if out_dir in (None, ""):
        raise SettingsError("the output folder is missing")


def run(
    scope: str,
    cell: str | None,
    region: str | None,
    seed: int,
    out_dir,
    products_dir=None,
    only: str | None = None,
    log=print,
) -> int:
    """Write the landing files of every batch product of the scope. Returns the exit code.

    `only` limits the run to one product id. `log` gets one plain line per step.
    """
    try:
        _check_settings(scope, cell, region, seed, out_dir)
        entries = [entry for entry in discover(products_dir) if in_scope(entry, scope)]
        if only is not None:
            entries = [entry for entry in entries if entry["id"] == only]
            if not entries:
                raise SettingsError(f"{only!r} is not a product of scope {scope}")
        out_root = pathlib.Path(out_dir)
        out_root.mkdir(parents=True, exist_ok=True)
        probe = out_root / ".seedlib-write-test"
        probe.write_bytes(b"")
        probe.unlink()
    except SettingsError as error:
        log(f"seedlib: bad settings: {error}")
        return EXIT_BAD_SETTINGS
    except OSError as error:
        log(f"seedlib: the output folder cannot be written: {error}")
        return EXIT_BAD_SETTINGS

    failed = []
    for entry in entries:
        ident = entry["id"]
        if entry["ingest"] != "batch":
            log(f"seedlib: {ident}: a stream product has no landing file")
            continue
        folder = out_root / ident
        if is_complete(folder, entry, seed):
            log(f"seedlib: {ident}: already complete, skipped")
            continue
        try:
            _empty(folder)
            generate = load_generator(entry)
            generate(cell, region, seed, folder)
            manifest = write_manifest(folder, entry, cell, seed)
        except Exception:  # a generator may fail in any way; the run goes on
            failed.append(ident)
            log(f"seedlib: {ident}: FAILED\n{traceback.format_exc()}")
            try:
                (folder / MANIFEST).unlink(missing_ok=True)
                (folder / (MANIFEST + ".tmp")).unlink(missing_ok=True)
            except OSError:
                pass
            continue
        rows = sum(item["rows"] for item in manifest["files"])
        log(f"seedlib: {ident}: wrote {len(manifest['files'])} file(s), {rows} line(s)")
    if failed:
        log(f"seedlib: {len(failed)} product(s) failed: {', '.join(failed)}")
        return EXIT_GENERATOR_FAILED
    log(f"seedlib: scope {scope}: every product is complete")
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    env = os.environ
    parser = argparse.ArgumentParser(
        prog="python -m seedlib",
        description="Write the synthetic landing files of the data products.",
    )
    parser.add_argument("--scope", default=env.get("SEED_SCOPE"), help="global or cell (setting SEED_SCOPE)")
    parser.add_argument("--cell", default=env.get("IFP_CELL"), help="eu or us; scope cell only (setting IFP_CELL)")
    parser.add_argument("--region", default=env.get("IFP_REGION"), help="EU or US; scope cell only (setting IFP_REGION)")
    parser.add_argument("--seed", default=env.get("SEED_VALUE", str(planted.SEED)), help="the seed (setting SEED_VALUE)")
    parser.add_argument("--out", default=env.get("SEED_OUT_DIR", "/landing"), help="the landing root (setting SEED_OUT_DIR)")
    parser.add_argument("--products", default=env.get("SEED_PRODUCTS_DIR"), help="the data-products folder")
    parser.add_argument("--product", default=None, help="write this one product only")
    args = parser.parse_args(argv)
    try:
        seed = int(args.seed)
    except (TypeError, ValueError):
        print(f"seedlib: bad settings: the seed must be a whole number, not {args.seed!r}")
        return EXIT_BAD_SETTINGS
    scope = args.scope
    cell, region = args.cell, args.region
    if scope == "global":
        # The global job passes no cell to the generators, whatever the settings say.
        cell, region = None, None
    return run(
        scope=scope,
        cell=cell or None,
        region=region or None,
        seed=seed,
        out_dir=args.out,
        products_dir=args.products,
        only=args.product,
    )


if __name__ == "__main__":
    sys.exit(main())
