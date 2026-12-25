"""The two files the builder writes (tokens.md, 6; api/projection-builder.md, 6).

    SLOTS_DIR/slot-<nn>/assignment.json    what a slot serves; read by its supervisor
    BUILD_CREDS_DIR/<build_id>.json        the reader's credentials; read by the query API

Each is written as <name>.tmp in the same folder, flushed to disk, made mode 0440 and renamed,
so a reader sees the old file or the whole new one, never a part. The process runs as uid
10001, so the files belong to 10001. The supervisor acts only when `generation` grows.
"""

from __future__ import annotations

import datetime
import json
import os
import pathlib

from ifp_common import clock

MODE = 0o440


def slot_folder(slots_dir: str, slot_no: int) -> pathlib.Path:
    return pathlib.Path(slots_dir) / f"slot-{int(slot_no):02d}"


def write_atomic(path: pathlib.Path, document: dict) -> None:
    temporary = path.with_name(path.name + ".tmp")
    try:
        temporary.unlink()  # left over from a stop in the middle of a write
    except FileNotFoundError:
        pass
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(document, sort_keys=True))
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass
        raise
    os.chmod(temporary, MODE)
    os.replace(temporary, path)


def write_text_atomic(path: pathlib.Path, text: str) -> None:
    """As write_atomic, for a text file (the import arguments of a Neo4j slot)."""
    temporary = path.with_name(path.name + ".tmp")
    try:
        temporary.unlink()
    except FileNotFoundError:
        pass
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    os.chmod(temporary, MODE)
    os.replace(temporary, path)


def db_block(settings, build_id: str, password: str) -> dict:
    return {"host": settings.serving_db_host, "port": int(settings.serving_db_port), "name": settings.serving_db_name,
            "schema": build_id, "user": "r_" + build_id[2:], "password": password}


def write_credentials(settings, build_id: str, slot_no: int | None, password: str,
                      graph_slot_no: int | None = None) -> pathlib.Path:
    """The reader's credentials. A build of the Neo4j pool only (after its agent's switch) has
    no Ontop slot: slot_no is null and graph_slot_no names its Neo4j slot (drawing 07)."""
    path = pathlib.Path(settings.build_creds_dir) / f"{build_id}.json"
    document = {"version": 1, "build_id": build_id, "slot_no": None if slot_no is None else int(slot_no),
                "db": db_block(settings, build_id, password)}
    if graph_slot_no is not None:
        document["graph_slot_no"] = int(graph_slot_no)
    write_atomic(path, document)
    return path


def read_credentials(settings, build_id: str) -> dict | None:
    path = pathlib.Path(settings.build_creds_dir) / f"{build_id}.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None


def remove_credentials(settings, build_id: str) -> bool:
    path = pathlib.Path(settings.build_creds_dir) / f"{build_id}.json"
    try:
        path.unlink()
        return True
    except FileNotFoundError:
        return False


def credential_files(settings) -> list[str]:
    """The build ids that have a credential file."""
    folder = pathlib.Path(settings.build_creds_dir)
    if not folder.is_dir():
        return []
    return sorted(p.stem for p in folder.glob("b_*.json"))


def assignment(settings, *, slot_no: int, generation: int, build_id: str, projection: str, contract: str,
               wall_scope: str, region: str, password: str, now: datetime.datetime | None = None) -> dict:
    return {
        "version": 1, "generation": int(generation), "slot_no": int(slot_no), "state": "assigned",
        "build_id": build_id, "projection": projection, "contract": contract, "wall_scope": wall_scope,
        "region": region, "mapping": contract, "db": db_block(settings, build_id, password),
        "assigned_at": clock.ts(now or clock.now()),
    }


def write_assignment(settings, document: dict) -> pathlib.Path:
    path = slot_folder(settings.slots_dir, document["slot_no"]) / "assignment.json"
    write_atomic(path, document)
    return path


def write_idle(settings, slot_no: int, generation: int) -> pathlib.Path:
    path = slot_folder(settings.slots_dir, slot_no) / "assignment.json"
    write_atomic(path, {"version": 1, "generation": int(generation), "slot_no": int(slot_no), "state": "idle"})
    return path


def read_assignment(settings, slot_no: int) -> dict | None:
    path = slot_folder(settings.slots_dir, slot_no) / "assignment.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None
