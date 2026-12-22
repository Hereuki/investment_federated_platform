"""Filling a compiled template and comparing a result with a test entry.

tokens.md, 8.11 and 8.12 name these routines ifp_common.templates.fill,
ifp_common.decimals.fixed and ifp_common.questions.matches; the library does not have them
yet, so the builder keeps its own copy here (README, "Not built in the demo branch").
Rules: generated-layout.md, 4.5 and 7.5.
"""

import datetime
import decimal
import re

ID_BASE = "https://ifp.example/id/"
_SAFE_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,120}$")
_SLOT = re.compile(r"\{\{([A-Za-z_][A-Za-z0-9_]*)\}\}")


def fixed(value, scale: int) -> str:
    """The written form of a decimal: exactly `scale` decimals, half up, no "-0"."""
    if isinstance(value, float):
        raise TypeError("a decimal never passes through a float")
    number = decimal.Decimal(str(value))
    quantum = decimal.Decimal(1).scaleb(-scale)
    text = format(number.quantize(quantum, rounding=decimal.ROUND_HALF_UP), "f")
    if decimal.Decimal(text) == 0 and text.startswith("-"):
        text = text[1:]
    return text


def _string_literal(value: str) -> str:
    if not isinstance(value, str) or not _SAFE_ID.fullmatch(value):
        raise ValueError("a platform value is an identifier")
    return '"' + value + '"'


def _encode(parameter: dict, value) -> str:
    encoder = parameter.get("encoder")
    if encoder == "entity":
        if not isinstance(value, str) or not _SAFE_ID.fullmatch(value):
            raise ValueError(f"parameter {parameter['name']} is not an id")
        return f"<{ID_BASE}{parameter['class']}/{value}>"
    if encoder == "decimal":
        return '"' + str(decimal.Decimal(str(value))) + '"^^<http://www.w3.org/2001/XMLSchema#decimal>'
    if encoder == "integer":
        return '"' + str(int(value)) + '"^^<http://www.w3.org/2001/XMLSchema#integer>'
    if encoder == "date":
        return '"' + datetime.date.fromisoformat(str(value)).isoformat() + '"^^<http://www.w3.org/2001/XMLSchema#date>'
    return _string_literal(str(value))


def fill(template: dict, parameters: dict, platform_values: dict) -> str:
    """The query text of one compiled template. Values are typed literals, never pasted text."""
    by_name = {p["name"]: p for p in template.get("parameters", [])}
    encoded: dict[str, str] = {}
    for name in template.get("platform_slots", []):
        encoded[name] = _string_literal(platform_values[name])
    for name, parameter in by_name.items():
        if name in parameters and parameters[name] is not None:
            encoded[name] = _encode(parameter, parameters[name])
        elif parameter.get("required"):
            raise ValueError(f"parameter {name} is required")

    def put(match: re.Match) -> str:
        name = match.group(1)
        if name not in encoded:
            raise ValueError(f"slot {name} has no value")
        return encoded[name]

    return _SLOT.sub(put, template["sparql"])


def fill_cell(value, cell: str):
    if isinstance(value, str):
        return value.replace("{cell}", cell.lower()).replace("{CELL}", cell.upper())
    if isinstance(value, list):
        return [fill_cell(v, cell) for v in value]
    if isinstance(value, dict):
        return {k: fill_cell(v, cell) for k, v in value.items()}
    return value


def holds_here(entry: dict, cell: str, scope_slug: str) -> bool:
    cells = entry.get("cells")
    if cells is not None and cell not in cells:
        return False
    return scope_slug in (entry.get("scopes") or []) and entry.get("time", "latest") == "latest"


def _moment(text: str):
    return datetime.datetime.fromisoformat(str(text).replace("Z", "+00:00"))


def _same(kind: str, expected, binding: dict | None) -> bool:
    if binding is None:
        return expected is None
    got = binding.get("value")
    try:
        if kind == "entity":
            return got.rsplit("/", 1)[-1] == str(expected)
        if kind == "decimal":
            return decimal.Decimal(str(got)) == decimal.Decimal(str(expected))
        if kind == "integer":
            return int(got) == int(expected)
        if kind == "boolean":
            return str(got).lower() == str(expected).lower()
        if kind == "dateTime":
            return _moment(got) == _moment(expected)
    except (ArithmeticError, ValueError, TypeError):
        return False
    return str(got) == str(expected)


_PROVENANCE = {"data_product": ("_prov_source", "string"), "valid_from": ("_prov_valid_from", "date"),
               "valid_to": ("_prov_valid_to", "date"), "known_at": ("_prov_known_at", "dateTime")}


def matches(entry: dict, rows: list[dict], template: dict, raw: str) -> list[str]:
    """Failures as short codes without any value; empty means "pass"."""
    expect = entry["expect"]
    columns = {c["name"]: c for c in template["result"]["columns"]}
    failures: list[str] = []
    for number, fact in enumerate(expect.get("facts") or [], start=1):
        def row_ok(row: dict) -> bool:
            for name, value in (fact.get("values") or {}).items():
                column = columns.get(name)
                if column is None or not _same(column["type"], value, row.get(column["var"])):
                    return False
            for name, text in (fact.get("contains") or {}).items():
                column = columns.get(name)
                if column is None or str(text) not in str((row.get(column["var"]) or {}).get("value", "")):
                    return False
            for key, value in (fact.get("provenance") or {}).items():
                var, kind = _PROVENANCE[key]
                if not _same(kind, value, row.get(var)):
                    return False
            return True
        if not any(row_ok(row) for row in rows):
            failures.append(f"fact {number}: no row")
    if "fact_count" in expect and len(rows) != int(expect["fact_count"]):
        failures.append("fact_count")
    for number, marker in enumerate(expect.get("must_not_contain") or [], start=1):
        if marker in raw:
            failures.append(f"must_not_contain {number}")
    return failures
