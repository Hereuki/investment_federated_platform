"""The rules of catalog-api that need no database: the shape of every request body, the checks
of a product registration (api/catalog-api.md, 5.2), the walls of a lineage event (5.3), the
views of the answers (5.6 to 5.10) and the cursor of a list.

Everything here is a plain function, so the unit tests reach every rule directly, and the
routes (app.api) and both stores (app.store, and the stand-in of the unit tests) share them.

A refusal is an IfpError with the code of the contract. A message is one plain sentence; it
names a field of the contract when that helps the caller (CAT-02: "the missing part named"),
and never repeats a value of the request.
"""

from __future__ import annotations

import base64
import datetime
import decimal
import functools
import json
import os
import re
import uuid

from ifp_common import clock
from ifp_common.errors import VALIDATION_FAILED_MESSAGE, IfpError

UTC = datetime.timezone.utc

FAMILIES = ("market", "reference", "alternative", "internal", "derived")
RESIDENCIES = ("GLOBAL", "EU", "US")
OWNER_KINDS = ("data-domain", "agent-team", "platform")
TERM_KINDS = ("class", "relation", "property", "attribute", "concept")
WALL_KEYS = ("mandate", "restricted_list")
EVENT_TYPES = ("START", "COMPLETE", "FAIL")
REGION_OF_CELL = {"eu": "EU", "us": "US"}

DEFAULT_LIMIT, MAX_LIMIT = 50, 200
MAX_STAMP_PRODUCTS = 100
DEFAULT_DEPTH, MAX_DEPTH = 3, 10

PRODUCT_ID = re.compile(r"^(market|reference|alternative|internal|derived)\.[a-z][a-z0-9_]{0,80}$")
OWNER_ID = re.compile(r"^[a-z][a-z0-9-]{0,62}$")
WALL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,63}$")
COLUMN = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
NAME_TEXT = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
TERM = re.compile(r"^[a-z][a-z0-9_-]{0,30}:\S{1,200}$")
SCORE = re.compile(r"^(0\.\d{3}|1\.000)$")
BATCH_ID = re.compile(r"^bat_[0-9a-f]{32}$")
TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,9})?(Z|[+-]\d{2}:\d{2})$")
PROJECTION = re.compile(r"^[a-z][a-z0-9_-]{0,62}$")
FILE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,200}$")

ODCS_SCHEMA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "odcs", "odcs-json-schema-v3.2.0.json")

NOT_FOUND_MESSAGE = "Nothing was found at this address."


# ------------------------------------------------------------------ refusals


def invalid(field: str | None = None) -> IfpError:
    """422 validation_failed. `field` is a name of the contract, never a value of the request."""
    if field is None:
        return IfpError(422, "validation_failed", VALIDATION_FAILED_MESSAGE)
    return IfpError(422, "validation_failed", f"The field {field} is missing or not valid.")


def not_found() -> IfpError:
    return IfpError(404, "not_found", NOT_FOUND_MESSAGE)


# ------------------------------------------------------------------ small value checks


def is_text(value: object, *, max_len: int = 1000) -> bool:
    return isinstance(value, str) and value != "" and len(value) <= max_len


def is_text_list(value: object, *, pattern: re.Pattern | None = None, max_items: int = 1000) -> bool:
    if not isinstance(value, list) or len(value) > max_items:
        return False
    if not all(is_text(item, max_len=300) and (pattern is None or pattern.fullmatch(item)) for item in value):
        return False
    return len(set(value)) == len(value)


def is_whole(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def parse_ts(value: object) -> datetime.datetime | None:
    """A timestamp of the contract (RFC 3339 with a zone), as an aware datetime; None if not one."""
    if not isinstance(value, str) or not TIMESTAMP.fullmatch(value):
        return None
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    head, dot, rest = text.partition(".")
    if dot:  # Python reads at most six decimals of a second
        digits = re.match(r"\d+", rest).group(0)
        text = head + "." + digits[:6].ljust(6, "0") + rest[len(digits):]
    try:
        moment = datetime.datetime.fromisoformat(text)
    except ValueError:
        return None
    return moment.astimezone(UTC)


def ts(moment: datetime.datetime | None) -> str | None:
    return None if moment is None else clock.ts(moment)


def score_text(value: decimal.Decimal | None) -> str | None:
    return None if value is None else f"{decimal.Decimal(value):.3f}"


def sorted_walls(walls) -> list[str]:
    return sorted(set(walls or ()))


# ------------------------------------------------------------------ 5.1 owners and glossary


def check_owners(body: object) -> list[dict]:
    if not isinstance(body, dict) or set(body) != {"owners"} or not isinstance(body["owners"], list):
        raise invalid("owners")
    out, seen = [], set()
    for item in body["owners"]:
        if not isinstance(item, dict) or set(item) != {"owner", "name", "kind"}:
            raise invalid("owners")
        if not (isinstance(item["owner"], str) and OWNER_ID.fullmatch(item["owner"])) or item["owner"] in seen:
            raise invalid("owners.owner")
        if not is_text(item["name"], max_len=200):
            raise invalid("owners.name")
        if item["kind"] not in OWNER_KINDS:
            raise invalid("owners.kind")
        seen.add(item["owner"])
        out.append({"owner": item["owner"], "name": item["name"], "kind": item["kind"]})
    return out


GLOSSARY_KEYS = {"term", "kind", "label", "other_names", "definition", "domain", "fibo_iri", "describes_person"}


def check_glossary(body: object) -> list[dict]:
    if not isinstance(body, dict) or set(body) != {"terms"} or not isinstance(body["terms"], list):
        raise invalid("terms")
    out, seen = [], set()
    for item in body["terms"]:
        if not isinstance(item, dict) or set(item) != GLOSSARY_KEYS:
            raise invalid("terms")
        if not (isinstance(item["term"], str) and TERM.fullmatch(item["term"])) or item["term"] in seen:
            raise invalid("terms.term")
        if item["kind"] not in TERM_KINDS:
            raise invalid("terms.kind")
        if not is_text(item["label"], max_len=300):
            raise invalid("terms.label")
        if not is_text_list(item["other_names"]):
            raise invalid("terms.other_names")
        if not is_text(item["definition"], max_len=4000):
            raise invalid("terms.definition")
        if not is_text(item["domain"], max_len=100):
            raise invalid("terms.domain")
        fibo = item["fibo_iri"]
        if fibo is not None and not (is_text(fibo, max_len=500) and fibo.startswith(("http://", "https://"))):
            raise invalid("terms.fibo_iri")
        if fibo is not None and item["kind"] != "class":
            raise invalid("terms.fibo_iri")  # 5.1: always null for a term that is not a class
        if not isinstance(item["describes_person"], bool):
            raise invalid("terms.describes_person")
        seen.add(item["term"])
        out.append({name: item[name] for name in GLOSSARY_KEYS})
    return out


def term_view(row: dict) -> dict:
    return {
        "term": row["term"], "kind": row["kind"], "label": row["label"], "other_names": list(row["other_names"]),
        "definition": row["definition"], "domain": row["domain"], "fibo_iri": row["fibo_iri"],
        "describes_person": row["describes_person"],
    }


def term_matches(row: dict, needle: str) -> bool:
    """5.9: a case-insensitive match in term, label, other_names or definition."""
    needle = needle.casefold()
    texts = [row["term"], row["label"], row["definition"], *row["other_names"]]
    return any(needle in text.casefold() for text in texts)


def owner_view(row: dict) -> dict:
    return {"owner": row["owner"], "name": row["name"], "kind": row["kind"]}


# ------------------------------------------------------------------ 5.2 products: the body


PRODUCT_KEYS = {
    "family", "name", "owner", "contract", "contract_version", "residency", "synthetic", "records_availability",
    "wall_rule", "walls", "core_graphs", "lineage_inputs", "public_approved_by", "freshness_target_seconds",
}


def check_wall_rule(rule: object) -> dict:
    """The `walls` rule of product.yaml (generated-layout.md, 3.4). There is no default."""
    if not isinstance(rule, dict) or "kind" not in rule:
        raise invalid("wall_rule")
    kind = rule["kind"]
    if kind == "none" and set(rule) == {"kind"}:
        return {"kind": "none"}
    if kind == "constant" and set(rule) == {"kind", "walls"} and is_text_list(rule["walls"], pattern=WALL_ID) \
            and rule["walls"]:
        return {"kind": "constant", "walls": sorted(rule["walls"])}
    if kind == "column" and set(rule) == {"kind", "column", "wall_key"} \
            and isinstance(rule["column"], str) and COLUMN.fullmatch(rule["column"]) and rule["wall_key"] in WALL_KEYS:
        return {"kind": "column", "column": rule["column"], "wall_key": rule["wall_key"]}
    if kind == "rows" and set(rule) == {"kind", "column"} and isinstance(rule["column"], str) \
            and COLUMN.fullmatch(rule["column"]):
        return {"kind": "rows", "column": rule["column"]}
    raise invalid("wall_rule")


@functools.lru_cache(maxsize=1)
def _odcs_validator():
    import jsonschema

    with open(ODCS_SCHEMA, "rb") as handle:
        schema = json.loads(handle.read().decode("utf-8"))
    return jsonschema.Draft201909Validator(schema)


def odcs_problem(contract: object) -> bool:
    """True if the document is not an ODCS 3.2 data contract."""
    if not isinstance(contract, dict):
        return True
    return next(iter(_odcs_validator().iter_errors(contract)), None) is not None


def check_product(product_id: str, body: object) -> dict:
    """The shape of a registration (5.2). Returns the product as it will be stored. The first
    field that is missing or wrong is named in the 422 validation_failed."""
    if not isinstance(product_id, str) or not PRODUCT_ID.fullmatch(product_id):
        raise invalid("product_id")
    if not isinstance(body, dict):
        raise invalid()
    for name in sorted(PRODUCT_KEYS, key=_FIELD_ORDER.index):
        if name not in body:
            raise invalid(name)
    if set(body) - PRODUCT_KEYS:
        raise IfpError(422, "validation_failed", "The request has a field this route does not take.")
    if body["family"] not in FAMILIES or product_id.split(".", 1)[0] != body["family"]:
        raise invalid("family")
    if not is_text(body["name"], max_len=300):
        raise invalid("name")
    if not (isinstance(body["owner"], str) and OWNER_ID.fullmatch(body["owner"])):
        raise invalid("owner")
    if not is_text(body["contract_version"], max_len=50):
        raise invalid("contract_version")
    if body["residency"] not in RESIDENCIES:
        raise invalid("residency")
    for name in ("synthetic", "records_availability"):
        if not isinstance(body[name], bool):
            raise invalid(name)
    rule = check_wall_rule(body["wall_rule"])
    walls = body["walls"]
    if not is_text_list(walls, pattern=WALL_ID) or walls != sorted(walls):
        raise invalid("walls")
    if rule["kind"] == "none" and walls:
        raise invalid("walls")  # behind no wall: no walls
    if rule["kind"] == "constant" and walls != rule["walls"]:
        raise invalid("walls")  # a constant rule gives exactly its set
    if not is_text_list(body["core_graphs"], pattern=NAME_TEXT):
        raise invalid("core_graphs")
    inputs = body["lineage_inputs"]
    if not is_text_list(inputs, pattern=PRODUCT_ID) or product_id in inputs:
        raise invalid("lineage_inputs")
    approved = body["public_approved_by"]
    if approved is not None and not is_text(approved, max_len=200):
        raise invalid("public_approved_by")
    target = body["freshness_target_seconds"]
    if not is_whole(target) or not 0 < target <= 2_147_483_647:
        raise invalid("freshness_target_seconds")
    contract = body["contract"]
    if odcs_problem(contract):
        raise invalid("contract")  # not an ODCS 3.2 document (CAT-02)
    if contract.get("id") != product_id:
        raise invalid("contract")  # 5.2: the path id equals the contract's product id
    if contract.get("version") != body["contract_version"]:
        raise invalid("contract_version")
    return {
        "product_id": product_id, "family": body["family"], "name": body["name"], "owner": body["owner"],
        "contract": contract, "contract_version": body["contract_version"], "residency": body["residency"],
        "synthetic": body["synthetic"], "records_availability": body["records_availability"], "wall_rule": rule,
        "walls": list(walls), "core_graphs": list(body["core_graphs"]), "lineage_inputs": list(inputs),
        "public_approved_by": approved, "freshness_target_seconds": target,
    }


# The order in which missing fields are named: the order of the contract's table.
_FIELD_ORDER = [
    "family", "name", "owner", "contract", "contract_version", "residency", "synthetic", "records_availability",
    "wall_rule", "walls", "core_graphs", "lineage_inputs", "public_approved_by", "freshness_target_seconds",
]


# ------------------------------------------------------------------ 5.2 products: the barriers


def strength(rule: dict) -> int:
    """The strength class of a wall rule (generated-layout.md, 3.4)."""
    return {"none": 0, "constant": 1, "column": 2, "rows": 3}[rule["kind"]]


def not_weaker(rule: dict, input_rule: dict) -> bool:
    """Rule 1 of generated-layout.md, 3.4: a derived product may not be weaker than an input."""
    have, need = strength(rule), strength(input_rule)
    if need == 0:
        return True
    if need == 1:
        return (have == 1 and set(rule["walls"]) >= set(input_rule["walls"])) or have in (2, 3)
    if need == 2:
        return (have == 2 and rule["wall_key"] == input_rule["wall_key"]) or have == 3
    return have == 3


def check_registration(product: dict, *, owner_known: bool, input_rules: dict[str, dict | None],
                       region: str) -> None:
    """The checks catalog-api makes itself (5.2), in the order of the contract's table.
    `input_rules`: the wall rule of each registered input; None for an input not registered."""
    if not owner_known:
        raise invalid("owner")
    if any(input_rules.get(name) is None for name in product["lineage_inputs"]):
        raise IfpError(422, "lineage_input_unknown", "A product this one is derived from is not registered.")
    for name in product["lineage_inputs"]:
        if not not_weaker(product["wall_rule"], input_rules[name]):
            raise IfpError(422, "weaker_wall_rule",
                           "The wall rule of this product is weaker than the rule of a product it is derived from.")
    if product["family"] == "internal" and product["wall_rule"]["kind"] == "none" \
            and not product["public_approved_by"]:
        raise IfpError(422, "public_approval_missing",
                       "An internal product behind no wall needs a named approval to be public.")
    if product["residency"] not in ("GLOBAL", region):
        raise IfpError(422, "wrong_residency", "This product may not be stored in this cell.")


def same_registration(stored: dict, product: dict) -> bool:
    """True if a registration changes nothing (5.2: the same body again changes nothing)."""
    keys = [name for name in product if name != "freshness_target_seconds"]
    if any(_plain(stored[name]) != _plain(product[name]) for name in keys):
        return False
    return stored["freshness_target_seconds"] == product["freshness_target_seconds"]


def _plain(value):
    return json.loads(json.dumps(value, sort_keys=True, default=str))


# ------------------------------------------------------------------ 5.3 lineage


def check_dataset(item: object, cell: str) -> str:
    if not isinstance(item, dict) or set(item) != {"namespace", "name"} or item["namespace"] != f"ifp.{cell}":
        raise invalid("inputs")
    name = item["name"]
    if not isinstance(name, str) or dataset_kind(name, cell) is None:
        raise invalid("inputs")
    return name


def dataset_kind(name: str, cell: str) -> tuple[str, str] | None:
    """('product', <id>), ('landing', <id>) or ('build', '<projection>/<wall scope>'); None if
    the name is not one of the three forms of 5.3."""
    kind, _, rest = name.partition(":")
    if kind == "product" and PRODUCT_ID.fullmatch(rest):
        return "product", rest
    if kind == "landing":
        product, _, file_name = rest.partition("/")
        if PRODUCT_ID.fullmatch(product) and FILE_NAME.fullmatch(file_name):
            return "landing", product
    if kind == "build":
        projection, _, scope = rest.partition("/")
        if PROJECTION.fullmatch(projection) and re.fullmatch(rf"{cell}-[a-z0-9_]{{1,40}}", scope):
            return "build", rest
    return None


def check_lineage_event(body: object, cell: str) -> dict:
    """The OpenLineage run event of 5.3, checked. Returns the row to store, without walls."""
    if not isinstance(body, dict):
        raise invalid()
    for name in ("eventType", "eventTime", "run", "job", "inputs", "outputs", "producer", "schemaURL"):
        if name not in body:
            raise invalid(name)
    if body["eventType"] not in EVENT_TYPES:
        raise invalid("eventType")
    moment = parse_ts(body["eventTime"])
    if moment is None:
        raise invalid("eventTime")
    run = body["run"]
    if not isinstance(run, dict) or not isinstance(run.get("runId"), str):
        raise invalid("run.runId")
    try:
        run_id = str(uuid.UUID(run["runId"]))
    except ValueError:
        raise invalid("run.runId") from None
    if run_id != run["runId"].lower():
        raise invalid("run.runId")
    facets = run.get("facets", {})
    if not isinstance(facets, dict):
        raise invalid("run.facets")
    extra_walls: list[str] = []
    if "ifp_walls" in facets:
        facet = facets["ifp_walls"]
        if not isinstance(facet, dict) or not is_text_list(facet.get("walls"), pattern=WALL_ID):
            raise invalid("run.facets.ifp_walls.walls")
        extra_walls = list(facet["walls"])
    job = body["job"]
    if not isinstance(job, dict) or job.get("namespace") != f"ifp.{cell}":
        raise invalid("job.namespace")
    job_name = job.get("name")
    if not isinstance(job_name, str) or not _job_name_ok(job_name, cell):
        raise invalid("job.name")
    datasets = {}
    for side in ("inputs", "outputs"):
        if not isinstance(body[side], list) or len(body[side]) > 500:
            raise invalid(side)
        try:
            datasets[side] = [check_dataset(item, cell) for item in body[side]]
        except IfpError:
            raise invalid(side) from None
    for name in ("producer", "schemaURL"):
        if not is_text(body[name], max_len=500):
            raise invalid(name)
    return {
        "event_id": f"{run_id}:{body['eventType']}", "event_time": moment, "event_type": body["eventType"],
        "job_name": job_name, "run_id": run_id, "inputs": datasets["inputs"], "outputs": datasets["outputs"],
        "extra_walls": extra_walls, "document": body,
    }


def _job_name_ok(name: str, cell: str) -> bool:
    if name.startswith("ingest."):
        return PRODUCT_ID.fullmatch(name[len("ingest."):]) is not None
    if name.startswith("build."):
        parts = name[len("build."):].split(".")
        return len(parts) == 2 and PROJECTION.fullmatch(parts[0]) is not None \
            and re.fullmatch(rf"{cell}-[a-z0-9_]{{1,40}}", parts[1]) is not None
    return False


def products_named(event: dict, cell: str) -> set[str]:
    """The registered products an event's walls come from: every product: dataset and the
    product of every landing: dataset (a landing file holds that product's rows)."""
    named = set()
    for name in [*event["inputs"], *event["outputs"]]:
        kind, value = dataset_kind(name, cell)
        if kind in ("product", "landing"):
            named.add(value)
    return named


def event_walls(event: dict, walls_of: dict[str, list[str]], cell: str) -> list[str]:
    """5.3: the union of the walls of the products named, plus the facet's walls. A product
    that is not registered: 422 dataset_unknown."""
    out = set(event["extra_walls"])
    for product in products_named(event, cell):
        if product not in walls_of:
            raise IfpError(422, "dataset_unknown", "The event names a data product that is not registered.")
        out.update(walls_of[product])
    return sorted(out)


def event_view(row: dict) -> dict:
    return {
        "event_id": row["event_id"], "event_time": ts(row["event_time"]), "event_type": row["event_type"],
        "job_name": row["job_name"], "run_id": row["run_id"], "inputs": list(row["inputs"]),
        "outputs": list(row["outputs"]), "walls": list(row["walls"]),
    }


def build_of(row: dict) -> tuple[str, str] | None:
    """(projection, wall scope) of a build's lineage event, from its build: output."""
    for name in row["outputs"]:
        if name.startswith("build:"):
            projection, _, scope = name[len("build:"):].partition("/")
            return projection, scope
    return None


# ------------------------------------------------------------------ 5.4, 5.5 quality and freshness


def check_quality(body: object) -> dict:
    keys = {"measured_at", "batch_id", "score", "checks_passed", "checks_failed", "target"}
    if not isinstance(body, dict):
        raise invalid()
    for name in ("measured_at", "batch_id", "score", "checks_passed", "checks_failed", "target"):
        if name not in body:
            raise invalid(name)
    if set(body) != keys:
        raise IfpError(422, "validation_failed", "The request has a field this route does not take.")
    moment = parse_ts(body["measured_at"])
    if moment is None:
        raise invalid("measured_at")
    if not (isinstance(body["batch_id"], str) and BATCH_ID.fullmatch(body["batch_id"])):
        raise invalid("batch_id")
    for name in ("score", "target"):
        if not (isinstance(body[name], str) and SCORE.fullmatch(body[name])):
            raise invalid(name)
    for name in ("checks_passed", "checks_failed"):
        if not is_whole(body[name]) or not 0 <= body[name] <= 2_147_483_647:
            raise invalid(name)
    return {
        "measured_at": moment, "batch_id": body["batch_id"], "score": decimal.Decimal(body["score"]),
        "checks_passed": body["checks_passed"], "checks_failed": body["checks_failed"],
        "target": decimal.Decimal(body["target"]),
    }


def quality_answer(product_id: str, row: dict) -> dict:
    return {
        "measured_at": ts(row["measured_at"]), "batch_id": row["batch_id"], "score": score_text(row["score"]),
        "checks_passed": row["checks_passed"], "checks_failed": row["checks_failed"],
        "target": score_text(row["target"]), "product_id": product_id,
    }


def check_freshness(body: object) -> tuple[datetime.datetime, datetime.datetime]:
    if not isinstance(body, dict):
        raise invalid()
    for name in ("last_loaded_at", "last_known_at"):
        if name not in body:
            raise invalid(name)
    if set(body) != {"last_loaded_at", "last_known_at"}:
        raise IfpError(422, "validation_failed", "The request has a field this route does not take.")
    loaded, known = parse_ts(body["last_loaded_at"]), parse_ts(body["last_known_at"])
    if loaded is None:
        raise invalid("last_loaded_at")
    if known is None:
        raise invalid("last_known_at")
    return loaded, known


def freshness_ok(target_seconds: int, last_loaded_at: datetime.datetime | None, now: datetime.datetime) -> bool:
    """5.5: now - last_loaded_at <= target_seconds; false while nothing was loaded."""
    if last_loaded_at is None:
        return False
    return (now - last_loaded_at).total_seconds() <= target_seconds


def freshness_answer(product_id: str, row: dict, now: datetime.datetime) -> dict:
    return {
        "product_id": product_id, "target_seconds": row["target_seconds"],
        "last_loaded_at": ts(row["last_loaded_at"]), "last_known_at": ts(row["last_known_at"]),
        "freshness_ok": freshness_ok(row["target_seconds"], row["last_loaded_at"], now),
    }


# ------------------------------------------------------------------ 5.6, 5.7 views of a product


def below_target(product: dict) -> bool:
    quality = product.get("newest_quality")
    return quality is not None and quality["score"] < quality["target"]


def is_stale(product: dict, now: datetime.datetime) -> bool:
    return not freshness_ok(product["freshness_target_seconds"], product.get("last_loaded_at"), now)


def product_view(product: dict, now: datetime.datetime, *, with_contract: bool = False) -> dict:
    """5.7. `product` is a stored product with owner_name, newest_quality (or None),
    freshness_target_seconds, last_loaded_at and last_known_at."""
    quality = product.get("newest_quality")
    loaded = product.get("last_loaded_at")
    view = {
        "product_id": product["product_id"], "family": product["family"], "name": product["name"],
        "owner": product["owner"], "owner_name": product["owner_name"],
        "contract_version": product["contract_version"], "residency": product["residency"],
        "synthetic": product["synthetic"], "records_availability": product["records_availability"],
        "wall_rule": product["wall_rule"], "walls": list(product["walls"]),
        "core_graphs": list(product["core_graphs"]), "lineage_inputs": list(product["lineage_inputs"]),
        "public_approved_by": product["public_approved_by"], "registered_at": ts(product["registered_at"]),
        "quality": None if quality is None else {
            "score": score_text(quality["score"]), "target": score_text(quality["target"]),
            "below_target": quality["score"] < quality["target"], "measured_at": ts(quality["measured_at"]),
            "checks_passed": quality["checks_passed"], "checks_failed": quality["checks_failed"],
        },
        "freshness": None if loaded is None else {
            "target_seconds": product["freshness_target_seconds"], "last_loaded_at": ts(loaded),
            "last_known_at": ts(product.get("last_known_at")),
            "freshness_ok": freshness_ok(product["freshness_target_seconds"], loaded, now),
        },
    }
    if with_contract:
        view["contract"] = product["contract"]
    return view


def stamp_view(product: dict, now: datetime.datetime) -> dict:
    """5.6: what a build copies about one source product."""
    quality = product.get("newest_quality")
    loaded = product.get("last_loaded_at")
    return {
        "data_product": product["product_id"], "owner": product["owner"],
        "quality_score": None if quality is None else score_text(quality["score"]),
        "quality_target": None if quality is None else score_text(quality["target"]),
        "freshness_target_seconds": product["freshness_target_seconds"],
        "last_loaded_at": ts(loaded),
        "freshness_ok": freshness_ok(product["freshness_target_seconds"], loaded, now),
        "synthetic": product["synthetic"], "records_availability": product["records_availability"],
        "last_batch_id": None if quality is None else quality["batch_id"],
        "walls": list(product["walls"]),
    }


# ------------------------------------------------------------------ 5.8 the lineage graph


def lineage_graph(start: str, products: dict[str, dict], depth: int, sees) -> dict:
    """Up and down the declared lineage, one step each way per depth level. A product the
    session may not see is left out, and the walk does not go through it: an edge is given only
    if both its ends are visible (5.8)."""
    downstream_of: dict[str, list[str]] = {}
    for product in products.values():
        for name in product["lineage_inputs"]:
            downstream_of.setdefault(name, []).append(product["product_id"])

    def walk(step) -> list[dict]:
        found: dict[str, int] = {}
        frontier = [start]
        for level in range(1, depth + 1):
            following = []
            for current in frontier:
                for name in sorted(step(current)):
                    if name == start or name in found or name not in products or not sees(products[name]["walls"]):
                        continue
                    found[name] = level
                    following.append(name)
            frontier = following
        return [{"product_id": name, "depth": level} for name, level in sorted(found.items(), key=lambda x: (x[1], x[0]))]

    return {
        "product_id": start,
        "upstream": walk(lambda name: products[name]["lineage_inputs"] if name in products else []),
        "downstream": walk(lambda name: downstream_of.get(name, [])),
    }


# ------------------------------------------------------------------ lists


def limit_of(values: dict) -> int:
    if "limit" not in values:
        return DEFAULT_LIMIT
    text = values["limit"]
    if not re.fullmatch(r"[0-9]{1,4}", text) or not 1 <= int(text) <= MAX_LIMIT:
        raise invalid("limit")
    return int(text)


def flag_of(values: dict, name: str) -> bool | None:
    if name not in values:
        return None
    if values[name] not in ("true", "false"):
        raise invalid(name)
    return values[name] == "true"


def encode_cursor(value) -> str:
    return base64.urlsafe_b64encode(json.dumps(value, separators=(",", ":")).encode("utf-8")).decode("ascii").rstrip("=")


def decode_cursor(text: str):
    try:
        padded = text + "=" * (-len(text) % 4)
        return json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
    except (ValueError, UnicodeError):
        raise invalid("cursor") from None


def page(items: list, key, values: dict) -> dict:
    """A page of a list ordered by `key` (ascending), after the cursor. The list is sorted here, in
    Python's order (code points), the order the cursor is compared in: the database's ORDER BY
    follows its collation, in which "ifp:assesses" comes before "ifp:Issuer"."""
    limit = limit_of(values)
    items = sorted(items, key=key)
    if "cursor" in values:
        after = decode_cursor(values["cursor"])
        if not isinstance(after, str):
            raise invalid("cursor")
        items = [item for item in items if key(item) > after]
    chosen = items[:limit]
    next_cursor = encode_cursor(key(chosen[-1])) if len(items) > limit else None
    return {"items": chosen, "next_cursor": next_cursor}
