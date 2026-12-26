"""The test questions of the agents (tokens.md, 8.12; generated-layout.md, 4.5).

    holds_here(entry, "eu", "m001")          -> is this entry for this cell and scope?
    fill_cell(entry, "eu")                   -> the entry with {cell} and {CELL} filled
    matches(entry, rows, template)           -> [] when the result is what the entry expects

`matches` returns short failure codes ("fact 2: no row", "fact_count", "must_not_contain 1"),
never a value: the expected values are test data and stay with the caller (the builder's
publish tests and the query API's tests). Comparison by the column's type in the template:

| type | compared |
|---|---|
| entity | the id (the end of an address, when one is returned) |
| decimal | as numbers ("4.5" equals "4.50") |
| integer, boolean | by value |
| dateTime | as moments ("...Z" equals "...+00:00") |
| anything else | exact text |
"""

from __future__ import annotations

import datetime
import decimal
import json

PROVENANCE_VARS = {
    "data_product": "_prov_source",
    "valid_from": "_prov_valid_from",
    "valid_to": "_prov_valid_to",
    "known_at": "_prov_known_at",
}


def holds_here(entry: dict, cell: str, scope_slug: str) -> bool:
    """True when the cell is in the entry's `cells` and the slug in its `scopes`."""
    cells = entry.get("cells") or ["eu", "us"]
    return cell in cells and scope_slug in (entry.get("scopes") or [])


def fill_cell(value, cell: str):
    """`value` (an entry or any part of it) with {cell} and {CELL} replaced."""
    if isinstance(value, str):
        return value.replace("{cell}", cell.lower()).replace("{CELL}", cell.upper())
    if isinstance(value, list):
        return [fill_cell(item, cell) for item in value]
    if isinstance(value, dict):
        return {key: fill_cell(item, cell) for key, item in value.items()}
    return value


def _raw(binding) -> str | None:
    if binding is None:
        return None
    if isinstance(binding, dict):
        value = binding.get("value")
        return None if value is None else str(value)
    return str(binding)


def _entity_id(text: str) -> str:
    return text.rstrip("/").rsplit("/", 1)[-1]


def _moment(text: str) -> datetime.datetime | None:
    try:
        moment = datetime.datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.timezone.utc)
    return moment


def _number(text) -> decimal.Decimal | None:
    if isinstance(text, bool):
        return None
    try:
        return decimal.Decimal(str(text).strip())
    except decimal.InvalidOperation:
        return None


def _boolean(value) -> bool | None:
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    return {"true": True, "1": True, "false": False, "0": False}.get(text)


def same(kind: str, expected, binding) -> bool:
    """Does one returned binding equal one expected value under the rule of `kind`?"""
    got = _raw(binding)
    if got is None:
        return expected is None
    if expected is None:
        return False
    if kind == "entity":
        return _entity_id(got) == str(expected)
    if kind in ("decimal", "integer"):
        left, right = _number(got), _number(expected)
        return left is not None and right is not None and left == right
    if kind == "boolean":
        left, right = _boolean(got), _boolean(expected)
        return left is not None and left == right
    if kind == "dateTime":
        left, right = _moment(got), _moment(str(expected))
        return left is not None and right is not None and left == right
    return got == str(expected)


def _columns(template: dict) -> dict:
    return {column["name"]: column for column in template.get("result", {}).get("columns", [])}


def _row_holds(fact: dict, row: dict, columns: dict) -> bool:
    for name, expected in (fact.get("values") or {}).items():
        column = columns.get(name, {"var": name, "type": "string"})
        if not same(column.get("type", "string"), expected, row.get(column.get("var", name))):
            return False
    for name, text in (fact.get("contains") or {}).items():
        column = columns.get(name, {"var": name})
        got = _raw(row.get(column.get("var", name)))
        if got is None or str(text) not in got:
            return False
    for name, expected in (fact.get("provenance") or {}).items():
        var = PROVENANCE_VARS.get(name)
        if var is None:
            return False
        kind = "dateTime" if name == "known_at" else "string"
        if not same(kind, expected, row.get(var)):
            return False
    return True


def matches(entry: dict, rows: list[dict], template: dict) -> list[str]:
    """What of the entry's expectation the result does not hold; [] means "pass".

    `entry` is one entry of the test form with {cell} and {CELL} filled; `rows` the result rows
    (variable -> a plain value, or a binding {"type", "value"}); `template` the compiled template.
    """
    expect = entry.get("expect") or {}
    columns = _columns(template)
    failures: list[str] = []
    for number, fact in enumerate(expect.get("facts") or [], start=1):
        if not any(_row_holds(fact, row, columns) for row in rows):
            failures.append(f"fact {number}: no row")
    if "fact_count" in expect and expect["fact_count"] is not None and len(rows) != expect["fact_count"]:
        failures.append("fact_count")
    raw = json.dumps(rows, ensure_ascii=False, sort_keys=True)
    for number, marker in enumerate(expect.get("must_not_contain") or [], start=1):
        if marker and marker in raw:
            failures.append(f"must_not_contain {number}")
    return failures
