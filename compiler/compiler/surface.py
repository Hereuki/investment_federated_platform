"""The two surfaces of a contract: one OpenAPI 3.1 document and one MCP tool list, with the same
operations and the same input schemas (generated-layout.md, 7.4; api/query-api.md, 5 and 6).
"""

from __future__ import annotations

from .common import DATETIME_PATTERN, DECIMAL_PATTERN, ENTITY_ID_PATTERN

OTHER_REGION = "__other_region"
SERIES_PATTERN = ENTITY_ID_PATTERN
NULLABLE_DATE = {"anyOf": [{"type": "string", "format": "date"}, {"type": "null"}]}


def parameter_schema(parameter: dict) -> dict:
    kind = parameter["type"]
    description = parameter.get("description")
    if kind == "entity":
        schema = {"pattern": ENTITY_ID_PATTERN, "type": "string"}
    elif kind == "string":
        schema = {"maxLength": int(parameter.get("max_length", 200)), "type": "string"}
    elif kind == "integer":
        schema = {"type": "integer"}
        for key in ("minimum", "maximum"):
            if key in parameter:
                schema[key] = parameter[key]
    elif kind == "decimal":
        schema = {"format": "decimal", "pattern": DECIMAL_PATTERN, "type": "string"}
    elif kind == "date":
        schema = {"format": "date", "type": "string"}
    elif kind == "dateTime":
        schema = {"format": "date-time", "pattern": DATETIME_PATTERN, "type": "string"}
    elif kind == "boolean":
        schema = {"type": "boolean"}
    else:  # enum
        schema = {"enum": list(parameter.get("values") or []), "type": "string"}
    if description:
        schema["description"] = " ".join(str(description).split())
    return schema


def input_schema(parameters: list) -> dict:
    return {
        "additionalProperties": False,
        "properties": {p["name"]: parameter_schema(p) for p in parameters},
        "required": [p["name"] for p in parameters if p.get("required")],
        "type": "object",
    }


def _platform_operations(profiles: list, classes: list) -> dict:
    """The input schema, summary and description of each platform operation (api/query-api.md, 6)."""
    return {
        "semantic_search": {
            "summary": "Search the build's text chunks by meaning.",
            "description": "Returns the chunks of the view nearest in meaning to the text, nearest first; each fact "
                           "names the entities the chunk is about.",
            "schema": {"additionalProperties": False, "properties": {
                "limit": {"default": 5, "maximum": 20, "minimum": 1, "type": "integer"},
                "profile": {"enum": sorted(profiles) + [None], "type": ["string", "null"],
                            "description": "A chunk profile of the projection, or null for all"},
                "subject_class": {"enum": sorted(f"ifp:{c}" for c in classes) + [None], "type": ["string", "null"],
                                  "description": "An ontology class of the contract, or null for all"},
                "text": {"maxLength": 500, "minLength": 1, "type": "string"}},
                "required": ["text"], "type": "object"},
            "kind": "envelope"},
        "series_at": {
            "summary": "Points of a series, as the build holds them.",
            "description": "Returns the points of one series of the view, newest first, within the optional dates.",
            "schema": {"additionalProperties": False, "properties": {
                "from": NULLABLE_DATE, "limit": {"default": 30, "maximum": 500, "minimum": 1, "type": "integer"},
                "series": {"pattern": SERIES_PATTERN, "type": "string"}, "to": NULLABLE_DATE},
                "required": ["series"], "type": "object"},
            "kind": "envelope"},
        "latest_value": {
            "summary": "The latest tick value of a series, labelled live.",
            "description": "Returns the latest value of one tick series. Only with the latest time pair.",
            "schema": {"additionalProperties": False, "properties": {
                "series": {"pattern": SERIES_PATTERN, "type": "string"}}, "required": ["series"], "type": "object"},
            "kind": "envelope"},
        "catalog_lookup": {
            "summary": "Facts about data products.",
            "description": "Returns catalog facts: a product, its quality, freshness or lineage, a glossary term, "
                           "the products below their quality target, or the products that are stale.",
            "schema": {"additionalProperties": False, "properties": {
                "kind": {"enum": ["data_product", "quality", "freshness", "lineage", "glossary_term",
                                  "quality_below_target", "stale"], "type": "string"},
                "product": {"type": ["string", "null"], "pattern": ENTITY_ID_PATTERN},
                "term": {"type": ["string", "null"], "pattern": "^ifp:[A-Za-z][A-Za-z0-9]*$"}},
                "required": ["kind"], "type": "object"},
            "kind": "envelope"},
        "request_build": {
            "summary": "Ask for a build for an earlier date.",
            "description": "Asks for a build of this view for the given as-of date and known-at moment. Calling "
                           "again with the same pair reports the progress.",
            "schema": {"additionalProperties": False, "properties": {
                "as_of": {"format": "date", "type": "string"},
                "known_at": {"format": "date-time", "pattern": DATETIME_PATTERN, "type": "string"}},
                "required": ["as_of", "known_at"], "type": "object"},
            "kind": "build_request"},
    }


def operations(contract_document: dict, templates: dict, projection: dict, classes: list,
               plan_vocab: dict | None = None) -> list[dict]:
    """[{name, summary, description, schema, kind, path}] in name order, both surfaces alike."""
    contract = contract_document["contract"]
    system = contract_document["caller"].get("kind") == "system"
    out = []
    for name in sorted(contract_document.get("operations") or []):
        spec = templates[name].spec
        schema = input_schema(spec.get("parameters") or [])
        summary = " ".join(str(spec.get("summary", "")).split())
        description = " ".join(str(spec.get("description", "")).split())
        out.append({"description": description, "kind": "envelope", "name": name, "path": f"/v1/{contract}/{name}",
                    "schema": schema, "summary": summary})
        if spec.get("aggregate") and spec.get("cross_region") is not False and not system:
            out.append({"description": f"The same total, asked of the other cell. {description}".strip(),
                        "kind": "envelope", "name": name + OTHER_REGION,
                        "path": f"/v1/{contract}/{name}/other-region", "schema": schema,
                        "summary": f"{summary} From the other cell."})
    platform = _platform_operations([c["profile"] for c in projection.get("chunks") or []], classes)
    if plan_vocab is not None:
        from ifp_common import query_plan as qp

        # docs/contracts/query-plans.md, 6: the schema and the words of the contract's vocabulary.
        platform["query_plan"] = {"summary": "Build a checked read-only query of this view when no other operation answers the question.",
                                  "description": qp.tool_description(plan_vocab).split(". ", 1)[1],
                                  "schema": qp.tool_schema(plan_vocab), "kind": "envelope"}
    for name in sorted(contract_document.get("platform_operations") or []):
        item = platform[name]
        out.append({"description": item["description"], "kind": item["kind"], "name": name,
                    "path": f"/v1/{contract}/{name}", "schema": item["schema"], "summary": item["summary"]})
    return sorted(out, key=lambda o: o["name"])


def tool_list(contract_document: dict, ops: list) -> dict:
    tools = [{"description": f"{o['summary']} {o['description']}".strip(), "inputSchema": o["schema"], "name": o["name"]}
             for o in ops]
    return {"contract": contract_document["contract"], "tools": tools, "version": str(contract_document["version"])}


def openapi(contract_document: dict, ops: list) -> dict:
    contract = contract_document["contract"]
    paths = {}
    for o in ops:
        if o["kind"] == "build_request":
            responses = {
                "200": {"description": "The build is live.", "content": {"application/json": {"schema": {"$ref": "#/components/schemas/BuildRequest"}}}},
                "202": {"description": "The build is not live yet.", "content": {"application/json": {"schema": {"$ref": "#/components/schemas/BuildRequest"}}}},
            }
        else:
            responses = {"200": {"description": "A signed envelope.",
                                 "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Envelope"}}}}}
        responses["default"] = {"description": "A refusal or an error.",
                                "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Error"}}}}
        operation = {"operationId": o["name"], "requestBody": {
            "content": {"application/json": {"schema": o["schema"]}}, "required": True},
            "responses": responses, "summary": o["summary"]}
        if o["description"]:
            operation["description"] = o["description"]
        paths[o["path"]] = {"post": operation}
    return {
        "components": {
            "schemas": {"BuildRequest": BUILD_REQUEST, "Envelope": ENVELOPE, "Error": ERROR},
            "securitySchemes": {"assertion": {"in": "header", "name": "X-IFP-Assertion", "type": "apiKey",
                                              "description": "The calling service's assertion (tokens.md, 1)"},
                                "session": {"bearerFormat": "JWT", "scheme": "bearer", "type": "http",
                                            "description": "The session token (tokens.md, 3)"}},
        },
        "info": {"title": f"IFP query API - contract {contract}", "version": str(contract_document["version"])},
        "openapi": "3.1.0",
        "paths": paths,
        "security": [{"assertion": [], "session": []}],
    }


# --- The shared schemas (tokens.md, section 4; README.md, 4.4; api/query-api.md, 6.4) ---------------

_SHA = {"pattern": "^sha256:[0-9a-f]{64}$", "type": "string"}
_TIME = {"pattern": DATETIME_PATTERN, "type": "string"}
_NULL_STRING = {"type": ["string", "null"]}

ERROR = {
    "additionalProperties": False,
    "properties": {"error": {
        "additionalProperties": False,
        "properties": {"audit_ref": {"pattern": "^evt_[0-9a-f]{32}$", "type": ["string", "null"]},
                       "code": {"pattern": "^[a-z][a-z0-9_]*$", "type": "string"},
                       "message": {"type": "string"}},
        "required": ["code", "message", "audit_ref"], "type": "object"}},
    "required": ["error"],
    "type": "object",
}

# From branch 45 (tokens.md 4.3 and 4.4; api/query-api.md 5.1): every envelope carries
# `completion` and `engine`, every fact `marks` and `provenance.walls`.
_MARKS = {"enum": [[], ["derived"], ["derived", "model-derived"]], "type": "array"}
_WALLS = {"anyOf": [{"type": "null"}, {"items": {"type": "string"}, "type": "array"}]}
_COMPLETION = {"anyOf": [{"type": "null"}, {
    "additionalProperties": False,
    "properties": {"reason": {"enum": [None, "budget", "node_cap"], "type": ["string", "null"]},
                   "state": {"enum": ["complete", "stopped"], "type": "string"},
                   "steps_reached": {"minimum": 0, "type": "integer"}},
    "required": ["state", "reason", "steps_reached"], "type": "object"}]}
_ENGINE = {"anyOf": [
    {"type": "null"},
    {"additionalProperties": False,
     "properties": {"gds": {"type": "string"}, "name": {"const": "neo4j", "type": "string"},
                    "seed": {"type": "integer"}, "slot": {"type": "string"}, "version": {"type": "string"}},
     "required": ["name", "version", "gds", "slot", "seed"], "type": "object"},
]}

FACT = {
    "additionalProperties": False,
    "properties": {
        "fact_id": {"pattern": "^env_[0-9a-f]{32}:[1-9][0-9]*$", "type": "string"},
        "live": {"type": "boolean"},
        "marks": _MARKS,
        "provenance": {
            "additionalProperties": False,
            "properties": {"data_product": _NULL_STRING, "freshness_ok": {"type": "boolean"},
                           "known_at": _NULL_STRING, "owner": _NULL_STRING,
                           "quality_score": {"pattern": "^[01]\\.[0-9]{3}$", "type": ["string", "null"]},
                           "synthetic": {"type": "boolean"}, "valid_from": _NULL_STRING, "valid_to": _NULL_STRING,
                           "walls": _WALLS},
            "required": ["data_product", "owner", "valid_from", "valid_to", "known_at", "quality_score",
                         "freshness_ok", "synthetic", "walls"],
            "type": "object"},
        "statement": {"type": "string"},
        "subject": {"additionalProperties": False,
                    "properties": {"class": _NULL_STRING, "id": _NULL_STRING, "label": _NULL_STRING},
                    "required": ["class", "id", "label"], "type": "object"},
        "values": {"additionalProperties": {"type": ["string", "integer", "boolean", "null"]}, "type": "object"},
    },
    "required": ["fact_id", "statement", "subject", "values", "provenance", "live", "marks"],
    "type": "object",
}

ENVELOPE = {
    "additionalProperties": False,
    "properties": {
        "body": {
            "additionalProperties": False,
            "properties": {
                "audit_ref": {"pattern": "^evt_[0-9a-f]{32}$", "type": "string"},
                "build": {"anyOf": [{"type": "null"}, {
                    "additionalProperties": False,
                    "properties": {"build_id": {"pattern": "^b_[0-9a-f]{32}$", "type": "string"}, "built_at": _TIME,
                                   "manifest_ref": _SHA, "projection": {"type": "string"},
                                   "resident": {"type": "boolean"}, "synthetic": {"type": "boolean"},
                                   "wall_scope": {"type": "string"}},
                    "required": ["build_id", "manifest_ref", "projection", "wall_scope", "synthetic", "resident",
                                 "built_at"],
                    "type": "object"}]},
                "cell": {"enum": ["eu", "us"], "type": "string"},
                "completion": _COMPLETION,
                "engine": _ENGINE,
                "envelope_id": {"pattern": "^env_[0-9a-f]{32}$", "type": "string"},
                "facts": {"items": FACT, "type": "array"},
                "issued_at": _TIME,
                "kind": {"enum": ["graph", "traversal", "algorithm", "search", "series", "live", "catalog", "aggregate"],
                         "type": "string"},
                "operation": {"additionalProperties": False,
                              "properties": {"contract": {"type": "string"}, "name": {"type": "string"},
                                             "surface": {"enum": ["rest", "mcp"], "type": "string"},
                                             "template_version": {"type": "string"}},
                              "required": ["contract", "name", "template_version", "surface"], "type": "object"},
                "origin": {"anyOf": [{"type": "null"}, {
                    "additionalProperties": False,
                    "properties": {"audit_ref": {"type": "string"}, "cell": {"type": "string"},
                                   "envelope_id": {"type": "string"}, "kid": {"type": "string"},
                                   "region": {"type": "string"}, "signer": {"type": "string"}},
                    "required": ["cell", "region", "envelope_id", "signer", "kid", "audit_ref"], "type": "object"}]},
                "region": {"enum": ["EU", "US"], "type": "string"},
                "run_id": _NULL_STRING,
                "session_id": {"type": "string"},
                "signer": {"enum": ["query-api", "steward-query", "systems-query", "xregion-query"], "type": "string"},
                "time_pair": {"additionalProperties": False,
                              "properties": {"as_of": {"format": "date", "type": "string"}, "known_at": _TIME,
                                             "mode": {"enum": ["latest", "fixed"], "type": "string"}},
                              "required": ["mode", "as_of", "known_at"], "type": "object"},
                "truncated": {"type": "boolean"},
                "versions": {"additionalProperties": False,
                             "properties": {"contract": {"type": "string"}, "mapping": _SHA,
                                            "ontology": {"type": "string"}, "policy": _SHA, "release": _SHA},
                             "required": ["contract", "ontology", "mapping", "policy", "release"], "type": "object"},
                "withheld": {"additionalProperties": False,
                             "properties": {"items_outside_view": {"minimum": 0, "type": "integer"},
                                            "standing_restriction_notice": {"type": "boolean"}},
                             "required": ["items_outside_view", "standing_restriction_notice"], "type": "object"},
            },
            "required": ["envelope_id", "kind", "cell", "region", "signer", "issued_at", "session_id", "run_id",
                         "audit_ref", "operation", "build", "time_pair", "versions", "facts", "withheld", "truncated",
                         "origin", "completion", "engine"],
            "type": "object"},
        "sig": {"additionalProperties": False,
                "properties": {"alg": {"const": "EdDSA", "type": "string"}, "kid": {"type": "string"},
                               "value": {"pattern": "^[A-Za-z0-9_-]+$", "type": "string"}},
                "required": ["alg", "kid", "value"], "type": "object"},
    },
    "required": ["body", "sig"],
    "type": "object",
}

BUILD_REQUEST = {
    "additionalProperties": False,
    "properties": {
        "audit_ref": {"pattern": "^evt_[0-9a-f]{32}$", "type": "string"},
        "build_id": {"pattern": "^b_[0-9a-f]{32}$", "type": ["string", "null"]},
        "projection": {"type": "string"},
        "refusal_code": _NULL_STRING,
        "request_id": {"pattern": "^req_[0-9a-f]{32}$", "type": "string"},
        "status": {"enum": ["queued", "claimed", "done", "failed", "refused"], "type": "string"},
        "time_pair": {"additionalProperties": False,
                      "properties": {"as_of": {"format": "date", "type": "string"}, "known_at": _TIME,
                                     "mode": {"const": "fixed", "type": "string"}},
                      "required": ["mode", "as_of", "known_at"], "type": "object"},
        "wall_scope": {"type": "string"},
    },
    "required": ["request_id", "status", "projection", "wall_scope", "time_pair", "build_id", "refusal_code",
                 "audit_ref"],
    "type": "object",
}


def parity_problems(document: dict, tools: dict) -> list[tuple[str, str]]:
    """surface_parity: the operationIds equal the tool names and each pair has the same input schema."""
    rest = {}
    for path, item in document.get("paths", {}).items():
        operation = item.get("post") or {}
        rest[operation.get("operationId")] = operation["requestBody"]["content"]["application/json"]["schema"]
    mcp = {tool["name"]: tool["inputSchema"] for tool in tools.get("tools") or []}
    out = []
    for name in sorted(set(rest) ^ set(mcp)):
        out.append(("surface_parity", f"{name} is in {'the OpenAPI document' if name in rest else 'the MCP tool list'} only"))
    for name in sorted(set(rest) & set(mcp)):
        if rest[name] != mcp[name]:
            out.append(("surface_parity", f"{name}: the OpenAPI input schema differs from the MCP input schema"))
    return out
