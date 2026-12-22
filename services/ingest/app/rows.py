"""The row pipeline of EP1 without the database (api/ingest.md, A9, stages 1 to 6).

Each function returns the value it computed, or raises Reject with the reason code and the id
of the failed check or rule.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from decimal import Decimal, InvalidOperation

_PLACEHOLDER = re.compile(r"\{(\w+)\}")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")
_DECIMAL = re.compile(r"^-?\d+(\.\d+)?$")
_INTEGER = re.compile(r"^-?\d+$")


class Reject(Exception):
    def __init__(self, code: str, detail: str | None = None):
        super().__init__(code)
        self.code = code
        self.detail = detail


def parse_line(text: str) -> dict:
    try:
        value = json.loads(text)
    except ValueError:
        raise Reject("shape_violation", "json") from None
    if not isinstance(value, dict):
        raise Reject("shape_violation", "json")
    return value


def expand(template, row: dict) -> str | None:
    """'HLD-{holding_id}' with the row's values; None when a named column is empty."""
    if template is None:
        return None
    out = []
    for i, part in enumerate(_PLACEHOLDER.split(template)):
        if i % 2:
            value = row.get(part)
            if value is None or value == "":
                return None
            out.append(str(value))
        else:
            out.append(part)
    return "".join(out)


def wall_tag(rule: dict, row: dict, cell_walls: dict) -> list:
    """Stage 2. cell_walls: {wall id: kind} of this cell. There is no default."""
    kind = rule["kind"]
    if kind == "none":
        return []
    if kind == "constant":
        walls = sorted(set(rule["walls"]))
        if not walls:
            raise Reject("missing_wall_tag", "walls.constant")
        if any(w not in cell_walls for w in walls):
            raise Reject("unknown_wall", "walls.constant")
        return walls
    value = row.get(rule["column"])
    if kind == "column":
        if value is None or value == "":
            raise Reject("missing_wall_tag", f"walls.{rule['column']}")
        if not isinstance(value, str) or cell_walls.get(value) != rule["wall_key"]:
            raise Reject("unknown_wall", f"walls.{rule['column']}")
        return [value]
    if kind == "rows":
        if not isinstance(value, list):
            raise Reject("missing_wall_tag", f"walls.{rule['column']}")
        if any(not isinstance(w, str) or w not in cell_walls for w in value):
            raise Reject("unknown_wall", f"walls.{rule['column']}")
        return sorted(set(value))
    raise Reject("missing_wall_tag", "walls.rule")


def residency_tag(rule: dict, row: dict, region: str) -> str:
    """Stage 3."""
    if rule["kind"] == "global":
        return "GLOBAL"
    if rule["kind"] == "cell":
        return region
    value = row.get(rule["column"])
    if value not in ("GLOBAL", region):
        raise Reject("wrong_residency", f"residency.{rule['column']}")
    return value


def _is_date(value) -> bool:
    if not isinstance(value, str) or not _DATE.fullmatch(value):
        return False
    try:
        dt.date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _timestamp(value) -> dt.datetime | None:
    if not isinstance(value, str) or not _TIMESTAMP.fullmatch(value):
        return None
    try:
        return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _decimal(value) -> Decimal | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, str) and _DECIMAL.fullmatch(value):
        return Decimal(value)
    return None


def _datatype_ok(datatype: str, value) -> bool:
    name = datatype.split(":")[-1]
    if name == "string":
        return isinstance(value, str)
    if name == "integer":
        return (isinstance(value, int) and not isinstance(value, bool)) or (
            isinstance(value, str) and bool(_INTEGER.fullmatch(value)))
    if name == "decimal":
        return _decimal(value) is not None
    if name == "boolean":
        return isinstance(value, bool)
    if name == "date":
        return _is_date(value)
    if name == "dateTime":
        return _timestamp(value) is not None
    return False


def check_passes(check: dict, row: dict, started: dt.datetime, seen: set) -> bool:
    """One check of generated/checks/<product>.checks.json on one row. `seen`: the keys of the
    `unique` check accepted so far in this file (updated by the caller)."""
    kind = check["kind"]
    if kind == "unique":
        return tuple(row.get(c) for c in check["columns"]) not in seen
    value = row.get(check["column"])
    if kind == "required":
        return value is not None and value != ""
    if value is None or value == "":
        return True  # an empty optional value passes every other check
    if kind == "datatype":
        return _datatype_ok(check["datatype"], value)
    if kind == "scale":
        number = _decimal(value)
        return number is None or max(0, -number.as_tuple().exponent) <= int(check["scale"])
    if kind == "pattern":
        return isinstance(value, str) and re.search(check["pattern"], value) is not None
    if kind == "range":
        number = _decimal(value)
        if number is None:
            return True  # the datatype check speaks for it
        try:
            if "min" in check and number < Decimal(check["min"]):
                return False
            if "max" in check and number > Decimal(check["max"]):
                return False
        except InvalidOperation:
            return False
        return True
    if kind == "in":
        return str(value) in check["values"]
    if kind == "not_future":
        if _is_date(value):
            return dt.date.fromisoformat(value) <= started.date()
        stamp = _timestamp(value)
        return stamp is None or stamp <= started
    return False


def time_tags(time: dict, row: dict, records_availability: bool, started: dt.datetime,
              now: dt.datetime) -> tuple:
    """Stage 5: (valid_from, valid_to, known_at)."""
    valid_from = row.get(time["valid_from"])
    if not _is_date(valid_from):
        stamp = _timestamp(valid_from)
        if stamp is None:
            raise Reject("bad_time", "time.valid_from")
        valid_from = stamp.date().isoformat()
    valid_to = row.get(time["valid_to"]) if time.get("valid_to") else None
    if valid_to in ("", None):
        valid_to = None
    elif not _is_date(valid_to) or valid_to <= valid_from:
        raise Reject("bad_time", "time.valid_to")
    if records_availability and time.get("known_at"):
        known_at = _timestamp(row.get(time["known_at"]))
        if known_at is None or known_at > now:
            raise Reject("bad_time", "time.known_at")
    else:
        known_at = started
    return valid_from, valid_to, known_at


def series_ts(value) -> dt.datetime:
    if _is_date(value):
        return dt.datetime.fromisoformat(value + "T00:00:00+00:00")
    stamp = _timestamp(value)
    if stamp is None:
        raise Reject("bad_time", "series.ts")
    return stamp
