"""A small JSON Schema checker for the part of JSON Schema the compiler writes
(generated-layout.md, 7.4): type (one or a list), enum, const, pattern, minLength, maxLength,
minimum, maximum, format date / date-time, anyOf, properties, required,
additionalProperties (false or a schema), items, and "$ref" to "#/components/schemas/<name>".

Used for the request bodies of step 7 (api/query-api.md, 4) and, in the tests, for the
responses (QRY-27). No package of the image covers this; jsonschema would pull in five more.
"""

from __future__ import annotations

import datetime
import re

_REF = "#/components/schemas/"
_TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
}


def _format_holds(name: str, value: str) -> bool:
    if name == "date":
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            return False
        try:
            datetime.date.fromisoformat(value)
        except ValueError:
            return False
        return True
    if name == "date-time":
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})", value):
            return False
        try:
            datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return False
        return True
    return True  # a format this checker does not know is not checked (as JSON Schema says)


def errors(schema: dict, value, components: dict | None = None, path: str = "$", depth: int = 0) -> list[str]:
    """Where `value` breaks `schema`: a list of JSON paths with a short reason; [] = it holds.
    The reasons name the rule, never the value."""
    if depth > 32:
        return [f"{path}: nested too deep"]
    components = components or {}
    if "$ref" in schema:
        ref = schema["$ref"]
        if not ref.startswith(_REF) or ref[len(_REF):] not in components:
            return [f"{path}: unknown reference"]
        return errors(components[ref[len(_REF):]], value, components, path, depth + 1)
    found: list[str] = []
    if "anyOf" in schema:
        if not any(not errors(option, value, components, path, depth + 1) for option in schema["anyOf"]):
            found.append(f"{path}: matches none of anyOf")
        return found
    kinds = schema.get("type")
    if kinds is not None:
        kinds = [kinds] if isinstance(kinds, str) else list(kinds)
        if not any(_TYPES[kind](value) for kind in kinds):
            return [f"{path}: not of type {'/'.join(kinds)}"]
    if "const" in schema and value != schema["const"]:
        found.append(f"{path}: not the constant")
    if "enum" in schema and not any(value == item and type(value) is type(item) for item in schema["enum"]):
        found.append(f"{path}: not one of enum")
    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            found.append(f"{path}: shorter than minLength")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            found.append(f"{path}: longer than maxLength")
        if "pattern" in schema and re.search(schema["pattern"], value) is None:
            found.append(f"{path}: does not match pattern")
        if "format" in schema and not _format_holds(schema["format"], value):
            found.append(f"{path}: not a {schema['format']}")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            found.append(f"{path}: below minimum")
        if "maximum" in schema and value > schema["maximum"]:
            found.append(f"{path}: above maximum")
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        for name in schema.get("required", []):
            if name not in value:
                found.append(f"{path}.{name}: required")
        extra = schema.get("additionalProperties", True)
        for name, item in value.items():
            if name in properties:
                found.extend(errors(properties[name], item, components, f"{path}.{name}", depth + 1))
            elif extra is False:
                found.append(f"{path}.{name}: not allowed")
            elif isinstance(extra, dict):
                found.extend(errors(extra, item, components, f"{path}.{name}", depth + 1))
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        for number, item in enumerate(value):
            found.extend(errors(schema["items"], item, components, f"{path}[{number}]", depth + 1))
    return found
