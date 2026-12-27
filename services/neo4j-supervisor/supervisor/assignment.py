"""The assignment of a Neo4j slot (tokens.md 6.1) and its export folder
(api/neo4j-supervisor.md, section 5).

The builder writes the CSV files into SLOT_DIR/export/ (one file per node label and relationship
type, sorted by id, as the export plan generated/builder/<projection>.export.json names them),
then the manifest export/_manifest.json, then `assignment.json.tmp`, renamed to
`assignment.json`. Only the final name is read, so a half-written file is never seen.

    {"version": 2, "engine": "neo4j", "generation": 4, "slot_no": 3, "state": "assigned",
     "build_id": "b_<32 hex>", "projection": "risk", "contract": "risk", "wall_scope": "eu-m001",
     "region": "EU", "time_pair": {"as_of": "2026-12-18", "known_at": "2026-12-21T08:40:11Z"},
     "export": {"folder": "export", "manifest_sha256": "<64 hex>"},
     "neo4j": {"password": "<43 characters, base64url>"}, "assigned_at": "2026-12-21T08:41:30Z"}

The manifest export/_manifest.json (api/neo4j-supervisor.md section 5, tokens.md 6.1); only
`name` and `sha256` of each entry are read, the builder's other members are allowed:

    {"files": [{"name": "nodes_Holding.csv", "sha256": "<64 hex>", "kind": "nodes", ...}, ...], ...}

read() never raises for a missing file; validate() raises Invalid with the check that failed.
With allow_absent_export (the first generation seen after a start: manager.py, the resume), an
`assigned` file whose export/ is absent passes with export_dir None; the manager then needs the
resume marker (resume.py). An export/ that is present is always checked in full.
The password stays inside the Assignment object: public() is what may be shown or logged.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import re

from .release import ExportPlan

FILE_NAME = "assignment.json"
MANIFEST = "_manifest.json"
MAX_FILE_BYTES = 65536
MAX_MANIFEST_BYTES = 1048576

_BUILD_ID = re.compile(r"^b_[0-9a-f]{32}$")
_WORD = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_PASSWORD = re.compile(r"^[A-Za-z0-9_-]{20,128}$")
_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SHA = re.compile(r"^[0-9a-f]{64}$")


@dataclasses.dataclass(frozen=True)
class Assignment:
    generation: int
    state: str                      # "assigned" or "idle"
    build_id: str | None = None
    projection: str | None = None
    contract: str | None = None
    wall_scope: str | None = None
    region: str | None = None
    as_of: str | None = None
    known_at: str | None = None
    export_dir: str | None = None   # None: export/ is absent (allow_absent_export, a resume)
    manifest_sha256: str | None = None
    plan: ExportPlan | None = None
    password: str | None = dataclasses.field(default=None, repr=False)

    def public(self) -> dict:
        """What may be logged or shown: no password, no data."""
        return {"generation": self.generation, "state": self.state, "build_id": self.build_id,
                "projection": self.projection, "wall_scope": self.wall_scope, "region": self.region}

    def files(self, kind: str) -> list[tuple[str, str]]:
        """(label or type, absolute path) of the nodes or the relationships."""
        entries = self.plan.nodes if kind == "nodes" else self.plan.relationships
        return [(name, os.path.join(self.export_dir, file)) for name, file in entries]


class Invalid(Exception):
    def __init__(self, check: str, generation: int | None = None):
        super().__init__(check)
        self.check = check
        self.generation = generation


def path(slot_dir: str) -> str:
    return os.path.join(slot_dir, FILE_NAME)


def signature(slot_dir: str) -> tuple | None:
    """A cheap fingerprint of the file; a rename gives a new inode, so a replaced file is seen."""
    try:
        info = os.stat(path(slot_dir))
    except OSError:
        return None
    return (info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size)


def read(slot_dir: str) -> dict | None:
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


def _sha256(file: str) -> str:
    digest = hashlib.sha256()
    with open(file, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def check_export(folder: str, manifest_sha256: str, plan: ExportPlan, generation: int) -> None:
    """export/ holds exactly the files of the export plan and its manifest; the manifest's
    SHA-256 equals the assignment's; every file's SHA-256 equals the manifest's."""
    manifest = os.path.join(folder, MANIFEST)
    try:
        with open(manifest, "rb") as handle:
            raw = handle.read(MAX_MANIFEST_BYTES + 1)
    except OSError:
        raise Invalid("export_manifest", generation) from None
    if len(raw) > MAX_MANIFEST_BYTES or hashlib.sha256(raw).hexdigest() != manifest_sha256:
        raise Invalid("export_manifest_sha256", generation)
    try:
        listed = {f["name"]: f["sha256"] for f in json.loads(raw)["files"]}
    except (ValueError, KeyError, TypeError):
        raise Invalid("export_manifest", generation) from None
    present = {n for n in os.listdir(folder) if n != MANIFEST}
    if set(listed) != plan.files or present != plan.files:
        raise Invalid("export_files", generation)
    for name, digest in listed.items():
        if not isinstance(digest, str) or _sha256(os.path.join(folder, name)) != digest:
            raise Invalid("export_file_sha256", generation)


def validate(document: dict, *, slot_no: int, region: str, slot_dir: str, plans: dict,
             allow_absent_export: bool = False) -> Assignment:
    """The checks of section 5, in order. Raises Invalid naming the failed check."""
    generation = generation_of(document)
    if generation is None:
        raise Invalid("generation")
    if document.get("version") != 2 or isinstance(document.get("version"), bool):
        raise Invalid("version", generation)
    if document.get("engine") != "neo4j":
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
    tp = document.get("time_pair")
    if not isinstance(tp, dict) or not isinstance(tp.get("as_of"), str) or not _DATE.fullmatch(tp["as_of"]) \
            or not isinstance(tp.get("known_at"), str) or not _TIME.fullmatch(tp["known_at"]):
        raise Invalid("time_pair", generation)
    export = document.get("export")
    if not isinstance(export, dict) or export.get("folder", "export") != "export" \
            or not isinstance(export.get("manifest_sha256"), str) or not _SHA.fullmatch(export["manifest_sha256"]):
        raise Invalid("export", generation)
    neo4j = document.get("neo4j")
    password = neo4j.get("password") if isinstance(neo4j, dict) else None
    if not isinstance(password, str) or not _PASSWORD.fullmatch(password):
        raise Invalid("neo4j_password", generation)
    assigned_at = document.get("assigned_at")
    if not isinstance(assigned_at, str) or not _TIME.fullmatch(assigned_at):
        raise Invalid("assigned_at", generation)
    if document["region"] != region:
        raise Invalid("region", generation)
    plan = plans.get(document["projection"])
    if plan is None:
        raise Invalid("export_plan", generation)
    folder = os.path.join(slot_dir, "export")
    if allow_absent_export and not os.path.lexists(folder):
        folder = None
    elif not os.path.isdir(folder):
        raise Invalid("export_files", generation)
    else:
        check_export(folder, export["manifest_sha256"], plan, generation)
    return Assignment(generation=generation, state="assigned", build_id=build_id,
                      projection=document["projection"], contract=document["contract"],
                      wall_scope=document["wall_scope"], region=document["region"], as_of=tp["as_of"],
                      known_at=tp["known_at"], export_dir=folder, manifest_sha256=export["manifest_sha256"],
                      plan=plan, password=password)
