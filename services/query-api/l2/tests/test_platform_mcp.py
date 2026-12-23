"""Branch 26 on the real callees of ../../compose.test.yaml (levels L2 and L3): the MCP surface
with the official client, the platform operations on real builds (the real embedding server,
the real catalog), and the reserved fall-back QUERY_ENGINE=translated_sql. checks/l2.sh runs them
one marker at a time; see TESTPLAN.md."""

from __future__ import annotations

import copy
import json

import pytest

import lib
from app import schema
from ifp_common.envelope import verify_envelope


def code_of(response) -> str:
    return response.json()["error"]["code"]


def comparable(body: dict) -> dict:
    """The parity rule of api/query-api.md 5.2: equal except envelope_id, issued_at, audit_ref,
    the fact_id prefixes and operation.surface."""
    out = copy.deepcopy(body)
    for name in ("envelope_id", "issued_at", "audit_ref"):
        out.pop(name)
    out["operation"].pop("surface")
    for fact in out["facts"]:
        fact["fact_id"] = fact["fact_id"].split(":", 1)[1]
    return out


def envelope(response, session) -> dict:
    assert response.status_code == 200, response.text
    return verify_envelope(response.json(), lib.keyset(), signer="query-api", session_id=session["session"]["sid"])


# ------------------------------------------------------------------ MCP (QRY-18, QRY-19, cases 2, 3)


@pytest.mark.platform
def test_qry_19_case_2_rest_and_mcp_give_the_same_facts_with_the_official_client():
    session = lib.open_session()
    try:
        rest = envelope(lib.ask(session), session)
        result = lib.mcp_call(session, "factor_exposure_changes", {"portfolio": "PRT-EU-M001"})
        assert result.is_error is False
        body = verify_envelope(result.structured_content, lib.keyset(), signer="query-api",
                               session_id=session["session"]["sid"], run_id=session["session"]["run_id"])
        assert body["operation"]["surface"] == "mcp" and len(body["facts"]) == 8
        assert comparable(body) == comparable(rest)
        audit = lib.wait(lambda: lib.audit_rows("SELECT * FROM aud.event WHERE event_id = %s", (body["audit_ref"],)),
                         what="query.opened of the MCP call", timeout=30)[0]
        assert audit["event_type"] == "query.opened" and audit["fields"]["surface"] == "mcp"
        # a refusal after the credential checks is a tool result with the REST status
        refused = lib.mcp_call(session, "factor_exposure_changes", {"portfolio": "PRT-EU-M001", "region": "US"})
        assert refused.is_error is True
        assert refused.structured_content["status"] == 422
        assert refused.structured_content["error"]["code"] == "validation_failed"
    finally:
        lib.close_session(session["session"]["sid"])
    # after the session is closed: HTTP 401 session_closed, as on REST
    response = lib.mcp_raw(session, "tools/list")
    assert response.status_code == 401 and code_of(response) == "session_closed"
    assert response.headers["www-authenticate"].startswith('Bearer resource_metadata="http://query-api-eu:8000/')


@pytest.mark.platform
@pytest.mark.parametrize("agent,scope", [("research", "eu-public"), ("risk", "eu-m001"), ("client", "eu-m001"),
                                         ("trading", "eu-m001"), ("ops", "eu-public")])
def test_qry_18_case_3_the_tool_list_is_the_contract_and_its_rest_operations(agent, scope):
    session = lib.open_session(agent, scope)
    try:
        response = lib.mcp_raw(session, "tools/list")
        assert response.status_code == 200, response.text
        tools = response.json()["result"]["tools"]
        assert tools == json.load(open(f"/app/generated/mcp/{agent}.tools.json"))["tools"]
        document = json.load(open(f"/app/generated/openapi/{agent}.openapi.json"))
        rest = {item["post"]["operationId"]: item["post"]["requestBody"]["content"]["application/json"]["schema"]
                for item in document["paths"].values()}
        assert {t["name"]: t["inputSchema"] for t in tools} == rest
        contract = json.load(open(f"/app/generated/contracts/{agent}.json"))
        assert {t["name"] for t in tools if not t["name"].endswith("__other_region")} == (
            {op["name"] for op in contract["operations"]} | set(contract["platform_operations"]))
        other = "client" if agent != "client" else "risk"
        response = lib.mcp_raw(session, "tools/list", contract=other)
        assert response.status_code == 404 and code_of(response) == "not_found"
    finally:
        lib.close_session(session["session"]["sid"])


@pytest.mark.platform
def test_ars_09_the_research_search_over_mcp_and_over_rest_gives_the_same_facts():
    session = lib.open_session("research", "eu-public")
    try:
        arguments = {"text": "Halcyon Robotics suppliers", "limit": 5}
        rest = envelope(lib.ask(session, "semantic_search", arguments), session)
        result = lib.mcp_call(session, "semantic_search", arguments)
        assert result.is_error is False
        assert comparable(result.structured_content["body"]) == comparable(rest)
    finally:
        lib.close_session(session["session"]["sid"])


# ------------------------------------------------------------------ semantic_search (QRY-15, case 19, ARS-06)


def _search(agent: str, scope: str, text: str, limit: int = 20, **more) -> dict:
    session = lib.open_session(agent, scope)
    try:
        return envelope(lib.ask(session, "semantic_search", {"text": text, "limit": limit, **more}), session)
    finally:
        lib.close_session(session["session"]["sid"])


@pytest.mark.platform
def test_qry_15_a_search_for_the_m002_marker_in_m001_never_returns_it():
    text = "Okafor Family Office Mandate objective: capital preservation with income. WALLMARK-MEU002-P4X9"
    m001 = _search("client", "eu-m001", text)
    assert m001["kind"] == "search" and m001["facts"]
    assert "WALLMARK-MEU002" not in json.dumps(m001) and "Okafor" not in json.dumps(m001)
    m002 = _search("client", "eu-m002", text)  # the search works: in its own scope the chunk is found
    assert any("WALLMARK-MEU002-P4X9" in fact["statement"] for fact in m002["facts"][:3])


@pytest.mark.platform
def test_ars_06_the_public_build_has_no_deal_note_and_no_rl01_marker():
    text = "Project WALLMARK-RLEU01-D8T5: possible offer for Brightwater Utilities plc"
    public = _search("research", "eu-public", text)
    assert public["facts"] and "WALLMARK-RLEU01" not in json.dumps(public)
    assert not [f for f in public["facts"] if f["values"]["profile"] == "deal_note"]
    rl01 = _search("research", "eu-rl01", text, profile="deal_note")
    assert any("WALLMARK-RLEU01-D8T5" in fact["statement"] for fact in rl01["facts"][:2])


@pytest.mark.platform
def test_embedding_case_11_relevance_on_the_demo_data():
    """api/embedding.md case 11: 'Halcyon Robotics suppliers' returns a chunk about ISS-GL-0042
    among the first five in scope eu-public."""
    body = _search("research", "eu-public", "Halcyon Robotics suppliers", limit=5)
    assert any("issuer/ISS-GL-0042" in fact["values"]["refs"].split() for fact in body["facts"]), body["facts"]
    similarities = [float(f["values"]["similarity"]) for f in body["facts"]]
    assert similarities == sorted(similarities, reverse=True) and all(0 <= s <= 1 for s in similarities)


@pytest.mark.platform
def test_case_19_a_restriction_removes_every_chunk_that_references_the_entities():
    entities = [{"class": "ifp:Issuer", "id": "ISS-GL-0042"}, {"class": "ifp:Instrument", "id": "INS-GL-0042"}]
    before = {agent: _search(agent, "eu-m001", "Halcyon Robotics", limit=20) for agent in ("risk", "client")}
    assert any("ISS-GL-0042" in f["values"]["refs"] or "INS-GL-0042" in f["values"]["refs"]
               for f in before["risk"]["facts"])
    restriction = lib.add_restriction(entities)
    try:
        for agent in ("risk", "client"):
            during = _search(agent, "eu-m001", "Halcyon Robotics", limit=20)
            assert during["facts"], agent
            for fact in during["facts"]:
                refs = fact["values"]["refs"].split()
                assert "issuer/ISS-GL-0042" not in refs and "instrument/INS-GL-0042" not in refs, (agent, fact)
            assert "ENG-EU-0001" not in json.dumps(during)
            assert during["withheld"]["standing_restriction_notice"] is True
    finally:
        lib.remove_restriction(restriction["restriction_id"])


# ------------------------------------------------------------------ series_at (case 21)


@pytest.mark.platform
def test_case_21_series_at_the_newest_close_of_ins_gl_0001():
    session = lib.open_session("trading", "eu-m001")
    try:
        body = envelope(lib.ask(session, "series_at", {"series": "EOD-INS-GL-0001", "limit": 1}), session)
    finally:
        lib.close_session(session["session"]["sid"])
    assert body["kind"] == "series" and len(body["facts"]) == 1
    fact = body["facts"][0]
    assert fact["values"]["value"] == "48.20" and fact["values"]["unit"] == "EUR"
    assert fact["values"]["ts"][:10] == "2026-12-18" and fact["provenance"]["valid_from"] == "2026-12-18"
    assert fact["statement"].startswith("EOD-INS-GL-0001 was 48.20 EUR at 2026-12-18T")


# ------------------------------------------------------------------ catalog_lookup (QRY-28, case 22, AOP-04)


def _catalog(agent: str, scope: str, kind: str, product=None, term=None) -> dict:
    session = lib.open_session(agent, scope)
    try:
        return envelope(lib.ask(session, "catalog_lookup", {"kind": kind, "product": product, "term": term}),
                        session)
    finally:
        lib.close_session(session["session"]["sid"])


@pytest.mark.platform
def test_case_22_quality_below_target_in_eu_public():
    body = _catalog("ops", "eu-public", "quality_below_target")
    assert body["kind"] == "catalog" and body["build"] is None
    assert [(f["values"]["product"], f["values"]["score"], f["values"]["target"]) for f in body["facts"]] == [
        ("alternative.esg_scores", "0.950", "0.980")]


@pytest.mark.platform
def test_qry_28_case_22_entries_of_m002_and_rl01_are_absent_in_m001():
    for kind in ("data_product", "quality", "freshness", "lineage"):
        assert _catalog("risk", "eu-m001", kind, "internal.deal_events")["facts"] == []
    for kind in ("quality_below_target", "stale"):
        body = _catalog("risk", "eu-m001", kind)
        assert "internal.deal_events" not in json.dumps(body) and "M-EU-002" not in json.dumps(body)
    assert _catalog("ops", "eu-public", "data_product", "internal.holdings")["facts"] == []
    [term] = _catalog("research", "eu-public", "glossary_term", term="ifp:Issuer")["facts"]
    assert term["values"]["definition"] and term["values"]["term"] == "ifp:Issuer"


@pytest.mark.platform
def test_aop_04_stale_lists_what_the_catalog_holds_for_products_behind_no_wall():
    """The stale list of eu-public is the catalog's own answer for that scope (printed: the
    figure the Ops test question expects)."""
    body = _catalog("ops", "eu-public", "stale")
    lib.save("stale-eu-public", {"stale": [[f["values"]["product"], f["values"]["target_seconds"]]
                                           for f in body["facts"]]})
    for fact in body["facts"]:
        assert fact["values"]["freshness_ok"] is False


# ------------------------------------------------------------------ QRY-27 for the platform operations of 26


@pytest.mark.platform
@pytest.mark.parametrize("agent,scope", [("research", "eu-public"), ("research", "eu-rl01"), ("risk", "eu-m001"),
                                         ("risk", "eu-m002"), ("client", "eu-m001"), ("client", "eu-m002"),
                                         ("trading", "eu-m001"), ("ops", "eu-public")])
def test_qry_27_the_platform_operations_answer_envelopes_of_the_documents_schema(agent, scope):
    document = json.load(open(f"/app/generated/openapi/{agent}.openapi.json"))
    components = document["components"]["schemas"]
    contract = json.load(open(f"/app/generated/contracts/{agent}.json"))
    bodies = {"semantic_search": [{"text": "pending deals in utilities"}, {"text": "x", "limit": 0},
                                  {"text": "x", "region": "US"}],
              "series_at": [{"series": "EOD-INS-GL-0001", "limit": 3}, {"series": "a b"}],
              "catalog_lookup": [{"kind": "quality_below_target"}, {"kind": "stale"},
                                 {"kind": "glossary_term", "term": "ifp:Issuer"}, {"kind": "data_product"}]}
    session = lib.open_session(agent, scope)
    try:
        for operation in sorted(set(contract["platform_operations"]) & set(bodies)):
            for number, body in enumerate(bodies[operation]):
                response = lib.ask(session, operation, body)
                answer = response.json()
                if number == 0 or (operation == "catalog_lookup" and number < 3):
                    assert response.status_code == 200, (operation, body, response.text)
                    assert not schema.errors({"$ref": "#/components/schemas/Envelope"}, answer, components), \
                        (operation, schema.errors({"$ref": "#/components/schemas/Envelope"}, answer, components)[:5])
                    verify_envelope(answer, lib.keyset(), signer="query-api", session_id=session["session"]["sid"])
                else:
                    assert response.status_code == 422 and code_of(response) == "validation_failed", (operation, body)
                    assert not schema.errors({"$ref": "#/components/schemas/Error"}, answer, components)
    finally:
        lib.close_session(session["session"]["sid"])


# ------------------------------------------------------------------ QRY-13: the registry points elsewhere


@pytest.mark.fakereg_platform
@pytest.mark.parametrize("labels", ["true", "lying"])
def test_qry_13_semantic_search_and_series_at_on_another_scopes_build(labels):
    other = lib.resolve("risk", "eu-m002")
    if labels == "lying":
        other["build"] = dict(other["build"], wall_scope="eu-m001", walls=["M-EU-001"])
    assert lib.call(None, lib.FAKE_REGISTRY, "POST", "/_test/answer", json_body=other).status_code == 200
    session = lib.open_session()
    try:
        for operation, body in (("semantic_search", {"text": "Halcyon Robotics"}),
                                ("series_at", {"series": "FACRET-FAC-MOMENTUM"})):
            response = lib.ask(session, operation, body, base=lib.QUERY_FAKEREG)
            assert response.status_code == 409 and code_of(response) == "build_identity_mismatch", response.text
            audit_ref = response.json()["error"]["audit_ref"]
            closed = lib.wait(lambda: lib.audit_rows("SELECT * FROM aud.event WHERE pair_of = %s", (audit_ref,)),
                              what="query.closed", timeout=30)[0]
            assert closed["outcome"] == "error" and closed["reason_code"] == "build_identity_mismatch"
            assert closed["fields"]["kind"] in ("search", "series") and closed["fields"]["envelope_id"] is None
    finally:
        lib.close_session(session["session"]["sid"])


# ------------------------------------------------------------------ QRY-29, case 34: the reserved fall-back


SQL_CASES = [("risk", "eu-m001", "fund_holding_weight", {"fund": "FND-GL-0001", "instrument": "INS-GL-0003"}),
             ("risk", "eu-m001", "factor_exposure_changes", {"portfolio": "PRT-EU-M001"}),
             ("risk", "eu-m001", "portfolio_overview", {"portfolio": "PRT-EU-M001"}),
             ("risk", "eu-m001", "holding_totals", {}),
             ("client", "eu-m001", "mandate_restrictions", {"mandate": "MND-EU-001"}),
             ("research", "eu-public", "issuer_peers", {"issuer": "ISS-GL-0001"}),
             ("ops", "eu-public", "funds_by_domicile", {"jurisdiction": "JUR-LU"})]


@pytest.mark.sql
@pytest.mark.parametrize("agent,scope,operation,body", SQL_CASES)
def test_qry_29_case_34_the_stored_sql_gives_the_same_facts_as_ontop(agent, scope, operation, body):
    session = lib.open_session(agent, scope)
    try:
        by_ontop = envelope(lib.ask(session, operation, body), session)
        by_sql = envelope(lib.ask(session, operation, body, base=lib.QUERY_SQL), session)
    finally:
        lib.close_session(session["session"]["sid"])
    if operation in ("fund_holding_weight", "factor_exposure_changes", "mandate_restrictions", "funds_by_domicile",
                     "issuer_peers", "portfolio_overview"):
        assert by_ontop["facts"], (operation, "the case must hold facts to compare")
    assert comparable(by_sql) == comparable(by_ontop)
    if operation == "fund_holding_weight":
        assert by_sql["facts"][0]["values"]["weight_pct"] == "4.5"


@pytest.mark.identity_altered
def test_case_34_a_wrong_build_is_refused_by_the_sql_instance_too():
    """With the identity row altered (checks/l2.sh step 7), the instance that runs stored SQL
    refuses as the Ontop one does: the SQL form of the probe runs for every engine."""
    session = lib.open_session()
    try:
        response = lib.ask(session, base=lib.QUERY_SQL)
        assert response.status_code == 409 and code_of(response) == "build_identity_mismatch"
    finally:
        lib.close_session(session["session"]["sid"])
