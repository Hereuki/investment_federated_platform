"""Publish to a Neo4j slot (drawing 07, from branch 44; api/projection-builder.md, sections 6a
and 7): the export, the membership record's ids, the slot's assignment file, and the publish
tests S1n to S8n through the slot supervisor.

After the lock the build's staging tables are read as the build's own reader r_<hex> and
written, sorted by id, into the slot's folder on <cell>-slots (tokens.md 6.1):

    SLOTS_DIR/neo4j-slot-<nn>/export/nodes_<Label>.csv      one file per n_ table
    SLOTS_DIR/neo4j-slot-<nn>/export/rels_<TYPE>.csv        one file per e_ table
    SLOTS_DIR/neo4j-slot-<nn>/export/nodes_Build.csv        the :Build node (build_identity)
    SLOTS_DIR/neo4j-slot-<nn>/export/_manifest.json         the files, each with its rows and SHA-256
    SLOTS_DIR/neo4j-slot-<nn>/assignment.json               version 2, engine neo4j

The tables, the files, the headers and the order come from the export plan
generated/builder/<projection>.export.json (generated-layout.md 7.6, written by the compiler in
branch 43). While that file is not in the image, the same plan is derived here from the build
plan with the naming of generated-layout.md 7.6 and data-model.md 3.5 (labels from the class,
types from the table, camelCase properties), so that this branch can be built and tested before
branch 43 is merged; a numeric column without a scale is then written as exact text and named
in the export manifest ("unscaled"), never rounded. d_, score, reach_, chunk and tick_slice are
never exported.

The export is written under export.tmp/ and renamed to export/ when complete; files 0440. A
scaled decimal outside the signed 64-bit range fails the build (decimal_out_of_range) before
export/ exists.
"""

from __future__ import annotations

import csv
import datetime
import decimal
import hashlib
import json
import os
import pathlib
import shutil

from ifp_common import clock

from app import files

ENGINE = "neo4j"
EXPORT_FOLDER = "export"
# The export manifest (api/neo4j-supervisor.md, section 5; tokens.md 6.1): written last into
# export.tmp/, {"files": [{"name": <CSV file>, "sha256": <64 hex>, ...}, ...], ...}. The slot
# supervisor reads `name` and `sha256` of each entry and the SHA-256 of the file's bytes.
MANIFEST_FILE = "_manifest.json"
ARRAY_DELIMITER = ";"
INT64_MIN, INT64_MAX = -(2 ** 63), 2 ** 63 - 1
NOT_EXPORTED_FIXED = ("chunk", "manifest", "score", "source_stamp", "tick_slice", "withheld_count")
TAGS = (("walls", "walls:string[]"), ("residency", "residency"), ("valid_from", "validFrom:date"),
        ("valid_to", "validTo:date"), ("known_at", "knownAt:datetime"), ("source", "source"))
TYPE_SUFFIX = {"text": "", "bigint": ":long", "integer": ":long", "boolean": ":boolean", "date": ":date",
               "timestamptz": ":datetime"}

# The platform templates of the publish tests (generated/templates/_platform/, compiled by
# branch 43; run by the supervisor of branch 42 by id only).
T_WALLS = "_platform/publish_walls"
T_RESIDENCY = "_platform/publish_residency"
T_COUNTS = "_platform/publish_counts"
T_BUILD_NODE = "_platform/build_node"
T_WRITE = "_platform/write_probe"
PLATFORM_TEMPLATES = (T_WALLS, T_RESIDENCY, T_COUNTS, T_BUILD_NODE, T_WRITE)
# S1n to S8n (api/projection-builder.md, section 7, "The Neo4j form"). They replace S7 and S8
# for the Neo4j slot; S1 to S6 on staging stay.
NEO4J_TESTS = ("S1n", "S2n", "S3n", "S4n", "S5n", "S6n", "S7n", "S8n")
RUN_TIMEOUT_SECONDS = 20


class DecimalOutOfRange(Exception):
    """A scaled decimal does not fit Neo4j's signed 64-bit INTEGER (data-model.md 3.5)."""


def slot_folder(settings, slot_no: int) -> pathlib.Path:
    return pathlib.Path(settings.slots_dir) / f"neo4j-slot-{int(slot_no):02d}"


def export_folder(settings, slot_no: int) -> pathlib.Path:
    return slot_folder(settings, slot_no) / EXPORT_FOLDER


def _camel(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(part[:1].upper() + part[1:] for part in rest)


def _column(column: dict) -> dict:
    """An export plan column of a property column of the build plan."""
    if column["type"] == "numeric":
        if column.get("scale") is not None:
            return {"column": column["name"], "header": f"{_camel(column['name'])}:long", "scale": int(column["scale"])}
        return {"column": column["name"], "header": _camel(column["name"]), "unscaled": True}
    return {"column": column["name"], "header": _camel(column["name"]) + TYPE_SUFFIX[column["type"]]}


def derive_export_plan(plan: dict) -> dict:
    """The export plan of generated-layout.md 7.6, derived from the build plan (until branch 43
    writes generated/builder/<projection>.export.json)."""
    tags = [{"column": c, "header": h} for c, h in TAGS]
    nodes = []
    for node in plan["nodes"]:
        label = node.get("label") or node["class"].split(":", 1)[1]
        nodes.append({"build_table": node["build_table"], "label": label, "file": f"nodes_{label}.csv",
                      "order_by": ["id"], "columns": [{"column": "id", "header": "id:ID"}]
                      + [_column(c) for c in node["columns"]] + tags})
    relationships = []
    for edge in plan["edges"]:
        kind = edge.get("type") or edge["build_table"][2:].upper()
        relationships.append({"build_table": edge["build_table"], "type": kind, "file": f"rels_{kind}.csv",
                              "order_by": ["src_id", "dst_id"],
                              "columns": [{"column": "src_id", "header": ":START_ID"},
                                          {"column": "dst_id", "header": ":END_ID"},
                                          {"column": "weight", "header": "weight:double"}]
                              + [_column(a) for a in edge.get("attributes", [])] + tags})
    not_exported = sorted(set(NOT_EXPORTED_FIXED) | {d["table"] for d in plan.get("derived_edges", [])}
                          | {c["table"] for c in plan.get("chains", [])})
    return {
        "projection": plan["projection"], "version": plan.get("version"), "derived": True,
        "nodes": nodes, "relationships": relationships,
        "build_node": {"build_table": "build_identity", "label": "Build", "file": "nodes_Build.csv",
                       "columns": [{"column": "build_id", "header": "buildId"},
                                   {"column": "projection", "header": "projection"},
                                   {"column": "wall_scope", "header": "wallScope"},
                                   {"column": "region", "header": "region"},
                                   {"column": "as_of", "header": "asOf:date"},
                                   {"column": "known_at", "header": "knownAt:datetime"}]},
        "not_exported": not_exported,
    }


def export_plan(plan: dict, root: str = "/app/generated") -> dict:
    """generated/builder/<projection>.export.json when the image holds it, else the derived plan."""
    path = os.path.join(root, "builder", f"{plan['projection']}.export.json")
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return derive_export_plan(plan)


def tables_of(export: dict) -> dict:
    """{build_table: [column names]} the export reads (n_ and e_ tables)."""
    out = {}
    for item in export["nodes"] + export["relationships"]:
        out[item["build_table"]] = [c["column"] for c in item["columns"]]
    return out


def cell(value, column: dict) -> str:
    """One CSV field. Empty means "no value" (the import ignores empty strings)."""
    if value is None:
        return ""
    header = column["header"]
    if header.endswith(":string[]"):
        for item in value:
            if ARRAY_DELIMITER in item:
                raise ValueError("a value holds the array delimiter")
        return ARRAY_DELIMITER.join(sorted(value))
    if "scale" in column:
        exact = decimal.Decimal(str(value)).scaleb(int(column["scale"]))
        if exact != exact.to_integral_value():
            raise ValueError("a decimal has more places than its scale")
        scaled = int(exact)
        if not INT64_MIN <= scaled <= INT64_MAX:
            raise DecimalOutOfRange(column["column"])
        return str(scaled)
    if header.endswith(":long"):
        number = int(value)
        if not INT64_MIN <= number <= INT64_MAX:
            raise DecimalOutOfRange(column["column"])
        return str(number)
    if header.endswith(":double"):
        return repr(float(value))
    if header.endswith(":boolean"):
        return "true" if value else "false"
    if header.endswith(":date"):
        return value.isoformat() if isinstance(value, datetime.date) else str(value)
    if header.endswith(":datetime"):
        if isinstance(value, datetime.datetime):
            return value.astimezone(datetime.timezone.utc).isoformat().replace("+00:00", "Z")
        return str(value)
    return str(value)


def _rows(item: dict, rows: list[dict]) -> list[list[str]]:
    order = item.get("order_by") or []
    ordered = sorted(rows, key=lambda r: tuple(r[k] for k in order)) if order else list(rows)
    return [[cell(row.get(c["column"]), c) for c in item["columns"]] for row in ordered]


def _write(path: pathlib.Path, header: list[str], rows: list[list[str]]) -> str:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)
        handle.flush()
        os.fsync(handle.fileno())
    os.chmod(path, files.MODE)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_export(settings, export: dict, slot_no: int, tables: dict, identity: dict) -> dict:
    """5n: write every file of the export into export.tmp/, then rename it export/. Every value
    is formatted before the first file is written, so a decimal out of range leaves nothing.
    Returns the export manifest with its own SHA-256 under "manifest_sha256"."""
    prepared = []
    for item, kind in [(n, "nodes") for n in export["nodes"]] + [(r, "relationships") for r in export["relationships"]]:
        prepared.append((item, kind, _rows(item, tables.get(item["build_table"], []))))
    build_item = export["build_node"]
    prepared.append((build_item, "nodes", _rows(build_item, [identity])))
    remove_export(settings, slot_no)
    temporary = slot_folder(settings, slot_no) / (EXPORT_FOLDER + ".tmp")
    shutil.rmtree(temporary, ignore_errors=True)
    temporary.mkdir(parents=True)
    listed = []
    for item, kind, rows in prepared:
        sha = _write(temporary / item["file"], [c["header"] for c in item["columns"]], rows)
        entry = {"name": item["file"], "kind": kind, "rows": len(rows), "sha256": sha}
        entry["label" if kind == "nodes" else "type"] = item.get("label") or item.get("type")
        listed.append(entry)
    manifest = {"version": 1, "build_id": identity["build_id"], "projection": export.get("projection"),
                "export_plan_version": export.get("version"), "derived_plan": bool(export.get("derived")),
                "files": listed,
                "unscaled": sorted(f"{i['build_table']}.{c['column']}" for i in export["nodes"] + export["relationships"]
                                   for c in i["columns"] if c.get("unscaled"))}
    text = json.dumps(manifest, sort_keys=True)
    files.write_text_atomic(temporary / MANIFEST_FILE, text)
    os.replace(temporary, export_folder(settings, slot_no))
    return {**manifest, "manifest_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()}


def remove_export(settings, slot_no: int) -> bool:
    """9n: delete export/ (and a half-written export.tmp/)."""
    found = False
    for name in (EXPORT_FOLDER, EXPORT_FOLDER + ".tmp"):
        folder = slot_folder(settings, slot_no) / name
        if folder.exists():
            shutil.rmtree(folder)
            found = True
    return found


def export_exists(settings, slot_no: int) -> bool:
    return any((slot_folder(settings, slot_no) / name).exists() for name in (EXPORT_FOLDER, EXPORT_FOLDER + ".tmp"))


def entity_ids(export: dict, tables: dict) -> list[str]:
    """6n: every id of every exported node file, sorted by code point, without duplicates."""
    out = set()
    for item in export["nodes"]:
        out.update(row["id"] for row in tables.get(item["build_table"], []))
    return sorted(out)


def membership_sha256(ids: list[str]) -> str:
    return hashlib.sha256("\n".join(ids).encode("utf-8")).hexdigest()


def assignment(*, slot_no: int, generation: int, build_id: str, projection: str, contract: str, wall_scope: str,
               region: str, time_pair: dict, manifest_sha256: str, password: str,
               now: datetime.datetime | None = None) -> dict:
    """7n: tokens.md 6.1. No db block: a Neo4j slot reads nothing from serving-db."""
    return {
        "version": 2, "engine": ENGINE, "generation": int(generation), "slot_no": int(slot_no), "state": "assigned",
        "build_id": build_id, "projection": projection, "contract": contract, "wall_scope": wall_scope,
        "region": region, "time_pair": time_pair,
        "export": {"folder": EXPORT_FOLDER, "manifest_sha256": manifest_sha256},
        "neo4j": {"password": password},
        "assigned_at": clock.ts(now or clock.now()),
    }


def write_assignment(settings, document: dict) -> pathlib.Path:
    path = slot_folder(settings, document["slot_no"]) / "assignment.json"
    files.write_atomic(path, document)
    return path


def write_idle(settings, slot_no: int, generation: int) -> pathlib.Path:
    path = slot_folder(settings, slot_no) / "assignment.json"
    files.write_atomic(path, {"version": 2, "engine": ENGINE, "generation": int(generation), "slot_no": int(slot_no),
                              "state": "idle"})
    return path


def read_assignment(settings, slot_no: int) -> dict | None:
    path = slot_folder(settings, slot_no) / "assignment.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None


def expected_counts(manifest: dict) -> dict:
    """{("label", name) or ("type", name): rows} the slot must hold: what was exported."""
    out: dict = {}
    for entry in manifest["files"]:
        key = ("label", entry["label"]) if entry["kind"] == "nodes" else ("type", entry["type"])
        out[key] = out.get(key, 0) + entry["rows"]
    return out


def found_counts(rows: list[dict]) -> dict:
    """The rows of _platform/publish_counts: each names a label or a type and a count (columns
    `label` or `type`, or `kind` + `name`; the count in `n` or `count`)."""
    out: dict = {}
    for row in rows:
        if row.get("label") is not None:
            key = ("label", row["label"])
        elif row.get("type") is not None:
            key = ("type", row["type"])
        else:
            kind = "label" if str(row.get("kind")) in ("label", "node", "nodes") else "type"
            key = (kind, row.get("name"))
        out[key] = row.get("n", row.get("count"))
    return out


def rows_of(body) -> list[dict]:
    """The rows of a /v1/run answer as dicts ({"columns": [...], "rows": [[...]]}, the
    supervisor's form; rows given as objects are taken as they are)."""
    if not isinstance(body, dict):
        return []
    rows = body.get("rows") or []
    columns = body.get("columns")
    if columns and rows and isinstance(rows[0], (list, tuple)):
        names = [c["name"] if isinstance(c, dict) else c for c in columns]
        return [dict(zip(names, row)) for row in rows]
    return [row for row in rows if isinstance(row, dict)]


def code_of(response) -> str | None:
    try:
        return response.json()["error"]["code"]
    except Exception:
        return None

