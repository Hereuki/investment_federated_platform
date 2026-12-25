"""The slot's assignment file, Neo4j form (tokens.md, section 6, as branch 41 extends it with the
Neo4j password; drawing 07: "Publish: CSV (sorted) + assignment.json into the slot's volume").

The builder writes `assignment.json.tmp` and renames it to `assignment.json`; only the final name
is ever read, so a half-written file is never seen. Beside it, in the folder `import.dir`, the
builder puts the build's CSV files, sorted by id (branch 44). The supervisor only reads them.

    {
      "version": 1, "engine": "neo4j", "generation": 17, "slot_no": 3, "state": "assigned",
      "build_id": "b_<32 hex>", "projection": "risk", "contract": "risk",
      "wall_scope": "eu-m001", "region": "EU", "assigned_at": "2026-12-21T08:41:30Z",
      "neo4j": {"password": "<43 characters, base64url>"},
      "import": {"dir": "csv-17",
                 "nodes": [{"label": "Build", "files": ["build.csv"]},
                           {"label": "Fund", "files": ["n_fund.csv"]}],
                 "relationships": [{"type": "HAS_PORTFOLIO", "files": ["e_has_portfolio.csv"]}]}
    }

An idle slot: {"version": 1, "engine": "neo4j", "generation": 18, "slot_no": 3, "state": "idle"},
or no file.

read() never raises for a missing file; validate() raises Invalid with the check that failed.
The password stays inside the Assignment object: Assignment.public() is what may be shown or
logged, and the dataclass hides the password from repr().
"""

from __future__ import annotations

import dataclasses
import json
import os
import re

FILE_NAME = "assignment.json"
MAX_FILE_BYTES = 262144
MAX_FILES = 512

_BUILD_ID = re.compile(r"^b_([0-9a-f]{32})$")
# Values that are compared with the :Build node or go into a file name: no quote, no space, no
# slash, no line break.
_WORD = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
# The builder makes 32 random bytes as base64url (43 characters).
_PASSWORD = re.compile(r"^[A-Za-z0-9_-]{20,128}$")
_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")
# A label of the ontology-to-label map (class to label) and a relationship type (object property
# to type); they go into the import's command line and into Cypher as `Label`.
_LABEL = re.compile(r"^[A-Z][A-Za-z0-9]{0,62}$")
_TYPE = re.compile(r"^[A-Z][A-Z0-9_]{0,62}$")
_DIR = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}$")
_FILE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,99}\.csv$")


@dataclasses.dataclass(frozen=True)
class Assignment:
    generation: int
    state: str                      # "assigned" or "idle"
    build_id: str | None = None
    projection: str | None = None
    contract: str | None = None
    wall_scope: str | None = None
    region: str | None = None
    import_dir: str | None = None   # absolute path of the CSV folder
    nodes: tuple = ()               # ((label, (path, ...)), ...)
    relationships: tuple = ()       # ((type, (path, ...)), ...)
    password: str | None = dataclasses.field(default=None, repr=False)

    def public(self) -> dict:
        """What may be logged or shown: no password, no data."""
        return {"generation": self.generation, "state": self.state, "build_id": self.build_id,
                "projection": self.projection, "wall_scope": self.wall_scope, "region": self.region}

    @property
    def labels(self) -> list[str]:
        """The labels of the build's own nodes (every label but Build)."""
        return [label for label, _ in self.nodes if label != "Build"]


class Invalid(Exception):
    """The file exists but cannot be used. `generation` is set when the file said it."""

    def __init__(self, check: str, generation: int | None = None):
        super().__init__(check)
        self.check = check
        self.generation = generation


def path(slot_dir: str) -> str:
    return os.path.join(slot_dir, FILE_NAME)


def signature(slot_dir: str) -> tuple | None:
    """A cheap fingerprint of the file (inode, times, size): the file is read again only when it
    changed. None: no file. A rename gives a new inode, so a replaced file is seen."""
    try:
        info = os.stat(path(slot_dir))
    except OSError:
        return None
    return (info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size)


def read(slot_dir: str) -> dict | None:
    """The parsed file, or None when there is none. Raises Invalid when it cannot be used."""
    try:
        with open(path(slot_dir), "rb") as handle:
            raw = handle.read(MAX_FILE_BYTES + 1)
    except FileNotFoundError:
        return None
    except OSError:
        raise Invalid("unreadable") from None
    if len(raw) > MAX_FILE_BYTES:
        raise Invalid("too_large")
    try:
        document = json.loads(raw)
    except ValueError:
        raise Invalid("not_json") from None
    if not isinstance(document, dict):
        raise Invalid("not_an_object")
    return document


def generation_of(document: dict) -> int | None:
    value = document.get("generation")
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def _groups(entries, pattern: re.Pattern, key: str, folder: str, generation: int, check: str) -> tuple:
    if not isinstance(entries, list):
        raise Invalid(check, generation)
    out, seen, count = [], set(), 0
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {key, "files"}:
            raise Invalid(check, generation)
        name, files = entry[key], entry["files"]
        if not isinstance(name, str) or not pattern.fullmatch(name) or name in seen:
            raise Invalid(check, generation)
        if not isinstance(files, list) or not files:
            raise Invalid(check, generation)
        paths = []
        for file in files:
            if not isinstance(file, str) or not _FILE.fullmatch(file):
                raise Invalid(check, generation)
            full = os.path.join(folder, file)
            if not os.path.isfile(full):
                raise Invalid("import_file_missing", generation)
            paths.append(full)
        count += len(paths)
        seen.add(name)
        out.append((name, tuple(paths)))
    if count > MAX_FILES:
        raise Invalid(check, generation)
    return tuple(out)


def validate(document: dict, *, slot_no: int, region: str, slot_dir: str) -> Assignment:
    """The checks, in order. Raises Invalid naming the failed check."""
    generation = generation_of(document)
    if generation is None:
        raise Invalid("generation")
    if document.get("version") != 1 or isinstance(document.get("version"), bool):
        raise Invalid("version", generation)
    if document.get("engine") != "neo4j":
        # An Ontop assignment (with "mapping" and "db") never starts a Neo4j load.
        raise Invalid("engine", generation)
    number = document.get("slot_no")
    if isinstance(number, bool) or number != slot_no:
        raise Invalid("slot_no", generation)
    state = document.get("state")
    if state == "idle":
        return Assignment(generation=generation, state="idle")
    if state != "assigned":
        raise Invalid("state", generation)

    build_id = document.get("build_id")
    if not (isinstance(build_id, str) and _BUILD_ID.fullmatch(build_id)):
        raise Invalid("build_id", generation)
    for name in ("projection", "contract", "wall_scope", "region"):
        if not isinstance(document.get(name), str) or not _WORD.fullmatch(document[name]):
            raise Invalid(name, generation)
    assigned_at = document.get("assigned_at")
    if not isinstance(assigned_at, str) or not _TIME.fullmatch(assigned_at):
        raise Invalid("assigned_at", generation)
    if document["region"] != region:
        raise Invalid("region", generation)
    neo4j = document.get("neo4j")
    if not isinstance(neo4j, dict) or set(neo4j) != {"password"}:
        raise Invalid("neo4j", generation)
    password = neo4j.get("password")
    if not isinstance(password, str) or not _PASSWORD.fullmatch(password):
        raise Invalid("neo4j_password", generation)
    spec = document.get("import")
    if not isinstance(spec, dict) or set(spec) != {"dir", "nodes", "relationships"}:
        raise Invalid("import", generation)
    if not isinstance(spec["dir"], str) or not _DIR.fullmatch(spec["dir"]):
        raise Invalid("import_dir", generation)
    folder = os.path.join(slot_dir, spec["dir"])
    if not os.path.isdir(folder):
        raise Invalid("import_dir", generation)
    nodes = _groups(spec["nodes"], _LABEL, "label", folder, generation, "import_nodes")
    relationships = _groups(spec["relationships"], _TYPE, "type", folder, generation, "import_relationships")
    if "Build" not in [label for label, _ in nodes]:
        # The one :Build node is part of the build; the load checks it at step 6.
        raise Invalid("import_build_node", generation)
    return Assignment(
        generation=generation, state="assigned", build_id=build_id,
        projection=document["projection"], contract=document["contract"],
        wall_scope=document["wall_scope"], region=document["region"], import_dir=folder,
        nodes=nodes, relationships=relationships, password=password,
    )
