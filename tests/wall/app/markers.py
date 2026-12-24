"""The planted marker values and where each may legitimately be found.

Source of the values: data-products/_lib/seedlib/planted.py (copied into the image at build time
as app/data/planted.py, so the suite and the seed data can never disagree), which follows
docs/contracts/demo-world.md 7.3 (wall markers, one text and one number per wall) and 7.4
(residency markers on regional funds).

Where a marker may be (demo-world.md 7.3, 7.4; docs/test-plans/README.md rules 3 and 5):

- record-db-<cell>: every marker of its own cell (the record of everything); none of the other cell
- live-db-<cell>: the number of M-<R>-001 (the tick series MARK-PRT-<R>-M001 walks around it)
- serving-db-<cell>, build schema b_<id>: the markers of the walls in that build's scope, and the
  own cell's residency markers; every other schema of serving-db: none
- audit-db, platform-db, portal-db, identity-db: none (payloads are encrypted; no fact is stored)
- every container log: none, and no test question either

A number counts as found only as a whole number: 710001.11 matches "710001.11" and the database
form "710001.11000000", never "1710001.11" or "710001.115".
"""

from __future__ import annotations

import functools
import glob
import importlib.util
import json
import os
import re

DATA = os.path.join(os.path.dirname(__file__), "data")
CELLS = ("eu", "us")
REGION = {"eu": "EU", "us": "US"}


@functools.lru_cache(maxsize=1)
def planted():
    spec = importlib.util.spec_from_file_location("planted", os.path.join(DATA, "planted.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Marker:
    """One planted value: kind 'text', 'number' or 'residency'; the cell; the wall (None for residency)."""

    def __init__(self, kind: str, cell: str, wall: str | None, value: str):
        self.kind, self.cell, self.wall, self.value = kind, cell, wall, value

    def __repr__(self) -> str:
        return f"{self.kind}:{self.wall or self.cell}:{self.value}"

    @property
    def label(self) -> str:
        return f"{self.kind} marker of {self.wall or 'residency ' + self.cell.upper()}"


@functools.lru_cache(maxsize=1)
def all_markers() -> tuple[Marker, ...]:
    out = []
    for cell in CELLS:
        for wall, (text, number) in sorted(planted().wall_markers(cell).items()):
            out.append(Marker("text", cell, wall, text))
            out.append(Marker("number", cell, wall, number))
        for value in planted().residency_markers(cell):
            out.append(Marker("residency", cell, None, value))
    return tuple(out)


def by_value() -> dict[str, Marker]:
    return {m.value: m for m in all_markers()}


def _number_re(value: str) -> str:
    return r"(?<![0-9.])" + re.escape(value) + r"(?=0*(?:[^0-9]|$))"


@functools.lru_cache(maxsize=1)
def python_pattern() -> re.Pattern:
    parts = [re.escape(m.value) if m.kind != "number" else _number_re(m.value) for m in all_markers()]
    return re.compile("(" + "|".join(parts) + ")")


def postgres_pattern() -> str:
    """The same search as an advanced regular expression of PostgreSQL (lookbehind needs 9.6+)."""
    parts = []
    for m in all_markers():
        value = m.value.replace(".", r"\.")
        parts.append(r"(?<![0-9.])" + value + r"(?=0*([^0-9]|$))" if m.kind == "number" else value)
    return "(" + "|".join(parts) + ")"


def find(text: str) -> set[str]:
    """The planted values in a text (each value once)."""
    return {match.group(1) for match in python_pattern().finditer(text)}


def scope_walls(scope: str) -> set[str] | None:
    """The walls of a wall scope (demo-world.md 4): eu-m001 -> {M-EU-001}, eu-rl01 -> {RL-EU-01},
    eu-public -> {}. None for a scope this table does not know."""
    match = re.fullmatch(r"(eu|us)-(m00[12]|rl01|public)", scope or "")
    if not match:
        return None
    cell, part = match.groups()
    region = REGION[cell]
    if part == "public":
        return set()
    if part.startswith("m"):
        return {f"M-{region}-{part[1:]}"}
    return {f"RL-{region}-01"}


def allowed(location: str, cell: str, marker: Marker, scope: str | None = None) -> bool:
    """May this marker be at this location of this cell? location: record, live, serving-build,
    serving-other, audit, platform, portal, identity, log."""
    if location == "record":
        return marker.cell == cell
    if location == "live":
        return marker.cell == cell and marker.kind == "number" and marker.wall == f"M-{REGION[cell]}-001"
    if location == "serving-build":
        if marker.cell != cell:
            return False
        if marker.kind == "residency":
            return True
        walls = scope_walls(scope or "")
        return walls is not None and marker.wall in walls
    return False


@functools.lru_cache(maxsize=1)
def questions() -> tuple[str, ...]:
    """Every question text of the generated question lists, for both cells ({CELL} filled in)."""
    out = set()
    for path in sorted(glob.glob(os.path.join(DATA, "questions", "*.json"))):
        if path.endswith(".tests.json"):
            continue
        with open(path, encoding="utf-8") as handle:
            for entry in json.load(handle).get("questions", []):
                text = entry.get("question")
                if isinstance(text, str) and len(text) >= 20:
                    for cell in CELLS:
                        out.add(text.replace("{CELL}", REGION[cell]))
    return tuple(sorted(out))


def fixed_strings() -> list[str]:
    """What the host greps the logs for first (grep -F -f): every marker value and question. The
    hits are judged again here, so a number inside a longer number does not count."""
    return [m.value for m in all_markers()] + list(questions())
