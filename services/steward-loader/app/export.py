"""One steward copy: the record's steward views read as this loader's role, written as
neo4j-admin import files with the load stamp (drawing 07, steward route).

What is read: every view of schema stw this role may SELECT (information_schema lists only
those: steward_ro does not see stw.rejected_record), in one REPEATABLE READ, READ ONLY
transaction, so the copy is one consistent moment of the record. The rows are what row-level
security lets the role see (steward_ro: walls = '{}' only; steward_allwalls: every row).

The copy's shape (the steward lens of the Ontop route, as a graph):
    stw.<class>          a node file per view, label = the class (stw.sector_node -> SectorNode),
                          node id = id, every column a property but row_id and retracted
    stw.rel_<name>       a relationship file, type = NAME (stw.rel_issued_by -> ISSUED_BY),
                          from src_id to dst_id, the properties src and dst = the ends' ids (the
                          result rule of steward-query reads them), and every other column
    stw.rejected_record  a node file, label RejectedRecord, node id = rej:<reject_id> (allwalls)
    the load stamp       one :LoadStamp node: role = current_user of this session (the role
                          row-level security really applied), load_id, loaded_at
A relationship whose end is not in the copy is left out (counted in the stamp): nothing of a
row the role does not see reaches the copy. Files are sorted by id (one import thread makes two
loads of the same rows the same store).

Types: text as text; integers :long; double precision :double; boolean :boolean; date :date;
timestamp with time zone :datetime; timestamp :localdatetime; text[] :string[] (";" between
elements; an element holding ";" fails the load); numeric as its exact decimal text; json and
everything else as text.
"""

from __future__ import annotations

import csv
import datetime
import decimal
import hashlib
import json
import os
import re
import shutil

STAMP_VERSION = 1
SKIPPED_COLUMNS = {"row_id", "retracted"}
_VIEW = re.compile(r"^[a-z][a-z0-9_]{0,62}$")


class LoadFailed(Exception):
    def __init__(self, rule: str):
        super().__init__(rule)
        self.rule = rule


def pascal(name: str) -> str:
    return "".join(part[:1].upper() + part[1:] for part in name.split("_") if part)


def column_type(data_type: str, udt_name: str) -> str:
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


def cell_text(value, kind: str) -> str:
    if value is None:
        return ""
    if kind == ":string[]":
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


def views(db) -> list[str]:
    rows = db.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'stw' "
                      "ORDER BY table_name").fetchall()
    names = [row[0] for row in rows]
    for name in names:
        if not _VIEW.fullmatch(name):
            raise LoadFailed("view_name")
    return names


def columns_of(db, view: str) -> list[tuple[str, str]]:
    rows = db.execute("SELECT column_name, data_type, udt_name FROM information_schema.columns "
                      "WHERE table_schema = 'stw' AND table_name = %s ORDER BY ordinal_position", (view,)).fetchall()
    return [(name, column_type(data_type, udt)) for name, data_type, udt in rows if name not in SKIPPED_COLUMNS]


def _safe_name(name: str) -> str:
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", name):
        raise LoadFailed("column_name")
    return name


def _stream(db, sql: str, batch: int = 2000):
    with db.cursor(name="steward_export") as cursor:
        cursor.itersize = batch
        cursor.execute(sql)
        yield from cursor


class Writer:
    """The files of one copy in <target>/loads/<load_id>/; stamp.json written last."""

    def __init__(self, folder: str):
        self.folder = folder
        self.sums: dict[str, str] = {}

    def write(self, name: str, header: list[str], rows) -> int:
        path = os.path.join(self.folder, name)
        digest, count = hashlib.sha256(), 0
        with open(path, "w", encoding="utf-8", newline="") as handle:
            class Tee:
                def write(self_inner, text):
                    digest.update(text.encode("utf-8"))
                    return handle.write(text)

            out = csv.writer(Tee(), lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
            out.writerow(header)
            for row in rows:
                out.writerow(row)
                count += 1
        self.sums[name] = digest.hexdigest()
        return count


def make_copy(db, load_root: str, *, target: str, cell: str, trigger: str, clock=None) -> dict:
    """Read the record and write one complete copy for instance `target`. Returns the stamp."""
    # The connection is REPEATABLE READ and READ ONLY (run.connect): one snapshot for every view.
    with db.transaction():
        role, started = db.execute("SELECT current_user, now()").fetchone()
        loaded_at = (started if clock is None else clock).astimezone(datetime.timezone.utc)
        # sortable: the second, then the microseconds (a newer copy always sorts after)
        load_id = f"ld_{loaded_at:%Y%m%dT%H%M%SZ}_{loaded_at.microsecond:08x}"
        folder = os.path.join(load_root, target, "loads", load_id)
        os.makedirs(folder, exist_ok=False)
        try:
            stamp = _write_copy(db, folder, role=role, load_id=load_id, loaded_at=loaded_at, target=target,
                                cell=cell, trigger=trigger)
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
    return stamp


def _write_copy(db, folder: str, *, role: str, load_id: str, loaded_at: datetime.datetime, target: str, cell: str,
                trigger: str) -> dict:
    writer = Writer(folder)
    nodes: dict[str, dict] = {}
    rels: dict[str, dict] = {}
    ids: set[str] = set()
    relation_views = []
    for view in views(db):
        cols = columns_of(db, view)
        names = [name for name, _ in cols]
        if view.startswith("rel_") and {"src_id", "dst_id"} <= set(names):
            relation_views.append((view, cols))
            continue
        if view == "rejected_record":
            id_column, label, prefix = "reject_id", "RejectedRecord", "rej:"
        elif "id" in names:
            id_column, label, prefix = "id", pascal(view), ""
        else:
            continue
        others = [(n, t) for n, t in cols if n != id_column]
        header = ["id:ID"] + [f"{_safe_name(n)}{t}" for n, t in others]
        if view == "rejected_record":
            header = ["id:ID", "reject_id"] + header[1:]
        select = ", ".join(f'"{_safe_name(n)}"' for n in [id_column] + [n for n, _ in others])

        def node_rows(view=view, select=select, others=others, prefix=prefix, id_column=id_column):
            for row in _stream(db, f'SELECT {select} FROM stw."{view}" ORDER BY "{id_column}"'):
                node_id = prefix + str(row[0])
                if node_id in ids:
                    raise LoadFailed("duplicate_id")
                ids.add(node_id)
                values = [cell_text(v, t) for v, (_, t) in zip(row[1:], others)]
                yield [node_id] + ([str(row[0])] if view == "rejected_record" else []) + values

        name = f"n_{view}.csv"
        nodes[label] = {"file": name, "rows": writer.write(name, header, node_rows())}
    dropped = 0
    for view, cols in relation_views:
        others = [(n, t) for n, t in cols if n not in ("src_id", "dst_id")]
        if any(n in ("src", "dst") for n, _ in others):
            raise LoadFailed("column_name")
        header = [":START_ID", ":END_ID", "src", "dst"] + [f"{_safe_name(n)}{t}" for n, t in others]
        select = ", ".join(f'"{_safe_name(n)}"' for n in ["src_id", "dst_id"] + [n for n, _ in others])
        counter = {"dropped": 0}

        def rel_rows(view=view, select=select, others=others, counter=counter):
            for row in _stream(db, f'SELECT {select} FROM stw."{view}" ORDER BY "src_id", "dst_id"'):
                src, dst = str(row[0]), str(row[1])
                if src not in ids or dst not in ids:
                    counter["dropped"] += 1
                    continue
                yield [src, dst, src, dst] + [cell_text(v, t) for v, (_, t) in zip(row[2:], others)]

        name = f"e_{view[4:]}.csv"
        rels[view[4:].upper()] = {"file": name, "rows": writer.write(name, header, rel_rows())}
        dropped += counter["dropped"]
    stamp_at = loaded_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    nodes["LoadStamp"] = {"file": "n_loadstamp.csv", "rows": writer.write(
        "n_loadstamp.csv", ["id:ID", "role", "load_id", "loaded_at:datetime"],
        [[f"load-stamp:{load_id}", role, load_id, stamp_at]])}
    stamp = {
        "version": STAMP_VERSION, "load_id": load_id, "role": role, "loaded_at": stamp_at, "cell": cell,
        "target": target, "trigger": trigger, "nodes": nodes, "relationships": rels,
        "node_count": sum(e["rows"] for e in nodes.values()),
        "relationship_count": sum(e["rows"] for e in rels.values()),
        "dropped_relationships": dropped, "sha256": writer.sums,
    }
    path = os.path.join(folder, "stamp.json")
    with open(path + ".tmp", "w", encoding="utf-8") as handle:
        json.dump(stamp, handle, sort_keys=True)
    os.replace(path + ".tmp", path)
    return stamp
