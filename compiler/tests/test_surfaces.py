"""OpenAPI documents and MCP tool lists (7.4): CMP-10, CMP-11, CMP-22."""

from __future__ import annotations

import json

import pytest
from openapi_spec_validator import validate as validate_openapi

from conftest import ROOT, doc

CONTRACTS = ("research", "risk", "client", "trading", "ops", "sys-sample-dashboard")


def _rest(document: dict) -> dict:
    out = {}
    for path, item in document["paths"].items():
        operation = item["post"]
        out[operation["operationId"]] = (path, operation["requestBody"]["content"]["application/json"]["schema"])
    return out


@pytest.mark.parametrize("contract", CONTRACTS)
def test_cmp10_openapi_operations_equal_mcp_tools(real, contract):
    """CMP-10 (design 5.2): identical names, parameters and input schemas."""
    document = doc(real, f"openapi/{contract}.openapi.json")
    tools = doc(real, f"mcp/{contract}.tools.json")
    rest = _rest(document)
    mcp = {tool["name"]: tool["inputSchema"] for tool in tools["tools"]}
    assert set(rest) == set(mcp)
    for name, (_, schema) in rest.items():
        assert schema == mcp[name], name
    assert tools["contract"] == contract


@pytest.mark.parametrize("contract", CONTRACTS)
def test_cmp10_the_surface_holds_exactly_the_contracts_operations(real, contract):
    compiled = doc(real, f"contracts/{contract}.json")
    names = {o["name"] for o in compiled["operations"]} | set(compiled["platform_operations"])
    names |= {o["name"] + "__other_region" for o in compiled["operations"]
              if o["aggregate"] and o.get("cross_region") is not False and compiled["caller"]["kind"] == "agent"}
    rest = _rest(doc(real, f"openapi/{contract}.openapi.json"))
    assert set(rest) == names
    for name, (path, _) in rest.items():
        if name.endswith("__other_region"):
            assert path == f"/v1/{contract}/{name[:-len('__other_region')]}/other-region"
        else:
            assert path == f"/v1/{contract}/{name}"


@pytest.mark.parametrize("contract", CONTRACTS)
def test_cmp11_every_openapi_document_is_valid_openapi_31(real, contract):
    """CMP-11: validated against the OpenAPI 3.1 schema (offline, in this image)."""
    document = doc(real, f"openapi/{contract}.openapi.json")
    assert document["openapi"] == "3.1.0"
    assert document["info"]["title"] == f"IFP query API - contract {contract}"
    validate_openapi(document)


def test_cmp11_the_check_bites():
    from openapi_spec_validator.validation.exceptions import OpenAPIValidationError

    with pytest.raises(OpenAPIValidationError):
        validate_openapi({"openapi": "3.1.0", "info": {"title": "x"}, "paths": {"/a": {"post": {"responses": 7}}}})


def test_parameter_schemas_follow_the_encoders(real):
    tools = {t["name"]: t["inputSchema"] for t in doc(real, "mcp/risk.tools.json")["tools"]}
    assert tools["fund_holding_weight"]["properties"]["fund"]["pattern"] == "^[A-Za-z0-9._-]{1,64}$"
    assert tools["fund_holding_weight"]["required"] == ["fund", "instrument"]
    assert tools["fund_holding_weight"]["additionalProperties"] is False
    assert tools["holding_totals"]["properties"] == {} and tools["holding_totals__other_region"] == tools["holding_totals"]
    search = tools["semantic_search"]["properties"]
    assert search["text"] == {"maxLength": 500, "minLength": 1, "type": "string"}
    assert "holding_summary" in search["profile"]["enum"] and None in search["profile"]["enum"]
    assert "ifp:Holding" in search["subject_class"]["enum"]
    assert tools["request_build"]["required"] == ["as_of", "known_at"]


def test_envelope_and_error_schemas_are_written_out(real):
    schemas = doc(real, "openapi/risk.openapi.json")["components"]["schemas"]
    body = schemas["Envelope"]["properties"]["body"]
    assert {"envelope_id", "kind", "facts", "withheld", "origin", "build", "versions", "completion",
            "engine"} <= set(body["required"])
    # api/query-api.md 5.1 and tokens.md 4.3/4.4, from branch 45
    assert {"traversal", "algorithm"} <= set(body["properties"]["kind"]["enum"])
    fact = body["properties"]["facts"]["items"]
    assert "marks" in fact["required"] and "walls" in fact["properties"]["provenance"]["required"]
    assert fact["properties"]["marks"]["enum"] == [[], ["derived"], ["derived", "model-derived"]]
    assert schemas["Error"]["required"] == ["error"]
    assert set(schemas["Error"]["properties"]["error"]["required"]) == {"code", "message", "audit_ref"}


def test_the_example_of_tokens_md_is_a_valid_envelope(real):
    """The complete example of tokens.md, 4.5, passes the generated Envelope schema."""
    import jsonschema

    schema = doc(real, "openapi/risk.openapi.json")["components"]["schemas"]["Envelope"]
    validator = jsonschema.Draft202012Validator(schema)
    validator.validate(TOKENS_EXAMPLE)
    broken = {"body": dict(TOKENS_EXAMPLE["body"], facts=[{"fact_id": "x"}]), "sig": TOKENS_EXAMPLE["sig"]}
    assert list(validator.iter_errors(broken))
    # The same answer on Neo4j, and the traversal of tokens.md 4.5 (its fields merged into the example).
    body = TOKENS_EXAMPLE["body"]
    neo4j = dict(body, engine={"name": "neo4j", "version": "5.26.35", "gds": "2.13.16", "slot": "neo4j-slot-03",
                               "seed": 42})
    validator.validate({"body": neo4j, "sig": TOKENS_EXAMPLE["sig"]})
    traversal = dict(neo4j, kind="traversal", completion={"state": "stopped", "reason": "budget", "steps_reached": 3},
                     facts=[dict(body["facts"][0], marks=["derived"],
                                 provenance=dict(body["facts"][0]["provenance"], walls=[]))])
    validator.validate({"body": traversal, "sig": TOKENS_EXAMPLE["sig"]})
    # What the schema refuses: an envelope made before branch 45, a Neo4j engine without its seed, an
    # Ontop engine with a GDS version, a mark that 4.4 does not name, a completion state not in 4.3.
    old = {k: v for k, v in body.items() if k not in ("completion", "engine")}
    for wrong in (old, dict(neo4j, engine=dict(neo4j["engine"], seed=None)),
                  dict(body, engine=dict(body["engine"], gds="2.13.16")),
                  dict(body, facts=[dict(body["facts"][0], marks=["model-derived"])]),
                  dict(traversal, completion=dict(traversal["completion"], state="partial"))):
        assert list(validator.iter_errors({"body": wrong, "sig": TOKENS_EXAMPLE["sig"]})), wrong
    # The query API's own checker (the subset the compiler writes, generated-layout.md 7.4) agrees.
    from importlib import util
    path = ROOT / "services" / "query-api" / "app" / "schema.py"
    if path.is_file():
        spec = util.spec_from_file_location("qa_schema", path)
        checker = util.module_from_spec(spec)
        spec.loader.exec_module(checker)
        assert checker.errors(schema, {"body": traversal, "sig": TOKENS_EXAMPLE["sig"]}) == []
        assert checker.errors(schema, {"body": old, "sig": TOKENS_EXAMPLE["sig"]})


# The complete example of docs/contracts/tokens.md, section 4.5 (docs/ is not in the image), in its
# form from branch 45: `completion`, `engine` (Ontop until branch 54), `marks` and `provenance.walls`.
TOKENS_EXAMPLE = {
    "body": {
        "envelope_id": "env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e", "kind": "graph", "cell": "eu", "region": "EU",
        "signer": "query-api", "issued_at": "2026-12-21T09:15:02Z", "session_id": "ses_0b6e1f4a9c2d4e7f8a1b3c5d7e9f0a2b",
        "run_id": "run_3c9a7e1b5d2f4a6c8e0b1d3f5a7c9e1b", "audit_ref": "evt_9e8d7c6b5a4f3e2d1c0b9a8f7e6d5c4b",
        "operation": {"contract": "risk", "name": "fund_holding_weight", "template_version": "1.0.0", "surface": "rest"},
        "build": {"build_id": "b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e",
                  "manifest_ref": "sha256:1f0e9d8c7b6a5f4e3d2c1b0a9f8e7d6c5b4a3f2e1d0c9b8a7f6e5d4c3b2a1f0e",
                  "projection": "risk", "wall_scope": "eu-m001", "synthetic": True, "resident": True,
                  "built_at": "2026-12-21T08:40:11Z"},
        "time_pair": {"mode": "latest", "as_of": "2026-12-21", "known_at": "2026-12-21T08:40:11Z"},
        "versions": {"contract": "1.0.0", "ontology": "1.0.0",
                     "mapping": "sha256:aa11bb22cc33dd44ee55ff6600112233445566778899aabbccddeeff00112233",
                     "policy": "sha256:bb22cc33dd44ee55ff6600112233445566778899aabbccddeeff0011223344aa",
                     "release": "sha256:cc33dd44ee55ff6600112233445566778899aabbccddeeff0011223344aabb22"},
        "facts": [{
            "fact_id": "env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e:1",
            "statement": "Aurora Global Equity Fund holds Cobalt Semiconductors Inc ordinary shares at a weight of 4.5%.",
            "subject": {"class": "ifp:Holding", "id": "HLD-PRT-FND-GL-0001-INS-GL-0003",
                        "label": "Aurora Global Equity Fund / Cobalt Semiconductors Inc"},
            "values": {"fund": "FND-GL-0001", "instrument": "INS-GL-0003", "weight_pct": "4.5"},
            "provenance": {"data_product": "reference.fund_holdings", "owner": "reference-data",
                           "valid_from": "2026-09-30", "valid_to": None, "known_at": "2026-09-30T18:00:00Z",
                           "quality_score": "1.000", "freshness_ok": True, "synthetic": True, "walls": None},
            "live": False, "marks": []}],
        "withheld": {"items_outside_view": 117, "standing_restriction_notice": False},
        "truncated": False,
        "origin": None,
        "completion": None,
        "engine": {"name": "ontop", "version": "5.5.0", "gds": None, "slot": "ontop-slot-03", "seed": None},
    },
    "sig": {"alg": "EdDSA", "kid": "eu.query-api.envelope",
            "value": "Zm9yLWlsbHVzdHJhdGlvbi1vbmx5LW5vdC1hLXJlYWwtc2lnbmF0dXJlLXZhbHVlLXBhZGRlZC10by02NC1ieXRlcw"},
}


def test_cmp22_a_system_contract_compiles_to_its_own_document(real):
    """CMP-22 (fix G1): its own OpenAPI document, its contract's operations only, the no-wall scope."""
    document = doc(real, "openapi/sys-sample-dashboard.openapi.json")
    assert sorted(document["paths"]) == ["/v1/sys-sample-dashboard/fund_regulation",
                                         "/v1/sys-sample-dashboard/funds_by_domicile"]
    compiled = doc(real, "contracts/sys-sample-dashboard.json")
    assert compiled["caller"] == {"kind": "system", "system": "sample-dashboard"}
    assert compiled["agent"] is None and compiled["max_steps"] is None and compiled["description"] is None
    assert compiled["display_name"] == "Sample dashboard"
    assert compiled["terms"] == doc(real, "contracts/ops.json")["terms"]
    assert compiled["platform_operations"] == []
    policy = doc(real, "policy/data.json")["ifp"]
    assert policy["contracts"]["sys-sample-dashboard"]["purpose"] == "system_integration"
    assert policy["purposes"]["system_integration"] == {"session_kind": "system"}


def test_a_total_that_stays_in_its_cell_has_no_other_region_form(real):
    """generated-layout.md 4.4 (branch 39): cross_region false keeps the counts of a view out of
    the other cell: the compiled contract and template say so, and no tool list holds their
    __other_region form; holding_totals keeps its form."""
    for contract, operation in (("research", "issuer_count"), ("research", "instrument_count"),
                                ("ops", "fund_count"), ("ops", "instrument_count")):
        compiled = json.loads(real.files[f"contracts/{contract}.json"])
        [entry] = [o for o in compiled["operations"] if o["name"] == operation]
        assert entry["aggregate"] is True and entry["cross_region"] is False
        assert json.loads(real.files[f"templates/{contract}/{operation}.json"])["cross_region"] is False
        tools = {t["name"] for t in json.loads(real.files[f"mcp/{contract}.tools.json"])["tools"]}
        assert operation in tools and operation + "__other_region" not in tools
    risk = {t["name"] for t in json.loads(real.files["mcp/risk.tools.json"])["tools"]}
    assert "holding_totals__other_region" in risk
