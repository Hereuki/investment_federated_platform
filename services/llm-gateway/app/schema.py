"""A small checker for the input schemas of the contracts' tools (generated/mcp/<contract>.tools.json).

    problem = check(parameters, tool.input_schema)     # None when the parameters fit

It knows exactly the keywords the compiler writes: type (one or a list), enum, pattern,
minLength, maxLength, minimum, maximum, anyOf, format (date, date-time), properties, required,
additionalProperties (false), and for the tool query_plan (branch 56b) items, minItems, maxItems. "description" and "default" are notes only. A keyword it does
not know makes the schema refuse everything: a check that cannot be made refuses.
"""

from __future__ import annotations

import datetime
import re

KNOWN = frozenset({"type", "enum", "pattern", "minLength", "maxLength", "minimum", "maximum", "anyOf", "format",
                   "properties", "required", "additionalProperties", "description", "default",
                   "items", "minItems", "maxItems"})
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DATE_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def _type_ok(value: object, name: str) -> bool:
    if name == "string":
        return isinstance(value, str)
    if name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if name == "boolean":
        return isinstance(value, bool)
    if name == "null":
        return value is None
    if name == "object":
        return isinstance(value, dict)
    if name == "array":
        return isinstance(value, list)
    return False


def _format_ok(value: str, fmt: str) -> bool:
    try:
        if fmt == "date":
            return bool(_DATE.fullmatch(value)) and datetime.date.fromisoformat(value) is not None
        if fmt == "date-time":
            return bool(_DATE_TIME.fullmatch(value)) and datetime.datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ") is not None
    except ValueError:
        return False
    return False


def check(value: object, schema: object, where: str = "parameters") -> str | None:
    """Why `value` does not fit `schema`, or None when it does. The text names a place, never a value."""
    if not isinstance(schema, dict) or not set(schema) <= KNOWN:
        return f"{where}: the schema cannot be checked"
    if "anyOf" in schema:
        if not any(check(value, option, where) is None for option in schema["anyOf"]):
            return f"{where}: fits none of the allowed forms"
    if "type" in schema:
        types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_type_ok(value, name) for name in types):
            return f"{where}: wrong type"
    if "enum" in schema and value not in schema["enum"]:
        return f"{where}: not one of the allowed values"
    if isinstance(value, str):
        if "pattern" in schema and re.search(schema["pattern"], value) is None:
            return f"{where}: does not match its pattern"
        if "minLength" in schema and len(value) < schema["minLength"]:
            return f"{where}: too short"
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            return f"{where}: too long"
        if "format" in schema and not _format_ok(value, schema["format"]):
            return f"{where}: not a {schema['format']}"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            return f"{where}: too small"
        if "maximum" in schema and value > schema["maximum"]:
            return f"{where}: too large"
    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            return f"{where}: too few items"
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            return f"{where}: too many items"
        if "items" in schema:
            for number, item in enumerate(value):
                problem = check(item, schema["items"], f"{where}[{number}]")
                if problem is not None:
                    return problem
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        for name in schema.get("required", []):
            if name not in value:
                return f"{where}.{name}: missing"
        for name, item in value.items():
            if name not in properties:
                if schema.get("additionalProperties", True) is False:
                    return f"{where}: an unknown parameter"
                continue
            problem = check(item, properties[name], f"{where}.{name}")
            if problem is not None:
                return problem
    return None
