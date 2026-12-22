"""The pure parts of an operation: parameters, platform values, the facts of an envelope, the
restriction rule and the checks of a total. No I/O, so the unit tests cover it whole.

Sources: api/query-api.md 4.2, 5.1, 6.2 and 9; tokens.md 4.3, 4.4; generated-layout.md 4.4, 7.5.
Filling a template and writing a decimal are the shared routines ifp_common.templates.fill and
ifp_common.decimals.fixed (tokens.md 8.11, 8.12).
"""

from __future__ import annotations

import datetime
import decimal
import re

from ifp_common import templates as ifp_templates
from ifp_common.decimals import fixed
from ifp_common.errors import IfpError

from app import schema as schema_module

ID_BASE = ifp_templates.ID_BASE
_PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
_ADDRESS = re.compile(r"^[a-z][a-z0-9+.-]*://", re.IGNORECASE)
VALIDATION_MESSAGE = "A parameter is missing, unknown or not valid."
INTERNAL_MESSAGE = "An internal error occurred."
MAX_BODY_BYTES = 16384


def validation_failed() -> IfpError:
    return IfpError(422, "validation_failed", VALIDATION_MESSAGE)


class RowRefused(Exception):
    """A row breaks a rule of a total (api/query-api.md, 9): the whole answer is refused (500).
    The text names the rule and the column, never the value."""


# ------------------------------------------------------------------ step 7: parameters


def check_parameters(body, schema: dict, components: dict, template: dict | None) -> dict:
    """Step 7: the body is one JSON object that holds exactly what the operation's input schema
    allows (additionalProperties false: wall_scope, region, agent, build_id and every unknown
    name are refused), and every value passes its encoder. Returns the parameters.
    Raises 422 validation_failed; the query is never built from a refused value."""
    if not isinstance(body, dict):
        raise validation_failed()
    if schema_module.errors(schema, body, components):
        raise validation_failed()
    if template is not None:
        declared = {parameter["name"]: parameter for parameter in template.get("parameters", [])}
        if set(body) - set(declared):
            raise validation_failed()
        for name, parameter in declared.items():
            if name not in body:
                if parameter.get("required", True):
                    raise validation_failed()
                continue
            try:
                ifp_templates.encode(parameter, body[name])
            except ValueError:
                raise validation_failed() from None
    return body


def platform_values(build_id: str, projection: str, wall_scope: str, region: str) -> dict:
    """The four platform slots: the build id from the registry, the rest from the session token."""
    return {"_build_id": build_id, "_projection": projection, "_wall_scope": wall_scope, "_region": region}


def fill(template: dict, parameters: dict, platform: dict) -> str:
    """The query text (ifp_common.templates.fill). A value the encoder refuses is 422."""
    try:
        return ifp_templates.fill(template, parameters, platform)
    except ValueError:
        raise validation_failed() from None


# ------------------------------------------------------------------ written forms


def utc_timestamp(value: str) -> str:
    """A dateTime in UTC with Z, whatever form the slot returned ("+00:00", fractions)."""
    moment = datetime.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.timezone.utc)
    return moment.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def entity_id(address: str) -> str:
    """The id at the end of an entity address."""
    return address.rstrip("/").rsplit("/", 1)[-1]


def entity_class(address: str) -> str | None:
    """The class segment of an entity address (https://ifp.example/id/<class>/<id>)."""
    if not address.startswith(ID_BASE):
        return None
    parts = address[len(ID_BASE):].split("/")
    return parts[0] if len(parts) == 2 else None


def _raw(binding):
    """A binding's value as text; an address as the id at its end."""
    if not isinstance(binding, dict):
        return None
    value = binding.get("value")
    if value is None:
        return None
    if binding.get("type") == "uri":
        return entity_id(str(value))
    return str(value)


def _is_address(binding) -> bool:
    if not isinstance(binding, dict):
        return False
    return binding.get("type") in ("uri", "bnode") or bool(_ADDRESS.match(str(binding.get("value", ""))))


def column_value(column: dict, binding):
    """One column's value in its written form (api/query-api.md 6.2; generated-layout.md 2.4)."""
    if not isinstance(binding, dict) or binding.get("value") is None:
        return None
    kind, value = column.get("type", "string"), str(binding["value"])
    if kind == "entity":
        return entity_id(value)
    if kind == "decimal":
        return fixed(value, int(column.get("scale", 2)))
    if kind == "integer":
        try:
            return int(decimal.Decimal(value.strip()))
        except (decimal.InvalidOperation, ValueError):
            raise ValueError("an integer column holds no integer") from None
    if kind == "boolean":
        text = value.strip().lower()
        if text not in ("true", "1", "false", "0"):
            raise ValueError("a boolean column holds no boolean")
        return text in ("true", "1")
    if kind == "dateTime":
        return utc_timestamp(value)
    return value


def fill_text(pattern: str, words: dict) -> str:
    """A statement or label: each {name} replaced by its word; an unbound one by nothing."""
    return _PLACEHOLDER.sub(lambda match: "" if words.get(match.group(1)) is None else str(words[match.group(1)]),
                            pattern)


# ------------------------------------------------------------------ facts


def stamp_of(stamps: dict, product: str | None) -> dict:
    return stamps.get(product) or {}


def check_total_row(template: dict, row: dict) -> None:
    """The run-time checks of a total, in every session (api/query-api.md 9;
    generated-layout.md 4.4): a value of an enum column outside its list, or any value that is
    an address, refuses the whole answer."""
    columns = template["result"]["columns"]
    for column in columns:
        binding = row.get(column["var"])
        if binding is None:
            continue
        if _is_address(binding):
            raise RowRefused(f"column {column['name']} holds an address")
        if column.get("type") == "enum" and str(binding.get("value")) not in (column.get("values") or []):
            raise RowRefused(f"column {column['name']} holds a value outside its list")
    for var, binding in row.items():
        if _is_address(binding):
            raise RowRefused("a variable of a total holds an address")


def shape_facts(template: dict, bindings: list, envelope_id: str, stamps: dict, build_synthetic: bool) -> tuple[list, bool, list]:
    """The rows of the SPARQL JSON result as facts, in the order the query returned them
    (api/query-api.md 5.1). Returns (facts, truncated, entities): `entities` is, per fact, the
    addresses of every entity the fact names (subject and entity columns), for the restriction
    rule and the audit payload's data subjects.

    A total (aggregate: true) names no entity and carries no record provenance (tokens.md 4.4).
    """
    result = template["result"]
    limit = int(result["limit"])
    aggregate = bool(template.get("aggregate"))
    truncated = len(bindings) > limit
    subject = result.get("subject") or {}
    all_fresh = bool(stamps) and all(stamp.get("freshness_ok") is True for stamp in stamps.values())
    facts, entities = [], []
    for number, row in enumerate(bindings[:limit], start=1):
        if not isinstance(row, dict):
            raise ValueError("a result row is not an object")
        if aggregate:
            check_total_row(template, row)
        values, addresses = {}, []
        for column in result["columns"]:
            binding = row.get(column["var"])
            values[column["name"]] = column_value(column, binding)
            if column.get("type") == "entity" and isinstance(binding, dict) and binding.get("value"):
                addresses.append(str(binding["value"]))
        words = {var: _raw(binding) for var, binding in row.items()}
        for column in result["columns"]:
            words[column["var"]] = values[column["name"]]
            words[column["name"]] = values[column["name"]]
        if aggregate:
            fact_subject = {"class": None, "id": None, "label": fill_text(subject.get("label") or "", words)}
            provenance = {
                "data_product": None, "owner": None, "valid_from": None, "valid_to": None, "known_at": None,
                "quality_score": None, "freshness_ok": all_fresh, "synthetic": bool(build_synthetic),
            }
        else:
            subject_binding = row.get(subject["var"]) if subject.get("var") else None
            if isinstance(subject_binding, dict) and subject_binding.get("type") == "uri":
                addresses.append(str(subject_binding["value"]))
            fact_subject = {
                "class": subject.get("class"),
                "id": _raw(subject_binding),
                "label": fill_text(subject.get("label") or "", words),
            }
            product = _raw(row.get("_prov_source"))
            stamp = stamp_of(stamps, product)
            known_at = _raw(row.get("_prov_known_at"))
            provenance = {
                "data_product": product,
                "owner": stamp.get("owner"),
                "valid_from": _raw(row.get("_prov_valid_from")),
                "valid_to": _raw(row.get("_prov_valid_to")),
                "known_at": utc_timestamp(known_at) if known_at else None,
                "quality_score": stamp.get("quality_score"),
                "freshness_ok": stamp.get("freshness_ok") is True,
                "synthetic": bool(stamp["synthetic"]) if "synthetic" in stamp else bool(build_synthetic),
            }
        facts.append({
            "fact_id": f"{envelope_id}:{number}",
            "statement": fill_text(result["statement"], words),
            "subject": fact_subject,
            "values": values,
            "provenance": provenance,
            "live": False,
        })
        entities.append(sorted(set(addresses)))
    return facts, truncated, entities


# ------------------------------------------------------------------ step 14: restrictions


def restricted_ids(restricted_entities) -> frozenset[str]:
    """The ids of every entity of a restriction in force (business ids are unique across
    classes, so an entity is matched by its id: api/query-api.md, "Choices")."""
    return frozenset(item["id"] for item in restricted_entities or []
                     if isinstance(item, dict) and isinstance(item.get("id"), str))


def without_restricted(facts: list, entities: list, restricted: frozenset[str], envelope_id: str) -> tuple[list, list]:
    """Step 14 (api/query-api.md 4.2): a fact goes when its subject, or the id in any entity
    column, is restricted. Nothing is counted. The facts that stay are numbered again from 1,
    so that fact ids stay <envelope_id>:<n> without a gap (tokens.md 4.4)."""
    if not restricted:
        return facts, entities
    kept, kept_entities = [], []
    for fact, addresses in zip(facts, entities):
        ids = {entity_id(address) for address in addresses}
        if fact["subject"].get("id") is not None:
            ids.add(fact["subject"]["id"])
        if ids & restricted:
            continue
        kept.append(fact)
        kept_entities.append(addresses)
    for number, fact in enumerate(kept, start=1):
        fact["fact_id"] = f"{envelope_id}:{number}"
    return kept, kept_entities


def fact_is_restricted(fact: dict, entity_columns: set[str] | None, restricted: frozenset[str]) -> bool:
    """The rule of 4.2 for a stored fact (restriction_check, api/query-api.md 5.5): its subject,
    an entity column (every text value when the template is not known), or an entry of
    values.refs of a search fact."""
    if not restricted:
        return False
    subject = fact.get("subject") or {}
    if subject.get("id") in restricted:
        return True
    values = fact.get("values") or {}
    refs = values.get("refs")
    if isinstance(refs, str) and any(ref.rsplit("/", 1)[-1] in restricted for ref in refs.split()):
        return True
    for name, value in values.items():
        if entity_columns is not None and name not in entity_columns:
            continue
        if isinstance(value, str) and value in restricted:
            return True
    return False


def data_subjects(entities: list, person_classes: frozenset[str]) -> list[str]:
    """data_subject:<Class>/<id> for every entity of a class that describes a person
    (api/query-api.md 10; api/audit-service.md 4.3)."""
    out = set()
    for addresses in entities:
        for address in addresses:
            cls = entity_class(address)
            if cls is not None and cls in person_classes:
                name = "".join(part.capitalize() for part in cls.split("_"))
                out.add(f"data_subject:{name}/{entity_id(address)}")
    return sorted(out)
