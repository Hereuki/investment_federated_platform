"""Filling a compiled query template (tokens.md, 8.11; generated-layout.md, 4.4 and 7.5).

    query = fill(template, {"portfolio": "PRT-EU-M001"},
                 {"_build_id": "b_...", "_projection": "risk", "_wall_scope": "eu-m001", "_region": "EU"})

The query API and the projection builder's publish tests both use this one routine, so a test
question and a served question build the same query. Every value is written as a typed literal
by the encoder the compiler named; a value is never pasted into the text as it came. A value an
encoder refuses raises ValueError (the query API answers 422 validation_failed); the query is
never built. Platform slots (`_build_id`, ...) are written as strings and come only from the
platform, never from a request.
"""

from __future__ import annotations

import datetime
import re

ID_BASE = "https://ifp.example/id/"
XSD = "http://www.w3.org/2001/XMLSchema#"
SLOT = re.compile(r"\{\{([A-Za-z0-9_]+)\}\}")
_ENTITY_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_DECIMAL = re.compile(r"^-?\d{1,18}(\.\d{1,8})?$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DATETIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z$")
_CLASS = re.compile(r"^[a-z][a-z0-9_]*$")
DEFAULT_MAX_LENGTH = 200


def string_literal(value: str) -> str:
    """A double-quoted SPARQL literal with backslash, quote, line breaks and tab escaped."""
    if not isinstance(value, str):
        raise ValueError("a string value is text")
    for character in value:
        if ord(character) < 0x20 and character not in "\t\n\r":
            raise ValueError("a string value holds a control character")
    escaped = (value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
               .replace("\r", "\\r").replace("\t", "\\t"))
    return f'"{escaped}"'


def encode(parameter: dict, value) -> str:
    """The SPARQL text of one parameter value, by the parameter's encoder."""
    kind = parameter.get("encoder")
    name = parameter.get("name", "?")
    if kind == "entity":
        cls = parameter.get("class")
        if not isinstance(cls, str) or not _CLASS.fullmatch(cls):
            raise ValueError(f"parameter {name}: the template names no entity class")
        if not isinstance(value, str) or not _ENTITY_ID.fullmatch(value):
            raise ValueError(f"parameter {name}: not an entity id")
        return f"<{ID_BASE}{cls}/{value}>"
    if kind == "string":
        limit = parameter.get("max_length", DEFAULT_MAX_LENGTH)
        if not isinstance(value, str) or len(value) > limit:
            raise ValueError(f"parameter {name}: not a text of at most {limit} characters")
        if any(ord(c) < 0x20 and c != "\t" for c in value):
            raise ValueError(f"parameter {name}: holds a control character")
        return string_literal(value)
    if kind == "enum":
        if not isinstance(value, str) or value not in (parameter.get("values") or []):
            raise ValueError(f"parameter {name}: not one of the allowed values")
        return string_literal(value)
    if kind == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"parameter {name}: not an integer")
        if "minimum" in parameter and value < parameter["minimum"]:
            raise ValueError(f"parameter {name}: below the minimum")
        if "maximum" in parameter and value > parameter["maximum"]:
            raise ValueError(f"parameter {name}: above the maximum")
        return f'"{value}"^^<{XSD}integer>'
    if kind == "decimal":
        if not isinstance(value, str) or not _DECIMAL.fullmatch(value):
            raise ValueError(f"parameter {name}: not a decimal written as text")
        return f'"{value}"^^<{XSD}decimal>'
    if kind == "date":
        if not isinstance(value, str) or not _DATE.fullmatch(value):
            raise ValueError(f"parameter {name}: not a date YYYY-MM-DD")
        try:
            datetime.date.fromisoformat(value)
        except ValueError:
            raise ValueError(f"parameter {name}: not a real date") from None
        return f'"{value}"^^<{XSD}date>'
    if kind == "dateTime":
        if not isinstance(value, str) or not _DATETIME.fullmatch(value):
            raise ValueError(f"parameter {name}: not a UTC timestamp with Z")
        try:
            datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            raise ValueError(f"parameter {name}: not a real moment") from None
        return f'"{value}"^^<{XSD}dateTime>'
    if kind == "boolean":
        if not isinstance(value, bool):
            raise ValueError(f"parameter {name}: not true or false")
        return "true" if value else "false"
    raise ValueError(f"parameter {name}: unknown encoder")


def fill(template: dict, parameters: dict, platform_values: dict) -> str:
    """The query text of one compiled template with its slots filled (see the module text)."""
    declared = {p["name"]: p for p in template.get("parameters", [])}
    platform_slots = set(template.get("platform_slots", []))
    unknown = set(parameters) - set(declared)
    if unknown:
        raise ValueError("a parameter the template does not declare: " + ", ".join(sorted(unknown)))
    for name, parameter in declared.items():
        if parameter.get("required", True) and name not in parameters:
            raise ValueError(f"parameter {name} is required")
    for name in platform_slots:
        if not isinstance(platform_values.get(name), str) or not platform_values[name]:
            raise ValueError(f"the platform value {name} is missing")

    def replace(match: re.Match) -> str:
        name = match.group(1)
        if name.startswith("_"):
            if name not in platform_slots:
                raise ValueError(f"the template uses the undeclared platform slot {name}")
            return string_literal(platform_values[name])
        if name not in declared:
            raise ValueError(f"the template uses the undeclared slot {name}")
        if name not in parameters:
            raise ValueError(f"parameter {name} has no value")
        return encode(declared[name], parameters[name])

    return SLOT.sub(replace, template["sparql"])


# ------------------------------------------------------------------ Neo4j: bind and restore (tokens.md 8.11)
#
# On a Neo4j slot nothing is filled into a text: the supervisor runs the compiled Cypher baked into
# its release, and every value is a bound parameter. bind gives those values, checked by the same
# encoders as above (a value refused for SPARQL is refused here too), in the form the compiled
# Cypher compares them with (generated-layout.md 7.5, `cypher_parameters`):
#
#     entity    the business id (the node's `id` property), not an address
#     decimal   the scaled integer at the scale `cypher_parameters` names for it (the scale of the
#               property it is compared with); more decimals than that scale, or a value beyond
#               the int64 range at it, is refused
#     integer   the whole number;  boolean  true or false
#     string, enum, date, dateTime   the text as given (the compiled Cypher converts dates)
#
# Only the declared parameters are bound: the platform values ($_build_id, $_projection,
# $_wall_scope, $_region) and $deny are bound by the supervisor from the checked request, so a
# name that starts with "_", and the name `deny`, are refused.

RESERVED_CYPHER_NAMES = frozenset({"deny"})


def _bound_scale(template: dict, parameter: dict):
    for entry in template.get("cypher_parameters") or []:
        if isinstance(entry, dict) and entry.get("name") == parameter.get("name"):
            return entry.get("scale")
    return parameter.get("scale")


def bind_value(template: dict, parameter: dict, value):
    """The bound value of one parameter on a Neo4j slot (see the section text)."""
    encode(parameter, value)  # the same checks as SPARQL: ValueError when refused
    if parameter.get("encoder") == "decimal":
        from ifp_common.decimals import to_scaled

        scale = _bound_scale(template, parameter)
        if isinstance(scale, bool) or not isinstance(scale, int):
            raise ValueError(f"parameter {parameter.get('name', '?')}: the template names no scale")
        try:
            return to_scaled(value, scale)
        except (ValueError, TypeError):
            raise ValueError(f"parameter {parameter.get('name', '?')}: not exact at the scale of its property") from None
    return value


def bind(template: dict, parameters: dict) -> dict:
    """The parameters of one compiled template as the Neo4j slot binds them (tokens.md 8.11):
    the declared parameters that were given, each checked by its encoder. Raises ValueError (the
    query API answers 422 validation_failed); never Cypher text."""
    declared = {p["name"]: p for p in template.get("parameters", [])}
    unknown = set(parameters) - set(declared)
    if unknown:
        raise ValueError("a parameter the template does not declare: " + ", ".join(sorted(unknown)))
    out: dict = {}
    for name, parameter in declared.items():
        if name in RESERVED_CYPHER_NAMES or name.startswith("_"):
            raise ValueError(f"the template declares the reserved name {name}")
        if name not in parameters:
            if parameter.get("required", True):
                raise ValueError(f"parameter {name} is required")
            continue
        out[name] = bind_value(template, parameter, parameters[name])
    return out


def _moment_text(value: str) -> str:
    moment = datetime.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.timezone.utc)
    return moment.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def restore(template: dict, columns: list[str], rows: list[list]) -> list[dict]:
    """The slot's rows (a list of values per row, in the order of `columns`) as column -> value
    (tokens.md 8.11): a decimal column restored from its scaled integer
    (ifp_common.decimals.from_scaled) and written with fixed at its scale; a dateTime column, and
    a provenance moment, in UTC with Z; every other value as the slot gave it (a string, an
    integer, true or false, null, a list). A decimal that is not a whole number, a float, a row
    of another length or a column named twice is refused (ValueError): the slot gave a value
    that went through another form."""
    from ifp_common.decimals import fixed, from_scaled

    if not isinstance(columns, list) or len(set(columns)) != len(columns):
        raise ValueError("the columns of a slot's answer are names, each once")
    kinds = {column["var"]: column for column in (template.get("result") or {}).get("columns", [])}
    out = []
    for row in rows:
        if not isinstance(row, list) or len(row) != len(columns):
            raise ValueError("a row of a slot's answer has one value per column")
        values = {}
        for name, value in zip(columns, row):
            if isinstance(value, float):
                raise ValueError("a value of a Neo4j slot is never a float")
            column = kinds.get(name) or {}
            if value is not None and column.get("type") == "decimal":
                values[name] = fixed(from_scaled(value, int(column.get("scale", 2))), int(column.get("scale", 2)))
            elif isinstance(value, str) and (column.get("type") == "dateTime" or name == "_prov_known_at"):
                values[name] = _moment_text(value)
            else:
                values[name] = value
        out.append(values)
    return out
