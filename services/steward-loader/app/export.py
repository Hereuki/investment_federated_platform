"""One steward copy: the record's steward views read as this loader's role, written as
neo4j-admin import files with the load stamp (api/jobs.md section 7; generated-layout.md 7.3,
"The steward export").

What a copy holds is said by the compiler's export plan, generated/graph/steward.export.json
(from branch 43/46: the view, label or type, file name, order, the CSV header of every column and
the decimal scales). Until that file is in the image (integration/phase-h), derive_plan() builds
the same structure from the views this role may read, with one difference: without the label map
there are no decimal scales, so a numeric column stays its exact decimal text (expected to fail
until integration: "decimals as scaled integers", STL-01).

Rows: what row-level security lets the role see (steward_ro: walls = '{}' only; steward_allwalls:
every row, and stw.rejected_record as :RejectedRecord, allwalls only), all in one REPEATABLE READ,
READ ONLY transaction. A relationship whose end is not in the copy is left out and counted.
"""

from __future__ import annotations

import csv
import datetime
import decimal
import json
import os
import re

STAMP_VERSION = 1
PLAN_FILE = "/app/generated/graph/steward.export.json"
SKIPPED_COLUMNS = {"row_id", "retracted"}
_NAME = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
_HEADER = re.compile(r"^(?:[A-Za-z][A-Za-z0-9_]{0,62}(?::[a-z]+(?:\[\])?)?|:START_ID|:END_ID|id:ID)$")
_FILE = re.compile(r"^(?:nodes_[A-Z][A-Za-z0-9]{0,62}|rels_[A-Z][A-Z0-9_]{0,62})\.csv$")


class LoadFailed(Exception):
    def __init__(self, rule: str):
        super().__init__(rule)
        self.rule = rule


class RoleMismatch(Exception):
    """current_user is not STEWARD_COPY_ROLE: a wiring fault; nothing is written (exit 2)."""


def pascal(name: str) -> str:
    return "".join(part[:1].upper() + part[1:] for part in name.split("_") if part)


def camel(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(part[:1].upper() + part[1:] for part in rest)


def type_suffix(data_type: str, udt_name: str) -> str:
    """The neo4j-admin header type of a PostgreSQL column ('' = string)."""
    if data_type in ("integer", "bigint", "smallint"):
        return ":long"
    if data_type in ("double precision", "real"):
        return ":double"
    if data_type == "boolean":
        return ":boolean"
    if data_type == "date":
        return ":date"
    if data_type == "timestamp with time zone":
        return ":datetime"
    if data_type == "timestamp without time zone":
        return ":localdatetime"
    if data_type == "ARRAY" and udt_name in ("_text", "_varchar"):
        return ":string[]"
    return ""


# ------------------------------------------------------------------ the plan


def load_plan(path: str = PLAN_FILE) -> dict | None:
    try:
        with open(path, encoding="utf-8") as handle:
            plan = json.load(handle)
    except FileNotFoundError:
        return None
    check_plan(plan)
    return plan


def check_plan(plan: dict) -> None:
    """Every name that reaches SQL or a file name is checked here."""
    if not isinstance(plan, dict) or plan.get("version") != 1:
        raise LoadFailed("plan_version")
    for group in ("nodes", "relationships", "allwalls_only"):
        for entry in plan.get(group) or []:
            view = str(entry.get("view", ""))
            if not view.startswith("stw.") or not _NAME.fullmatch(view[4:]) or not _FILE.fullmatch(str(entry.get("file"))):
                raise LoadFailed("plan_entry")
            for column in entry.get("columns") or []:
                if not _NAME.fullmatch(str(column.get("column"))) or not _HEADER.fullmatch(str(column.get("header"))):
                    raise LoadFailed("plan_column")
            for name in entry.get("order_by") or []:
                if not _NAME.fullmatch(str(name)):
                    raise LoadFailed("plan_order")


def visible_views(db) -> list[str]:
    rows = db.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'stw' "
                      "ORDER BY table_name").fetchall()
    names = [row[0] for row in rows]
    for name in names:
        if not _NAME.fullmatch(name):
            raise LoadFailed("view_name")
    return names


def columns_of(db, view: str) -> list[tuple[str, str]]:
    rows = db.execute("SELECT column_name, data_type, udt_name FROM information_schema.columns "
                      "WHERE table_schema = 'stw' AND table_name = %s ORDER BY ordinal_position", (view,)).fetchall()
    for name, _, _ in rows:
        if not _NAME.fullmatch(name):
            raise LoadFailed("column_name")
    return [(name, type_suffix(data_type, udt)) for name, data_type, udt in rows if name not in SKIPPED_COLUMNS]


def derive_plan(db) -> dict:
    """The export plan's structure, from the views this role may read (no decimal scales)."""
    plan = {"version": 1, "nodes": [], "relationships": [], "allwalls_only": [], "derived": True}
    for view in visible_views(db):
        cols = columns_of(db, view)
        names = [n for n, _ in cols]
        if view == "rejected_record":
            columns = [{"column": "reject_id", "header": "id:ID", "prefix": "rejected:"}] + [
                {"column": n, "header": camel(n) + t} for n, t in cols if n != "reject_id"]
            plan["allwalls_only"].append({"view": "stw.rejected_record", "label": "RejectedRecord",
                                          "file": "nodes_RejectedRecord.csv", "order_by": ["reject_id"],
                                          "columns": columns})
        elif view.startswith("rel_") and {"src_id", "dst_id"} <= set(names):
            rtype = view[4:].upper()
            columns = [{"column": "src_id", "header": ":START_ID"}, {"column": "dst_id", "header": ":END_ID"}] + [
                {"column": n, "header": camel(n) + t} for n, t in cols if n not in ("src_id", "dst_id")]
            plan["relationships"].append({"view": f"stw.{view}", "type": rtype, "file": f"rels_{rtype}.csv",
                                          "order_by": ["src_id", "dst_id"], "columns": columns})
        elif "id" in names:
            label = pascal(view)
            columns = [{"column": "id", "header": "id:ID"}] + [
                {"column": n, "header": camel(n) + t} for n, t in cols if n != "id"]
            plan["nodes"].append({"view": f"stw.{view}", "label": label, "file": f"nodes_{label}.csv",
                                  "order_by": ["id"], "columns": columns})
    check_plan(plan)
    return plan


# ------------------------------------------------------------------ values


def cell_text(value, header: str, scale: int | None = None) -> str:
    if value is None:
        return ""
    if scale is not None:
        scaled = decimal.Decimal(value).scaleb(scale)
        if scaled != scaled.to_integral_value():
            raise LoadFailed("decimal_scale")
        return str(int(scaled))
    if header.endswith(":string[]"):
        items = [str(item) for item in value if item is not None]
        if any(";" in item for item in items):
            raise LoadFailed("array_delimiter_in_value")
        return ";".join(items)
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (datetime.datetime, datetime.date)):
        return value.isoformat()
    if isinstance(value, decimal.Decimal):
        return format(value, "f")
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True, ensure_ascii=False)
    return str(value)


def _stream(db, sql: str, batch: int = 2000):
    with db.cursor(name="steward_export") as cursor:
        cursor.itersize = batch
        cursor.execute(sql)
        yield from cursor


def _write_csv(path: str, header: list[str], rows) -> int:
    count = 0
    with open(path, "w", encoding="utf-8", newline="") as handle:
        out = csv.writer(handle, lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
        out.writerow(header)
        for row in rows:
            out.writerow(row)
            count += 1
    os.chmod(path, 0o440)
    return count


# ------------------------------------------------------------------ the source stamp and the copy


def ts_z(value: datetime.datetime | None) -> str | None:
    if value is None:
        return None
    return value.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def source_stamp(db, plan: dict) -> tuple[str | None, str | None]:
    """(the largest recorded_at, the batch_id of that row) over every view of the plan."""
    best: tuple[datetime.datetime, str] | None = None
    for group in ("nodes", "relationships", "allwalls_only"):
        for entry in plan.get(group) or []:
            view = entry["view"][4:]
            column = "rejected_at" if view == "rejected_record" else "recorded_at"
            row = db.execute(f'SELECT "{column}", "batch_id" FROM stw."{view}" '
                             f'ORDER BY "{column}" DESC NULLS LAST LIMIT 1').fetchone()
            if row and row[0] is not None and (best is None or row[0] > best[0]):
                best = (row[0], row[1])
    return (ts_z(best[0]), best[1]) if best else (None, None)


def read_identity(db) -> tuple[str, datetime.datetime]:
    role, started = db.execute("SELECT current_user, now()").fetchone()
    return role, started.astimezone(datetime.timezone.utc)


def write_copy(db, folder: str, plan: dict, *, role: str, loaded_at: datetime.datetime, batch: str | None,
               recorded_up_to: str | None) -> dict:
    """The files of one copy into `folder` (copy.tmp/); stamp.json last. Returns the stamp."""
    os.makedirs(folder)
    row_counts: dict[str, int] = {}
    ids: set[str] = set()
    entries = list(plan.get("nodes") or [])
    if role == "steward_allwalls":
        entries += list(plan.get("allwalls_only") or [])
    for entry in entries:
        columns = entry["columns"]
        select = ", ".join(f'"{c["column"]}"' for c in columns)
        order = ", ".join(f'"{name}"' for name in entry["order_by"])
        prefix = next((c.get("prefix", "") for c in columns if c["header"] == "id:ID"), "")

        def rows(entry=entry, columns=columns, select=select, order=order, prefix=prefix):
            for raw in _stream(db, f'SELECT {select} FROM stw."{entry["view"][4:]}" ORDER BY {order}'):
                out = []
                for value, column in zip(raw, columns):
                    if column["header"] == "id:ID":
                        node_id = prefix + str(value)
                        if node_id in ids:
                            raise LoadFailed("duplicate_id")
                        ids.add(node_id)
                        out.append(node_id)
                    else:
                        out.append(cell_text(value, column["header"], column.get("scale")))
                yield out

        row_counts[entry["label"]] = _write_csv(os.path.join(folder, entry["file"]),
                                                [c["header"] for c in columns], rows())
    dropped = 0
    for entry in plan.get("relationships") or []:
        columns = entry["columns"]
        select = ", ".join(f'"{c["column"]}"' for c in columns)
        order = ", ".join(f'"{name}"' for name in entry["order_by"])
        counter = {"dropped": 0}

        def rels(entry=entry, columns=columns, select=select, order=order, counter=counter):
            for raw in _stream(db, f'SELECT {select} FROM stw."{entry["view"][4:]}" ORDER BY {order}'):
                values = dict(zip((c["header"] for c in columns), raw))
                if str(values.get(":START_ID")) not in ids or str(values.get(":END_ID")) not in ids:
                    counter["dropped"] += 1
                    continue
                yield [str(v) if c["header"] in (":START_ID", ":END_ID") else cell_text(v, c["header"], c.get("scale"))
                       for v, c in zip(raw, columns)]

        row_counts[entry["type"]] = _write_csv(os.path.join(folder, entry["file"]),
                                               [c["header"] for c in columns], rels())
        dropped += counter["dropped"]
    loaded = ts_z(loaded_at)
    _write_csv(os.path.join(folder, "nodes_LoadStamp.csv"),
               ["id:ID", "role", "loadedAt:datetime", "batch", "recordedUpTo:datetime"],
               [["load-stamp", role, loaded, batch or "", recorded_up_to or ""]])
    stamp = {"version": STAMP_VERSION, "role": role, "loaded_at": loaded, "batch": batch,
             "recorded_up_to": recorded_up_to, "row_counts": row_counts}
    path = os.path.join(folder, "stamp.json")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(stamp, handle, sort_keys=True)
    os.chmod(path, 0o440)
    return {**stamp, "_dropped_relationships": dropped}
