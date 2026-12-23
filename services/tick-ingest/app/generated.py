"""The generated files and the demo world tick-ingest reads (docs/contracts/api/stream.md, 6.1).

    /app/generated/ingest/market.ticks.plan.json     the product's plan (product id, wall rule)
    /app/generated/checks/market.ticks.checks.json   the checks of severity reject (rule 3)
    /app/generated/policy/data.json                  this cell's walls (the live wall list)
    /app/generated/release.json                      release.loaded
    /app/data-products/_lib/seedlib                  the subjects of market.ticks (subject rule)

Everything is read and checked once at start. A file that is missing or does not have the
expected shape stops the start (GeneratedProblem): no tick could be checked safely without it.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass

from ifp_common.release import load_release

GENERATED_DIR = "/app/generated"
DATA_PRODUCTS_LIB = "/app/data-products/_lib"
PRODUCT = "market.ticks"
TARGET_TABLE = "ts.tick"

# The check kinds of generated/checks this service applies itself (rule 3 of stream.md 6.3).
# "required" is a field that must be present and not null; "unique" over the primary key is the
# table's primary key: a repeat is counted as a duplicate (ON CONFLICT DO NOTHING), never
# quarantined, because the broker delivers at least once.
CHECK_KINDS = ("required", "unique")

# kind -> (subject class, series prefix) of the plan's writes.
KIND_SUBJECT = {"trade_price": ("Instrument", "TICK-"), "mandate_mark": ("Portfolio", "MARK-")}


class GeneratedProblem(Exception):
    """The generated files cannot be used. The text names the file, never a value."""


def _read(path: str):
    try:
        with open(path, "rb") as handle:
            return json.loads(handle.read().decode("utf-8"))
    except FileNotFoundError:
        raise GeneratedProblem(f"{path} is missing") from None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise GeneratedProblem(f"{path} cannot be read as JSON") from None


@dataclass(frozen=True)
class Generated:
    product: str
    checks: tuple[dict, ...]
    walls: dict[str, dict]  # this cell's walls: id -> {"kind", "label"}
    release: dict
    instruments: frozenset[str]
    portfolios: frozenset[str]

    def required_fields(self) -> tuple[str, ...]:
        return tuple(check["column"] for check in self.checks if check["kind"] == "required")


def load_subjects(cell: str, lib: str = DATA_PRODUCTS_LIB) -> tuple[frozenset[str], frozenset[str]]:
    """The instruments and the mandate portfolios of the demo world (seedlib.world and
    seedlib.planted). The ids do not depend on the seed."""
    if not os.path.isfile(os.path.join(lib, "seedlib", "__init__.py")):
        raise GeneratedProblem(f"{lib}/seedlib is missing")
    if lib not in sys.path:
        sys.path.insert(0, lib)
    from seedlib import planted, world  # noqa: PLC0415 - from the image's data-products folder

    instruments = frozenset([world.share_id(n) for n in range(1, world.SHARE_COUNT + 1)]
                            + [world.bond_id(n) for n in range(1, world.BOND_COUNT + 1)])
    portfolios = frozenset(mandate["portfolio"] for mandate in planted.MANDATES[cell])
    return instruments, portfolios


def load(folder: str = GENERATED_DIR, *, cell: str, lib: str = DATA_PRODUCTS_LIB) -> Generated:
    plan_path = os.path.join(folder, "ingest", f"{PRODUCT}.plan.json")
    plan = _read(plan_path)
    if not isinstance(plan, dict) or plan.get("product") != PRODUCT:
        raise GeneratedProblem(f"{plan_path} is not the plan of {PRODUCT}")
    if plan.get("walls") != {"kind": "rows", "column": "walls"}:
        raise GeneratedProblem(f"{plan_path}: the wall rule of {PRODUCT} is not rows by the column walls")
    if (plan.get("residency") or {}).get("kind") != "cell":
        raise GeneratedProblem(f"{plan_path}: {PRODUCT} is not resident in the cell")
    tables = {write.get("table") for obj in (plan.get("objects") or {}).values() for write in obj.get("writes", [])}
    if tables != {TARGET_TABLE}:
        raise GeneratedProblem(f"{plan_path}: {PRODUCT} does not write {TARGET_TABLE} only")

    checks_path = os.path.join(folder, "checks", f"{PRODUCT}.checks.json")
    document = _read(checks_path)
    if not isinstance(document, dict) or document.get("product") != PRODUCT or not isinstance(document.get("checks"), list):
        raise GeneratedProblem(f"{checks_path} is not the check list of {PRODUCT}")
    checks = []
    for check in document["checks"]:
        if not isinstance(check, dict) or check.get("severity") != "reject":
            continue
        if check.get("kind") not in CHECK_KINDS:
            raise GeneratedProblem(f"{checks_path}: the check kind {check.get('kind')} is not known to tick-ingest")
        if check["kind"] == "required" and not isinstance(check.get("column"), str):
            raise GeneratedProblem(f"{checks_path}: a required check names no column")
        if check["kind"] == "unique" and check.get("columns") != ["series_id", "ts", "seq"]:
            raise GeneratedProblem(f"{checks_path}: a unique check that is not the primary key of {TARGET_TABLE}")
        checks.append(check)

    policy_path = os.path.join(folder, "policy", "data.json")
    policy = _read(policy_path)
    raw_walls = ((policy or {}).get("ifp") or {}).get("walls") if isinstance(policy, dict) else None
    if not isinstance(raw_walls, dict):
        raise GeneratedProblem(f"{policy_path} has no walls")
    walls = {}
    for wall_id, wall in raw_walls.items():
        if isinstance(wall, dict) and wall.get("cell") == cell:
            if wall.get("kind") not in ("mandate", "restricted_list") or not isinstance(wall.get("label"), str):
                raise GeneratedProblem(f"{policy_path}: the wall {wall_id} has no kind or label")
            walls[wall_id] = {"kind": wall["kind"], "label": wall["label"]}

    release_path = os.path.join(folder, "release.json")
    try:
        release = load_release(release_path)
    except FileNotFoundError:
        raise GeneratedProblem(f"{release_path} is missing") from None
    except (OSError, ValueError) as exc:
        raise GeneratedProblem(str(exc)) from None

    instruments, portfolios = load_subjects(cell, lib)
    return Generated(product=PRODUCT, checks=tuple(checks), walls=walls, release=release,
                     instruments=instruments, portfolios=portfolios)
