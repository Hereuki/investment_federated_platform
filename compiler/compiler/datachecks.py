"""A reference runner of the compiled data checks (generated-layout.md, 7.7).

Ingestion has its own runner; this one is what the compiler's tests use to show that the checks
it writes catch what the shapes forbid (CMP-18). Values arrive as in a landing file: JSON.
"""

from __future__ import annotations

import datetime
import decimal
import re

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MOMENT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")


def _decimal(value) -> decimal.Decimal | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return decimal.Decimal(value)
    if isinstance(value, str) and re.match(r"^-?\d+(\.\d+)?$", value):
        return decimal.Decimal(value)
    return None


def datatype_ok(datatype: str, value) -> bool:
    kind = datatype.split(":", 1)[-1]
    if kind == "string":
        return isinstance(value, str)
    if kind == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == "decimal":
        return _decimal(value) is not None  # a JSON number only when whole (2.4)
    if kind == "boolean":
        return isinstance(value, bool)
    if kind == "date":
        if not isinstance(value, str) or not DATE_RE.match(value):
            return False
        try:
            datetime.date.fromisoformat(value)
        except ValueError:
            return False
        return True
    if kind == "dateTime":
        return isinstance(value, str) and bool(MOMENT_RE.match(value))
    return False


def _passes(check: dict, row: dict, started: datetime.datetime) -> bool:
    kind = check["kind"]
    column = check.get("column")
    value = row.get(column) if column else None
    if kind == "required":
        return column in row and value is not None
    if value is None and kind != "unique":
        return True  # an absent value is the business of "required"
    if kind == "datatype":
        return datatype_ok(check["datatype"], value)
    if kind == "scale":
        number = _decimal(value)
        return number is None or max(0, -number.as_tuple().exponent) <= int(check["scale"])
    if kind == "pattern":
        return isinstance(value, str) and re.search(check["pattern"], value) is not None
    if kind == "range":
        number = _decimal(value)
        if number is None:
            return False
        return (check.get("min") is None or number >= decimal.Decimal(str(check["min"]))) and \
               (check.get("max") is None or number <= decimal.Decimal(str(check["max"])))
    if kind == "in":
        return value in check["values"]
    if kind == "not_future":
        if isinstance(value, str) and DATE_RE.match(value):
            return datetime.date.fromisoformat(value) <= started.date()
        if isinstance(value, str) and MOMENT_RE.match(value):
            return datetime.datetime.fromisoformat(value.replace("Z", "+00:00")) <= started
        return False
    raise ValueError(f"unknown check kind {kind}")


def run(checks: dict, obj: str, rows: list[dict], started: datetime.datetime | None = None) -> dict:
    """{line number (1-based): [failed check ids]} for one object's rows, plus the score.

    "reject" checks send a row to the quarantine; "score" checks only lower the quality score.
    """
    started = started or datetime.datetime.now(datetime.timezone.utc)
    mine = [c for c in checks["checks"] if c["object"] == obj]
    failed: dict[int, list[str]] = {}
    seen_keys: dict[tuple, int] = {}
    scored = 0
    for number, row in enumerate(rows, 1):
        reasons = []
        for check in mine:
            if check["kind"] == "unique":
                key = tuple(row.get(c) for c in check["columns"])
                if key in seen_keys:
                    reasons.append(check["id"])
                else:
                    seen_keys[key] = number
            elif not _passes(check, row, started):
                reasons.append(check["id"])
        rejecting = [r for r in reasons if next(c for c in mine if c["id"] == r)["severity"] == "reject"]
        if reasons:
            failed[number] = sorted(reasons)
        if not any(next(c for c in mine if c["id"] == r)["severity"] == "score" for r in reasons) and not rejecting:
            scored += 1
    accepted = len(rows) - sum(1 for reasons in failed.values()
                               if any(next(c for c in mine if c["id"] == r)["severity"] == "reject" for r in reasons))
    return {"failed": failed, "accepted": accepted, "score_passed": scored}
