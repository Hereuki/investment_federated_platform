"""The slot's assignment file (tokens.md, section 6; api/ontop-supervisor.md, section 5).

read() never raises and never returns the password outside the Assignment object;
Assignment.public() is what may be shown or logged.
"""

from __future__ import annotations

import dataclasses
import json
import os
import re

FILE_NAME = "assignment.json"
GENERATED_DIR = "/opt/ifp/generated/ontop"

_BUILD_ID = re.compile(r"^b_([0-9a-f]{32})$")
# Values that go into the probe query and into file names: no quote, no space, no slash.
_WORD = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_PASSWORD = re.compile(r"^[A-Za-z0-9_-]{16,128}$")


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
        return {"generation": self.generation, "state": self.state, "build_id": self.build_id,
                "projection": self.projection, "wall_scope": self.wall_scope, "region": self.region}


class Invalid(Exception):
    """The file exists but cannot be used. `generation` is known when the file said it."""

    def __init__(self, reason: str, generation: int | None = None):
        super().__init__(reason)
        self.reason = reason
        self.generation = generation


def signature(slot_dir: str) -> tuple | None:
    """A cheap fingerprint of the file, to act only when it changed. None: no file."""
    try:
        st = os.stat(os.path.join(slot_dir, FILE_NAME))
    except OSError:
        return None
    return (st.st_ino, st.st_mtime_ns, st.st_size)


def read(slot_dir: str) -> dict | None:
    """The parsed file, or None if there is none. Raises Invalid if it is not JSON."""
    try:
        with open(os.path.join(slot_dir, FILE_NAME), "rb") as handle:
            raw = handle.read(65536)
    except FileNotFoundError:
        return None
    except OSError:
        raise Invalid("unreadable") from None
    try:
        document = json.loads(raw)
    except ValueError:
        raise Invalid("not_json") from None
    if not isinstance(document, dict):
        raise Invalid("not_an_object")
    return document


def validate(document: dict, *, slot_no: int, region: str, db_host: str, db_port: int, db_name: str,
             generated_dir: str = GENERATED_DIR) -> Assignment:
    """The checks of section 5. Raises Invalid with the generation when it is readable."""
    generation = document.get("generation")
    if not isinstance(generation, int) or isinstance(generation, bool) or generation < 0:
        raise Invalid("generation")
    if document.get("version") != 1:
        raise Invalid("version", generation)
    if document.get("slot_no") != slot_no or isinstance(document.get("slot_no"), bool):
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
    for name in ("projection", "contract", "wall_scope", "mapping", "region"):
        if not isinstance(document.get(name), str) or not _WORD.fullmatch(document[name]):
            raise Invalid(name, generation)
    if not isinstance(document.get("assigned_at"), str):
        raise Invalid("assigned_at", generation)
    if document["region"] != region:
        raise Invalid("region", generation)
    db = document.get("db")
    if not isinstance(db, dict):
        raise Invalid("db", generation)
    if db.get("host") != db_host or db.get("port") != db_port or db.get("name") != db_name:
        raise Invalid("db_address", generation)
    if db.get("schema") != build_id or db.get("user") != "r_" + match.group(1):
        raise Invalid("db_role", generation)
    if not isinstance(db.get("password"), str) or not _PASSWORD.fullmatch(db["password"]):
        raise Invalid("db_password", generation)
    if not os.path.isdir(os.path.join(generated_dir, document["mapping"])):
        raise Invalid("mapping", generation)
    return Assignment(
        generation=generation, state="assigned", build_id=build_id,
        projection=document["projection"], contract=document["contract"],
        wall_scope=document["wall_scope"], region=document["region"], mapping=document["mapping"],
        db_host=db_host, db_port=db_port, db_name=db_name, db_schema=build_id,
        db_user=db["user"], db_password=db["password"],
    )
