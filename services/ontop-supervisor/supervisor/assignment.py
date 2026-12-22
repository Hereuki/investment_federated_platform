"""The slot's assignment file (tokens.md, section 6; api/ontop-supervisor.md, section 5).

The builder writes `assignment.json.tmp` and renames it to `assignment.json`. Only the final name
is ever read, so a half-written file is never seen (ONT-07).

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
GENERATED_DIR = "/opt/ifp/generated/ontop"
MAX_FILE_BYTES = 65536

_BUILD_ID = re.compile(r"^b_([0-9a-f]{32})$")
# Values that go into the probe query, a file name or the properties file: no quote, no space,
# no slash, no line break.
_WORD = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_MAPPING = re.compile(r"^[a-z][a-z0-9-]{0,62}$")
# The builder makes 32 random bytes as base64url (43 characters); ctl.lock_build wants 20 or more.
_PASSWORD = re.compile(r"^[A-Za-z0-9_-]{20,128}$")
_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")


@dataclasses.dataclass(frozen=True)
class Assignment:
    generation: int
    state: str                      # "assigned" or "idle"
    build_id: str | None = None
    projection: str | None = None
    contract: str | None = None
    wall_scope: str | None = None
    region: str | None = None
    mapping: str | None = None
    db_host: str | None = None
    db_port: int | None = None
    db_name: str | None = None
    db_schema: str | None = None
    db_user: str | None = None
    db_password: str | None = dataclasses.field(default=None, repr=False)

    def public(self) -> dict:
        """What may be logged or shown: no password, no data."""
        return {"generation": self.generation, "state": self.state, "build_id": self.build_id,
                "projection": self.projection, "wall_scope": self.wall_scope, "region": self.region,
                "mapping": self.mapping}


class Invalid(Exception):
    """The file exists but cannot be used. `generation` is set when the file said it."""

    def __init__(self, check: str, generation: int | None = None):
        super().__init__(check)
        self.check = check
        self.generation = generation


def path(slot_dir: str) -> str:
    return os.path.join(slot_dir, FILE_NAME)


def signature(slot_dir: str) -> tuple | None:
    """A cheap fingerprint of the file (inode, change time, size): the file is read again only
    when it changed. None: no file. A rename gives a new inode, so a replaced file is seen."""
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


def validate(document: dict, *, slot_no: int, region: str, db_host: str, db_port: int, db_name: str,
             generated_dir: str = GENERATED_DIR) -> Assignment:
    """The checks of section 5, in its order. Raises Invalid naming the failed check."""
    generation = generation_of(document)
    if generation is None:
        raise Invalid("generation")
    if document.get("version") != 1 or isinstance(document.get("version"), bool):
        raise Invalid("version", generation)
    number = document.get("slot_no")
    if isinstance(number, bool) or number != slot_no:
        raise Invalid("slot_no", generation)
    state = document.get("state")
    if state == "idle":
        return Assignment(generation=generation, state="idle")
    if state != "assigned":
        raise Invalid("state", generation)

    build_id = document.get("build_id")
    match = _BUILD_ID.fullmatch(build_id) if isinstance(build_id, str) else None
    if match is None:
        raise Invalid("build_id", generation)
    for name in ("projection", "contract", "wall_scope", "region"):
        if not isinstance(document.get(name), str) or not _WORD.fullmatch(document[name]):
            raise Invalid(name, generation)
    mapping = document.get("mapping")
    if not isinstance(mapping, str) or not _MAPPING.fullmatch(mapping):
        raise Invalid("mapping", generation)
    assigned_at = document.get("assigned_at")
    if not isinstance(assigned_at, str) or not _TIME.fullmatch(assigned_at):
        raise Invalid("assigned_at", generation)
    if document["region"] != region:
        raise Invalid("region", generation)
    db = document.get("db")
    if not isinstance(db, dict):
        raise Invalid("db", generation)
    if db.get("host") != db_host or isinstance(db.get("port"), bool) or db.get("port") != db_port \
            or db.get("name") != db_name:
        raise Invalid("db_address", generation)
    if db.get("schema") != build_id or db.get("user") != "r_" + match.group(1):
        raise Invalid("db_role", generation)
    password = db.get("password")
    if not isinstance(password, str) or not _PASSWORD.fullmatch(password):
        raise Invalid("db_password", generation)
    folder = os.path.join(generated_dir, mapping)
    if not (os.path.isfile(os.path.join(folder, "mapping.obda")) and os.path.isfile(os.path.join(folder, "ontology.ttl"))):
        raise Invalid("mapping", generation)
    return Assignment(
        generation=generation, state="assigned", build_id=build_id,
        projection=document["projection"], contract=document["contract"],
        wall_scope=document["wall_scope"], region=document["region"], mapping=mapping,
        db_host=db_host, db_port=db_port, db_name=db_name, db_schema=build_id,
        db_user=db["user"], db_password=password,
    )
