"""Pure parts of a graph operation: encoders, filling a compiled template, the written form of
values, and the facts of an envelope. No I/O here, so the unit tests cover it whole.

Sources: generated-layout.md 4.4 (encoders), 7.5 (compiled templates); tokens.md 4.4 (a fact),
8.11 (`templates.fill`) and 8.12 (`decimals.fixed`); api/query-api.md 5.1 and 6.2.
The shared library has no `templates` or `decimals` module yet; these are the query API's own
until it has.
"""

from __future__ import annotations

import datetime
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from ifp_common.errors import IfpError

ID_BASE = "https://ifp.example/id/"
_ENTITY_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_DECIMAL = re.compile(r"^-?\d{1,18}(\.\d{1,8})?$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DATETIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z$")
_SLOT = re.compile(r"\{\{(_?[a-z][a-z0-9_]*)\}\}")
_PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
INVALID = "A parameter is missing, unknown or not valid."


def invalid() -> IfpError:
    return IfpError(422, "validation_failed", INVALID)


# ------------------------------------------------------------------ the written form of values


def fixed(value, scale: int) -> str:
    """ifp_common.decimals.fixed (tokens.md 8.12): exactly `scale` decimals, half up (away
    from zero), no exponent, never "-0.00". A float is refused."""
    if isinstance(value, float) or isinstance(value, bool):
        raise TypeError("a decimal never passes through binary floating point")
    try:
        number = Decimal(str(value).strip())
    except InvalidOperation:
        raise ValueError("not a decimal") from None
    if not number.is_finite():
        raise ValueError("not a decimal")
    rounded = number.quantize(Decimal(1).scaleb(-scale), rounding=ROUND_HALF_UP)
    if rounded == 0:
        rounded = abs(rounded)
    return format(rounded, "f")


def utc_timestamp(value: str) -> str:
    """A dateTime in UTC with Z, whatever form the slot returned ("+00:00", fractions)."""
    moment = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.timezone.utc)
    return moment.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def entity_id(address: str) -> str:
    """The id at the end of an entity address."""
    return address.rstrip("/").rsplit("/", 1)[-1]


# ------------------------------------------------------------------ encoders and fill


def _string_literal(text: str) -> str:
    escaped = (text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
               .replace("\r", "\\r").replace("\t", "\\t"))
    return '"' + escaped + '"'


def encode(parameter: dict, value) -> str:
    """One parameter value as SPARQL text (generated-layout.md 4.4). 422 when refused."""
    encoder = parameter["encoder"]
    if encoder == "entity":
        if not isinstance(value, str) or not _ENTITY_ID.fullmatch(value):
            raise invalid()
        return f"<{ID_BASE}{parameter['class']}/{value}>"
    if encoder == "string":
        limit = parameter.get("max_length", 200)
        if not isinstance(value, str) or len(value) > limit or any(ord(c) < 0x20 and c != "\t" for c in value):
            raise invalid()
        return _string_literal(value)
    if encoder == "integer":
        if not isinstance(value, int) or isinstance(value, bool):
            raise invalid()
        if ("minimum" in parameter and value < parameter["minimum"]) or (
                "maximum" in parameter and value > parameter["maximum"]):
            raise invalid()
        return f'"{value}"^^xsd:integer'
    if encoder == "decimal":
        if not isinstance(value, str) or not _DECIMAL.fullmatch(value):
            raise invalid()
        return f'"{value}"^^xsd:decimal'
    if encoder == "date":
        if not isinstance(value, str) or not _DATE.fullmatch(value):
            raise invalid()
        try:
            datetime.date.fromisoformat(value)
        except ValueError:
            raise invalid() from None
        return f'"{value}"^^xsd:date'
    if encoder == "dateTime":
        if not isinstance(value, str) or not _DATETIME.fullmatch(value):
            raise invalid()
        return f'"{value}"^^xsd:dateTime'
    if encoder == "boolean":
        if not isinstance(value, bool):
            raise invalid()
        return "true" if value else "false"
    if encoder == "enum":
        if not isinstance(value, str) or value not in parameter.get("values", []):
            raise invalid()
        return _string_literal(value)
    raise invalid()


def encode_parameters(template: dict, body) -> dict:
    """Step 7: the body holds exactly the declared parameters; each passes its encoder.
    Returns name -> SPARQL text. A name the token owns (wall_scope, region, ...) is unknown
    here, so it is refused like any other unknown field."""
    if not isinstance(body, dict):
        raise invalid()
    declared = {p["name"]: p for p in template["parameters"]}
    if set(body) - set(declared):
        raise invalid()
    out = {}
    for name, parameter in declared.items():
        if name not in body or body[name] is None:
            if parameter.get("required", True):
                raise invalid()
            continue
        out[name] = encode(parameter, body[name])
    return out


def platform_values(build_id: str, projection: str, wall_scope: str, region: str) -> dict:
    """The four platform slots, encoded as strings (generated-layout.md 7.5)."""
    return {"_build_id": _string_literal(build_id), "_projection": _string_literal(projection),
            "_wall_scope": _string_literal(wall_scope), "_region": _string_literal(region)}


def fill(template: dict, encoded: dict, platform: dict) -> str:
    """ifp_common.templates.fill (tokens.md 8.11): every slot replaced by its encoded value.
    A slot without a value is a defect (ValueError), never an empty text."""
    values = {**encoded, **platform}

    def put(match: re.Match) -> str:
        name = match.group(1)
        if name not in values:
            raise ValueError(f"no value for the slot {name}")
        return values[name]

    return _SLOT.sub(put, template["sparql"])


# ------------------------------------------------------------------ facts


def _raw(binding: dict | None):
    if binding is None:
        return None
    if binding.get("type") == "uri":
        return entity_id(binding["value"])
    return binding.get("value")


def _column_value(column: dict, binding: dict | None):
    if binding is None:
        return None
    kind, value = column["type"], binding.get("value")
    if kind == "entity":
        return entity_id(value)
    if kind == "decimal":
        return fixed(value, column["scale"])
    if kind == "integer":
        return int(value)
    if kind == "boolean":
        return value in ("true", "1")
    if kind == "dateTime":
        return utc_timestamp(value)
    return value


def _fill_text(pattern: str, words: dict) -> str:
    return _PLACEHOLDER.sub(lambda m: "" if words.get(m.group(1)) is None else str(words[m.group(1)]), pattern)


def shape_facts(template: dict, bindings: list, envelope_id: str, stamps: dict, build_synthetic: bool) -> tuple[list, bool]:
    """Rows of the SPARQL JSON result -> (facts, truncated), in the order the query returned
    them (api/query-api.md 5.1). `stamps` is the build's source_stamp by data product."""
    result = template["result"]
    limit = result["limit"]
    truncated = len(bindings) > limit
    facts = []
    for number, row in enumerate(bindings[:limit], start=1):
        values = {c["name"]: _column_value(c, row.get(c["var"])) for c in result["columns"]}
        # Words for the statement and label: a column's written form, else the raw value.
        words = {var: _raw(binding) for var, binding in row.items()}
        for column in result["columns"]:
            words[column["var"]] = values[column["name"]]
            words[column["name"]] = values[column["name"]]
        subject = result["subject"]
        source = _raw(row.get("_prov_source"))
        stamp = stamps.get(source) or {}
        known_at = _raw(row.get("_prov_known_at"))
        facts.append({
            "fact_id": f"{envelope_id}:{number}",
            "statement": _fill_text(result["statement"], words),
            "subject": {"class": subject.get("class"),
                        "id": _raw(row.get(subject["var"])) if subject.get("var") else None,
                        "label": _fill_text(subject["label"], words)},
            "values": values,
            "provenance": {
                "data_product": source,
                "owner": stamp.get("owner"),
                "valid_from": _raw(row.get("_prov_valid_from")),
                "valid_to": _raw(row.get("_prov_valid_to")),
                "known_at": utc_timestamp(known_at) if known_at else None,
                "quality_score": stamp.get("quality_score"),
                "freshness_ok": bool(stamp.get("freshness_ok", False)),
                "synthetic": bool(stamp.get("synthetic", build_synthetic)),
            },
            "live": False,
        })
    return facts, truncated


def without_restricted(template: dict, facts: list, restricted: list | None) -> list:
    """Step 14 (api/query-api.md 4.2): a fact goes when its subject or an entity value is an
    entity of a restriction in force. Matched by id. Nothing is counted."""
    ids = {item.get("id") for item in (restricted or [])}
    if not ids:
        return facts
    entity_columns = [c["name"] for c in template["result"]["columns"] if c["type"] == "entity"]
    kept = [f for f in facts
            if f["subject"]["id"] not in ids and not any(f["values"].get(n) in ids for n in entity_columns)]
    envelope_id = facts[0]["fact_id"].rsplit(":", 1)[0] if facts else ""
    for number, fact in enumerate(kept, start=1):
        fact["fact_id"] = f"{envelope_id}:{number}"
    return kept
