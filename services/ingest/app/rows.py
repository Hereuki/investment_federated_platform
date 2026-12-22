"""The row pipeline of one landing file (docs/contracts/api/ingest.md, A9).

Pure Python: what it needs from the database comes through a Lookup (which ids exist, which
rows with a given key exist), fetched once per chunk of lines. The loader (store.py) inserts
what this module accepts and quarantines what it refuses.

Stages, in order; the first failure decides the reason:

    1 parse     one JSON object                                   shape_violation (json)
    2 walls     the plan's wall rule; no default                  missing_wall_tag, unknown_wall
    3 residency the plan's residency rule                         wrong_residency
    4 shape     every "reject" check of the object                shape_violation (the check id)
    5 time      valid_from a date, valid_to later, known_at <= now bad_time
    6 resolve   every must_exist end exists                       unresolved_entity (the table)
    7 duplicate same key: same content skipped, other refused     conflicting_duplicate (the table)
"""

from __future__ import annotations

import copy
import datetime
import decimal
import json
import re
from dataclasses import dataclass, field
from typing import Protocol

from app.generated import Plan, template_columns

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MOMENT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")
_NUMBER = re.compile(r"^-?\d+(\.\d+)?$")

REASONS = ("missing_wall_tag", "unknown_wall", "wrong_residency", "shape_violation", "unresolved_entity",
           "weaker_wall_rule", "bad_time", "conflicting_duplicate")
TAGS = ("walls", "residency", "valid_from", "valid_to", "known_at", "source", "batch_id", "retracted")
SERIES_TAGS = ("walls", "residency", "known_at", "source", "batch_id")


# ---------------------------------------------------------------- values


def decimal_of(value) -> decimal.Decimal | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return decimal.Decimal(value)
    if isinstance(value, str) and _NUMBER.match(value):
        return decimal.Decimal(value)
    return None


def date_of(value) -> datetime.date | None:
    if not isinstance(value, str) or not DATE_RE.match(value):
        return None
    try:
        return datetime.date.fromisoformat(value)
    except ValueError:
        return None


def moment_of(value) -> datetime.datetime | None:
    if not isinstance(value, str) or not MOMENT_RE.match(value):
        return None
    try:
        return datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def convert(sql_type: str, value):
    """A landing value as the Python value of its column type. ValueError if it does not fit."""
    if value is None:
        return None
    if sql_type in ("numeric",):
        number = value if isinstance(value, decimal.Decimal) else decimal_of(value)
        if number is None and isinstance(value, float):
            number = decimal.Decimal(str(value))
        if number is None:
            raise ValueError("not a number")
        return number
    if sql_type in ("integer", "bigint", "smallint"):
        if isinstance(value, bool):
            raise ValueError("not a whole number")
        if isinstance(value, int):
            return value
        if isinstance(value, str) and re.fullmatch(r"-?\d+", value):
            return int(value)
        raise ValueError("not a whole number")
    if sql_type == "boolean":
        if isinstance(value, bool):
            return value
        raise ValueError("not true or false")
    if sql_type == "date":
        if isinstance(value, datetime.date) and not isinstance(value, datetime.datetime):
            return value
        day = date_of(value)
        if day is None:
            raise ValueError("not a date")
        return day
    if sql_type == "timestamp with time zone":
        if isinstance(value, datetime.datetime):
            return value
        moment = moment_of(value)
        if moment is None:
            day = date_of(value)
            if day is None:
                raise ValueError("not a timestamp")
            moment = datetime.datetime(day.year, day.month, day.day, tzinfo=datetime.timezone.utc)
        return moment
    if sql_type == "ARRAY":
        if isinstance(value, list):
            return value
        raise ValueError("not a list")
    if isinstance(value, (dict, list)):
        raise ValueError("not text")
    if isinstance(value, bool):
        raise ValueError("not text")
    return str(value)


def same(a, b) -> bool:
    """Two column values are the same content (numbers compared as numbers)."""
    if isinstance(a, decimal.Decimal) or isinstance(b, decimal.Decimal):
        da = a if isinstance(a, decimal.Decimal) else decimal_of(a) if not isinstance(a, float) else decimal.Decimal(str(a))
        db = b if isinstance(b, decimal.Decimal) else decimal_of(b) if not isinstance(b, float) else decimal.Decimal(str(b))
        return da is not None and db is not None and da == db
    if isinstance(a, datetime.datetime) and isinstance(b, datetime.datetime):
        return a == b
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return list(a) == list(b)
    return a == b


def render(template: str, row: dict) -> str | None:
    """"EOD-{instrument_id}" with the row's values. None when a value is missing or empty."""
    out = template
    for name in template_columns(template):
        value = row.get(name)
        if value is None or value == "" or isinstance(value, (dict, list, bool)):
            return None
        out = out.replace("{" + name + "}", str(value))
    return out


# ---------------------------------------------------------------- checks (generated-layout.md 7.7)


def passes(check: dict, row: dict, started: datetime.datetime) -> bool:
    """One check that is not "unique" (that one needs the other rows of the file)."""
    kind = check["kind"]
    column = check.get("column")
    value = row.get(column) if column else None
    if kind == "required":
        return column in row and value is not None
    if value is None:
        return True  # an absent value is the business of "required"
    if kind == "datatype":
        return datatype_ok(check["datatype"], value)
    if kind == "scale":
        number = decimal_of(value)
        return number is None or max(0, -number.as_tuple().exponent) <= int(check["scale"])
    if kind == "pattern":
        return isinstance(value, str) and re.search(check["pattern"], value) is not None
    if kind == "range":
        number = decimal_of(value)
        if number is None:
            return False
        low, high = check.get("min"), check.get("max")
        return (low is None or number >= decimal.Decimal(str(low))) and (high is None or number <= decimal.Decimal(str(high)))
    if kind == "in":
        return value in check["values"]
    if kind == "not_future":
        day = date_of(value)
        if day is not None:
            return day <= started.date()
        moment = moment_of(value)
        return moment is not None and moment <= started
    raise ValueError(f"unknown check kind {kind}")


def datatype_ok(datatype: str, value) -> bool:
    kind = datatype.split(":", 1)[-1]
    if kind == "string":
        return isinstance(value, str)
    if kind == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == "decimal":
        return decimal_of(value) is not None  # a JSON number only when whole (2.4)
    if kind == "boolean":
        return isinstance(value, bool)
    if kind == "date":
        return date_of(value) is not None
    if kind == "dateTime":
        return moment_of(value) is not None
    return False


# ---------------------------------------------------------------- results


@dataclass
class Write:
    table: str
    values: dict  # every column to insert, typed
    key_columns: tuple
    resolve: list = field(default_factory=list)  # [(table, id)] ends that must exist

    @property
    def key(self) -> tuple:
        return tuple(self.values[c] for c in self.key_columns)

    @property
    def content_columns(self) -> tuple:
        return tuple(sorted(c for c in self.values if c not in self.key_columns and c != "batch_id"))

    def content(self) -> dict:
        return {c: self.values[c] for c in self.content_columns}

    @property
    def own_id(self) -> str | None:
        return self.values.get("id") if self.key_columns[0] == "id" else None


@dataclass
class Outcome:
    line: int
    status: str  # accepted | rejected | duplicate
    payload: object = None
    reason: str | None = None
    detail: str | None = None
    writes: list = field(default_factory=list)
    known_at: datetime.datetime | None = None
    score_ok: bool = True


@dataclass
class Draft:
    line: int
    row: dict
    writes: list
    known_at: datetime.datetime
    score_ok: bool


class Lookup(Protocol):
    def known_ids(self, table: str, ids: set) -> set: ...  # ids present (any version, not retracted)
    def existing(self, table: str, key_columns: tuple, content_columns: tuple, keys: list) -> dict: ...


@dataclass
class ChunkState:
    """What the lines of one chunk accepted so far (the database does not hold it yet)."""

    ids: dict = field(default_factory=dict)  # table -> set of ids
    rows: dict = field(default_factory=dict)  # table -> {key: content}


class FilePipeline:
    """The pipeline of one landing file of one object of one product."""

    def __init__(self, plan: Plan, obj_name: str, checks: list, *, cell: str, region: str, walls: dict,
                 batch_id: str, started: datetime.datetime, now: datetime.datetime, columns: dict,
                 class_of_table: dict, wall_stage: bool = True):
        self.plan = plan
        self.obj_name = obj_name
        self.obj = plan.objects[obj_name]
        self.cell, self.region = cell, region
        self.walls = walls  # registered walls of this cell: id -> kind
        self.batch_id = batch_id
        self.started, self.now = started, now
        self.columns = columns  # table -> {column: sql type}
        self.class_of_table = class_of_table
        self.wall_stage = wall_stage  # False only through the test hook (ING-10)
        mine = [check for check in checks if check["object"] == obj_name]
        self.reject_checks = [c for c in mine if c["severity"] == "reject"]
        self.score_checks = [c for c in mine if c["severity"] == "score"]
        self.target_table = self.obj["writes"][0]["table"]
        self.unique_seen: dict[str, set] = {c["id"]: set() for c in mine if c["kind"] == "unique"}

    # ------------------------------------------------------------ stages 1 to 5 and the writes

    def first_stages(self, line: int, raw: bytes) -> Draft | Outcome:
        text = raw.decode("utf-8", errors="replace").rstrip("\r")
        try:
            row = json.loads(text)
        except ValueError:
            row = None
        if not isinstance(row, dict):
            return Outcome(line, "rejected", text, "shape_violation", "json")

        def refuse(reason: str, detail: str | None) -> Outcome:
            return Outcome(line, "rejected", row, reason, detail)

        walls = self._walls(row)
        if isinstance(walls, Outcome):
            walls.line, walls.payload = line, row
            return walls
        residency = self._residency(row)
        if residency is None:
            return refuse("wrong_residency", self.plan.residency.get("column") or self.plan.residency["kind"])
        for check in self.reject_checks:
            if check["kind"] == "unique":
                continue
            if not passes(check, row, self.started):
                return refuse("shape_violation", check["id"])
        for check in self.reject_checks:
            if check["kind"] == "unique":
                key = tuple(json.dumps(row.get(c), sort_keys=True) for c in check["columns"])
                if key in self.unique_seen[check["id"]]:
                    return refuse("shape_violation", check["id"])
        for check in self.reject_checks:
            if check["kind"] == "unique":
                self.unique_seen[check["id"]].add(tuple(json.dumps(row.get(c), sort_keys=True) for c in check["columns"]))

        time = self.obj["time"]
        valid_from = date_of(row.get(time["valid_from"]))
        if valid_from is None:
            return refuse("bad_time", "valid_from")
        valid_to = None
        if time.get("valid_to"):
            raw_to = row.get(time["valid_to"])
            if raw_to is not None:
                valid_to = date_of(raw_to)
                if valid_to is None or valid_to <= valid_from:
                    return refuse("bad_time", "valid_to")
        if self.plan.records_availability and time.get("known_at"):
            known_at = moment_of(row.get(time["known_at"]))
            if known_at is None or known_at > self.now:
                return refuse("bad_time", "known_at")
        else:
            known_at = self.started

        writes = self._writes(row, walls, residency, valid_from, valid_to, known_at)
        if isinstance(writes, Outcome):
            writes.line, writes.payload = line, row
            return writes
        score_ok = all(passes(c, row, self.started) for c in self.score_checks if c["kind"] != "unique")
        return Draft(line, row, writes, known_at, score_ok)

    def _walls(self, row: dict):
        rule = self.plan.walls
        kind = rule["kind"]
        if kind == "none":
            return []
        if kind == "constant":
            walls = sorted(set(rule["walls"]))
            if self.wall_stage and any(w not in self.walls for w in walls):
                return Outcome(0, "rejected", None, "unknown_wall", "constant")
            return walls
        value = row.get(rule["column"])
        if kind == "column":
            if value is None or value == "":
                return Outcome(0, "rejected", None, "missing_wall_tag", rule["column"])
            if not isinstance(value, str):
                return Outcome(0, "rejected", None, "unknown_wall", rule["column"])
            if self.wall_stage and self.walls.get(value) != rule["wall_key"]:
                return Outcome(0, "rejected", None, "unknown_wall", rule["column"])
            return [value]
        # rows: the set the producer computed; [] is "behind no wall", a missing value is no value
        if value is None or not isinstance(value, list):
            return Outcome(0, "rejected", None, "missing_wall_tag", rule["column"])
        if not all(isinstance(w, str) and w for w in value):
            return Outcome(0, "rejected", None, "unknown_wall", rule["column"])
        if self.wall_stage and any(w not in self.walls for w in value):
            return Outcome(0, "rejected", None, "unknown_wall", rule["column"])
        return sorted(set(value))

    def _residency(self, row: dict) -> str | None:
        rule = self.plan.residency
        if rule["kind"] == "global":
            return "GLOBAL"
        if rule["kind"] == "cell":
            return self.region
        value = row.get(rule["column"])
        return value if value in ("GLOBAL", self.region) else None

    def _typed(self, table: str, values: dict) -> dict:
        types = self.columns.get(table)
        if types is None:
            raise KeyError(table)
        out = {}
        for column, value in values.items():
            if column not in types:
                raise KeyError(f"{table}.{column}")
            out[column] = convert(types[column], value)
        return out

    def _writes(self, row, walls, residency, valid_from, valid_to, known_at):
        writes = []
        for spec in self.obj["writes"]:
            table = spec["table"]
            when = spec.get("when")
            if when and row.get(when.get("column")) != when.get("equals"):
                continue
            columns = {column: row.get(source) for column, source in (spec.get("columns") or {}).items()}
            if table.startswith("ts."):
                subject = spec["subject"]
                subject_id = render(subject["id"], row)
                series_id = render(spec["series_id"], row)
                if subject_id is None or series_id is None:
                    return Outcome(0, "rejected", None, "shape_violation", f"series:{table}")
                values = {"series_id": series_id, "subject_class": self.class_of_table.get(subject["table"], ""),
                          "subject_id": subject_id, "kind": spec["kind"], "ts": row.get(spec["ts"]),
                          "value": row.get(spec["value"]),
                          "unit": render(spec["unit"], row) if spec.get("unit") else None,
                          "walls": walls, "residency": residency, "known_at": known_at,
                          "source": self.plan.product, "batch_id": self.batch_id}
                keys = ("series_id", "ts", "known_at")
                resolve = [(subject["resolve"]["table"], subject_id)] if subject.get("resolve") else []
            else:
                tags = {"walls": walls, "residency": residency, "valid_from": valid_from, "valid_to": valid_to,
                        "known_at": known_at, "source": self.plan.product, "batch_id": self.batch_id,
                        "retracted": False}
                if "id" in spec:
                    entity = render(spec["id"], row)
                    if entity is None:
                        return Outcome(0, "rejected", None, "shape_violation", f"id:{table}")
                    values = {"id": entity, **columns, **tags}
                    keys = ("id", "valid_from", "known_at")
                    resolve = []
                else:
                    src, dst = render(spec["src_id"], row), render(spec["dst_id"], row)
                    if src is None or dst is None:
                        continue  # an empty end writes no link; not an error (generated-layout.md 3.3)
                    values = {"src_id": src, "dst_id": dst, **columns, **tags}
                    keys = ("src_id", "dst_id", "valid_from", "known_at")
                    resolve = []
                    if spec.get("src_resolve"):
                        resolve.append((spec["src_resolve"]["table"], src))
                    if spec.get("resolve"):
                        resolve.append((spec["resolve"]["table"], dst))
            try:
                typed = self._typed(table, values)
            except ValueError:
                return Outcome(0, "rejected", None, "shape_violation", f"type:{table}")
            writes.append(Write(table, typed, keys, resolve))
        return writes

    # ------------------------------------------------------------ stages 6 and 7

    @staticmethod
    def wants(drafts: list) -> tuple[dict, dict]:
        """What a chunk needs from the database: ids per table, (key columns, content columns,
        keys) per table."""
        ids: dict[str, set] = {}
        keys: dict[str, tuple] = {}
        for draft in drafts:
            for write in draft.writes:
                for table, entity in write.resolve:
                    ids.setdefault(table, set()).add(entity)
                entry = keys.setdefault(write.table, (write.key_columns, write.content_columns, []))
                entry[2].append(write.key)
        return ids, keys

    @staticmethod
    def prefetch(lookup: Lookup, drafts: list) -> tuple[dict, dict]:
        ids, keys = FilePipeline.wants(drafts)
        known = {table: lookup.known_ids(table, wanted) for table, wanted in ids.items()}
        rows = {table: lookup.existing(table, key_columns, content_columns, list(dict.fromkeys(wanted)))
                for table, (key_columns, content_columns, wanted) in keys.items()}
        return known, rows

    def last_stages(self, draft: Draft, known: dict, existing: dict, state: ChunkState) -> Outcome:
        own: dict[str, set] = {}
        for write in draft.writes:
            if write.own_id is not None:
                own.setdefault(write.table, set()).add(write.own_id)
        for write in draft.writes:
            for table, entity in write.resolve:
                if (entity in known.get(table, ()) or entity in state.ids.get(table, ())
                        or entity in own.get(table, ())):
                    continue
                return Outcome(draft.line, "rejected", draft.row, "unresolved_entity", table)
        kept = []
        for write in draft.writes:
            before = state.rows.get(write.table, {}).get(write.key)
            if before is None:
                before = existing.get(write.table, {}).get(write.key)
            if before is None:
                kept.append(write)
                continue
            content = write.content()
            if all(same(content[c], before.get(c)) for c in content):
                continue  # the same row again: nothing to write
            return Outcome(draft.line, "rejected", draft.row, "conflicting_duplicate", write.table)
        if not kept:
            return Outcome(draft.line, "duplicate", draft.row)
        for write in kept:
            if write.own_id is not None:
                state.ids.setdefault(write.table, set()).add(write.own_id)
            state.rows.setdefault(write.table, {})[write.key] = write.content()
        return Outcome(draft.line, "accepted", draft.row, writes=kept, known_at=draft.known_at, score_ok=draft.score_ok)

    def snapshot(self) -> dict:
        return copy.deepcopy(self.unique_seen)

    def restore(self, saved: dict) -> None:
        self.unique_seen = copy.deepcopy(saved)


def split_lines(data: bytes) -> list[bytes]:
    """The lines of a landing file; a last line without LF counts, the empty piece after a
    final LF does not."""
    if not data:
        return []
    pieces = data.split(b"\n")
    if pieces and pieces[-1] == b"":
        pieces.pop()
    return pieces
