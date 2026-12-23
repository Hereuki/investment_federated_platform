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


# ------------------------------------------------------------------ platform operations (6.1, 6.2, 6.5)


def ontology_class(name: str | None) -> str | None:
    """A class as an ontology term, whatever form a build table holds: `issuer` (the chunk
    table: snake case), `Instrument` (the tick table: the local name) or `ifp:Issuer`."""
    if not name:
        return None
    if ":" in name:
        return name
    if "_" in name or name.islower():
        return "ifp:" + "".join(part.capitalize() for part in name.split("_"))
    return "ifp:" + name


def class_forms(term: str) -> list[str]:
    """The forms a class may have in a build table, for the subject_class filter of a search."""
    local = term.split(":", 1)[-1]
    return sorted({term, local, re.sub(r"(?<!^)(?=[A-Z])", "_", local).lower()})


def series_decimal(value) -> str:
    """A numeric(20,8) value of series_at (and latest_value): no trailing zeros, at least two
    decimal places (api/query-api.md 6.2): 48.20, 0.125."""
    number = decimal.Decimal(str(value)).normalize()
    if number.is_zero():
        number = abs(number)
    if number == number.to_integral_value() or -number.as_tuple().exponent < 2:
        number = number.quantize(decimal.Decimal("0.01"))
    return format(number, "f")


def _date_text(value) -> str | None:
    if value is None:
        return None
    return value.isoformat()[:10] if hasattr(value, "isoformat") else str(value)[:10]


def _moment_text(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime.datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=datetime.timezone.utc)
        return value.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return utc_timestamp(str(value))


def _provenance(stamps: dict, product: str | None, valid_from, known_at, build_synthetic: bool) -> dict:
    stamp = stamp_of(stamps, product)
    return {
        "data_product": product,
        "owner": stamp.get("owner"),
        "valid_from": _date_text(valid_from),
        "valid_to": None,
        "known_at": _moment_text(known_at),
        "quality_score": stamp.get("quality_score"),
        "freshness_ok": stamp.get("freshness_ok") is True,
        "synthetic": bool(stamp["synthetic"]) if "synthetic" in stamp else bool(build_synthetic),
    }


def search_facts(rows: list[dict], envelope_id: str, stamps: dict, build_synthetic: bool,
                 restricted: frozenset[str]) -> tuple[list, list]:
    """semantic_search (6.1): one fact per chunk, nearest first. A chunk that references a
    restricted entity (any entry of its refs) is left out - the SQL already left it out before
    the limit; this is the second look, on what came back. Returns (facts, entities)."""
    facts, entities = [], []
    for row in rows:
        refs = sorted(str(ref) for ref in (row.get("refs") or []))
        if any(ref.split("/", 1)[-1] in restricted for ref in refs) or row.get("subject_id") in restricted:
            continue
        similarity = decimal.Decimal(str(row["similarity"]))
        similarity = min(max(similarity, decimal.Decimal(0)), decimal.Decimal(1))
        facts.append({
            "fact_id": f"{envelope_id}:{len(facts) + 1}",
            "statement": str(row["text"]),
            "subject": {"class": ontology_class(row.get("subject_class")), "id": row.get("subject_id"),
                        "label": row.get("subject_id")},
            "values": {"chunk_id": row["chunk_id"], "profile": row.get("profile"),
                       "similarity": fixed(similarity, 3), "refs": " ".join(refs)},
            "provenance": _provenance(stamps, row.get("source"), row.get("valid_from"), row.get("known_at"),
                                      build_synthetic),
            "live": False,
        })
        entities.append(sorted(ID_BASE + ref for ref in refs if "/" in ref))
    return facts, entities


def series_facts(rows: list[dict], limit: int, envelope_id: str, stamps: dict, build_synthetic: bool,
                 restricted: frozenset[str]) -> tuple[list, bool, list]:
    """series_at (6.2): one fact per point, newest first. The series' subject counts for the
    restriction rule (4.2). Returns (facts, truncated, entities)."""
    truncated = len(rows) > limit
    facts, entities = [], []
    for row in rows[:limit]:
        if row.get("subject_id") in restricted:
            continue
        value, moment = series_decimal(row["value"]), _moment_text(row["ts"])
        unit = row.get("unit") or ""
        cls = ontology_class(row.get("subject_class"))
        facts.append({
            "fact_id": f"{envelope_id}:{len(facts) + 1}",
            "statement": f"{row['series_id']} was {value} {unit} at {moment}.".replace("  ", " "),
            "subject": {"class": cls, "id": row.get("subject_id"), "label": row["series_id"]},
            "values": {"series": row["series_id"], "ts": moment, "value": value, "unit": row.get("unit"),
                       "kind": row.get("kind")},
            "provenance": _provenance(stamps, row.get("source"), moment[:10] if moment else None, row.get("known_at"),
                                      build_synthetic),
            "live": False,
        })
        snake = re.sub(r"(?<!^)(?=[A-Z])", "_", (cls or ":").split(":", 1)[-1]).lower()
        entities.append([f"{ID_BASE}{snake}/{row.get('subject_id')}"] if cls and row.get("subject_id") else [])
    return facts, truncated, entities


CATALOG_CLASS = "ifp:DataProduct"


def _catalog_fact(number: int, envelope_id: str, statement: str, subject: dict, values: dict, product: str | None,
                  synthetic: bool) -> dict:
    return {
        "fact_id": f"{envelope_id}:{number}",
        "statement": statement,
        "subject": subject,
        "values": values,
        "provenance": {"data_product": product, "owner": None, "valid_from": None, "valid_to": None,
                       "known_at": None, "quality_score": None, "freshness_ok": False, "synthetic": bool(synthetic)},
        "live": False,
    }


def _text(value) -> str | None:
    return None if value is None else str(value)


def _quality_values(product: dict) -> dict:
    quality = product.get("quality") or {}
    return {"product": product.get("product_id"), "score": _text(quality.get("score")),
            "target": _text(quality.get("target")), "measured_at": _text(quality.get("measured_at"))}


def _quality_statement(values: dict) -> str:
    if values["score"] is None:
        return f"{values['product']} has no quality score yet."
    return f"{values['product']} has a quality score of {values['score']} against a target of {values['target']}."


def _freshness_values(product: dict) -> dict:
    freshness = product.get("freshness") or {}
    target = freshness.get("target_seconds")
    return {"product": product.get("product_id"),
            "target_seconds": target if isinstance(target, int) and not isinstance(target, bool) else None,
            "last_loaded_at": _text(freshness.get("last_loaded_at")),
            "freshness_ok": freshness.get("freshness_ok") is True}


def _freshness_statement(values: dict) -> str:
    if values["last_loaded_at"] is None:
        return f"{values['product']} has not been loaded yet, so it is not fresh."
    state = "fresh" if values["freshness_ok"] else "not fresh"
    return (f"{values['product']} was last loaded at {values['last_loaded_at']}; its freshness target is "
            f"{values['target_seconds']} seconds, so it is {state}.")


def _product_subject(product: dict) -> dict:
    return {"class": CATALOG_CLASS, "id": product.get("product_id"), "label": product.get("name") or product.get("product_id")}


def catalog_facts(kind: str, answer, envelope_id: str, product_id: str | None = None) -> list:
    """catalog_lookup (6.5; api/catalog-api.md 5.11): one fact per entry. `answer` is the
    catalog's answer: one product (data_product, quality, freshness), a list of products
    (quality_below_target, stale), a lineage document (lineage) or a glossary term; None when
    the catalog answered 404, which gives no facts. Every statement is composed here from the
    catalog's values; nothing of the caller's is in it."""
    if answer is None:
        return []
    facts = []

    def add(statement, subject, values, product, synthetic):
        facts.append(_catalog_fact(len(facts) + 1, envelope_id, statement, subject, values, product, synthetic))

    if kind == "data_product":
        values = {"product": answer.get("product_id"), "family": answer.get("family"), "owner": answer.get("owner"),
                  "residency": answer.get("residency"), "synthetic": answer.get("synthetic") is True,
                  "contract_version": _text(answer.get("contract_version"))}
        add(f"{values['product']} is a {values['family']} data product owned by {values['owner']}, residency "
            f"{values['residency']}, contract version {values['contract_version']}.",
            _product_subject(answer), values, values["product"], values["synthetic"])
    elif kind in ("quality", "quality_below_target"):
        products = [answer] if kind == "quality" else answer
        for product in products:
            values = _quality_values(product)
            add(_quality_statement(values), _product_subject(product), values, values["product"],
                product.get("synthetic") is True)
    elif kind in ("freshness", "stale"):
        products = [answer] if kind == "freshness" else answer
        for product in products:
            values = _freshness_values(product)
            add(_freshness_statement(values), _product_subject(product), values, values["product"],
                product.get("synthetic") is True)
    elif kind == "lineage":
        product = answer.get("product_id") or product_id
        for entry in answer.get("upstream") or []:
            if not isinstance(entry, dict) or entry.get("depth", 1) != 1 or not entry.get("product_id"):
                continue
            values = {"product": product, "input": entry["product_id"]}
            add(f"{product} takes input from {entry['product_id']}.",
                {"class": CATALOG_CLASS, "id": product, "label": product}, values, product, False)
    elif kind == "glossary_term":
        values = {"term": answer.get("term"), "kind": answer.get("kind"), "label": answer.get("label"),
                  "definition": answer.get("definition"), "domain": answer.get("domain"),
                  "fibo_iri": answer.get("fibo_iri")}
        add(f"{values['term']} ({values['label']}): {values['definition']}".rstrip(),
            {"class": values["kind"], "id": values["term"], "label": values["label"]}, values, None, False)
    return facts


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
