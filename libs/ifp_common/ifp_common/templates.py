"""The parameter values of a compiled query template (tokens.md, 8.11; generated-layout.md, 4.4
and 7.5).

    bound = bind(template, {"portfolio": "PRT-EU-M001"})

The query API and the projection builder's publish tests both use these routines, so a test
question and a served question bind the same values. Nothing is ever filled into a query text:
the slot runs the compiled Cypher baked into its release and binds the values. Every value is
checked by the encoder the compiler named (`encode`); a value an encoder refuses raises ValueError
(the query API answers 422 validation_failed) and nothing is run. The platform values
(`_build_id`, ...) are bound by the slot from the checked request, never from a request body.
"""

from __future__ import annotations

import datetime
import re

ID_BASE = "https://ifp.example/id/"
_ENTITY_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_DECIMAL = re.compile(r"^-?\d{1,18}(\.\d{1,8})?$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DATETIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z$")
_CLASS = re.compile(r"^[a-z][a-z0-9_]*$")
DEFAULT_MAX_LENGTH = 200


def _text(value, name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"parameter {name}: a string value is text")
    for character in value:
        if ord(character) < 0x20 and character not in "\t\n\r":
            raise ValueError(f"parameter {name}: a string value holds a control character")
    return value


def encode(parameter: dict, value):
    """Check one parameter value by the parameter's encoder (generated-layout.md 4.4); returns the
    value unchanged. ValueError when the encoder refuses it."""
    kind = parameter.get("encoder")
    name = parameter.get("name", "?")
    if kind == "entity":
        cls = parameter.get("class")
        if not isinstance(cls, str) or not _CLASS.fullmatch(cls):
            raise ValueError(f"parameter {name}: the template names no entity class")
        if not isinstance(value, str) or not _ENTITY_ID.fullmatch(value):
            raise ValueError(f"parameter {name}: not an entity id")
        return value
    if kind == "string":
        limit = parameter.get("max_length", DEFAULT_MAX_LENGTH)
        if not isinstance(value, str) or len(value) > limit:
            raise ValueError(f"parameter {name}: not a text of at most {limit} characters")
        if any(ord(c) < 0x20 and c != "\t" for c in value):
            raise ValueError(f"parameter {name}: holds a control character")
        return _text(value, name)
    if kind == "enum":
        if not isinstance(value, str) or value not in (parameter.get("values") or []):
            raise ValueError(f"parameter {name}: not one of the allowed values")
        return _text(value, name)
    if kind == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"parameter {name}: not an integer")
        if "minimum" in parameter and value < parameter["minimum"]:
            raise ValueError(f"parameter {name}: below the minimum")
        if "maximum" in parameter and value > parameter["maximum"]:
            raise ValueError(f"parameter {name}: above the maximum")
        return value
    if kind == "decimal":
        if not isinstance(value, str) or not _DECIMAL.fullmatch(value):
            raise ValueError(f"parameter {name}: not a decimal written as text")
        return value
    if kind == "date":
        if not isinstance(value, str) or not _DATE.fullmatch(value):
            raise ValueError(f"parameter {name}: not a date YYYY-MM-DD")
        try:
            datetime.date.fromisoformat(value)
        except ValueError:
            raise ValueError(f"parameter {name}: not a real date") from None
        return value
    if kind == "dateTime":
        if not isinstance(value, str) or not _DATETIME.fullmatch(value):
            raise ValueError(f"parameter {name}: not a UTC timestamp with Z")
        try:
            datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            raise ValueError(f"parameter {name}: not a real moment") from None
        return value
    if kind == "boolean":
        if not isinstance(value, bool):
            raise ValueError(f"parameter {name}: not true or false")
        return value
    raise ValueError(f"parameter {name}: unknown encoder")


# ------------------------------------------------------------------ bind and restore (tokens.md 8.11)
#
# The supervisor runs the compiled Cypher baked into its release, and every value is a bound
# parameter. bind gives those values, checked by the encoders above, in the form the compiled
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
    encode(parameter, value)  # ValueError when refused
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
