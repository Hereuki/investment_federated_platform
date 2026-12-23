"""The stack tests of query-api (levels L2 and L3), against the real callees of
../../compose.test.yaml. checks/l2.sh runs them one marker at a time; see TESTPLAN.md."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys

import pytest

import lib
from app import schema
from ifp_common.decimals import fixed
from ifp_common.envelope import verify_envelope

SLICE = "/app/checks/slice_check.py"


def code_of(response) -> str:
    return response.json()["error"]["code"]


def phase(name: str, identity: str | None, **env) -> subprocess.CompletedProcess:
    """One phase of checks/slice_check.py, as the container of `identity` would run it."""
    full = {key: value for key, value in os.environ.items() if key.startswith(("PATH", "HOME", "LANG", "PYTHON"))}
    full.update({"IFP_CELL": "eu", "IFP_REGION": "EU", "SESSION_URL": lib.SESSION, "QUERY_URL": lib.QUERY})
    if identity is not None:
        full.update({"IFP_SERVICE": identity, "IFP_KEYS_DIR": lib.identity_dir(identity)})
    full.update(env)
    return subprocess.run([sys.executable, SLICE, name], env=full, capture_output=True, text=True, timeout=180)


# ------------------------------------------------------------------ QRY-01, QRY-06: the slice check


@pytest.mark.l3
def test_qry_01_06_the_slice_check_as_the_platform_runs_it():
    signin = phase("signin", None, OIDC_CLIENT_ID="ifp-portal-eu", OIDC_CLIENT_SECRET=lib.PORTAL_SECRET,
                   PLATFORM_AUDIENCE="ifp-platform-eu")
    assert signin.returncode == 0, signin.stderr
    opened = phase("session", "ask-service", PERSON_TOKEN=signin.stdout.strip())
    assert opened.returncode == 0, opened.stderr
    sid, token = opened.stdout.strip().split(" ", 1)
    called = phase("call", "agent-risk-m001", SESSION_TOKEN=token)
    print(called.stdout)
    assert called.returncode == 0 and "FAIL" not in called.stdout, called.stdout + called.stderr
    closed = phase("close", "ask-service", SID=sid)
    assert closed.returncode == 0, closed.stdout + closed.stderr
    refused = phase("closed", "agent-risk-m001", SESSION_TOKEN=token)
    print(refused.stdout)
    assert refused.returncode == 0 and "session_closed" in refused.stdout, refused.stdout + refused.stderr


@pytest.mark.l3
def test_qry_01_the_facts_equal_an_independent_computation_over_the_record_and_are_audited():
    session = lib.open_session()
    response = lib.ask(session)
    assert response.status_code == 200, response.text
    envelope = response.json()
    body = verify_envelope(envelope, lib.keyset(), signer="query-api", session_id=session["session"]["sid"],
                           run_id=session["session"]["run_id"])
    # the record, read as its owner: the version in force at the build's time pair of every
    # factor exposure of PRT-EU-M001
    rows = lib.record_rows("""
        SELECT DISTINCT ON (id) id, exposure_value, previous_exposure_value, weekly_change, walls, source, valid_from
          FROM rec.factor_exposure
         WHERE id LIKE %s AND NOT retracted AND valid_from <= %s::date AND known_at <= %s::timestamptz
         ORDER BY id, valid_from DESC, known_at DESC""",
                           ("%PRT-EU-M001%", body["time_pair"]["as_of"], body["time_pair"]["known_at"]))
    assert len(rows) == 8 == len(body["facts"])
    expected = sorted(rows, key=lambda row: (-abs(row["weekly_change"]), row["id"]))
    for fact, row in zip(body["facts"], expected):
        assert fact["subject"]["id"] == row["id"]
        assert fact["values"]["exposure_value"] == fixed(row["exposure_value"], 2)
        assert fact["values"]["previous_value"] == fixed(row["previous_exposure_value"], 2)
        assert fact["values"]["weekly_change"] == fixed(row["weekly_change"], 2)
        assert fact["provenance"]["data_product"] == row["source"]
        assert fact["provenance"]["valid_from"] == row["valid_from"].isoformat()
        assert row["walls"] == ["M-EU-001"]
    # the audit trail: query.opened (the envelope's audit_ref), then its query.closed
    events = lib.wait(lambda: lib.audit_rows(
        "SELECT * FROM aud.event WHERE event_id = %s OR pair_of = %s ORDER BY seq",
        (body["audit_ref"], body["audit_ref"])), what="the audit pair", timeout=30)
    assert [e["event_type"] for e in events] == ["query.opened", "query.closed"]
    opened, closed = events
    assert opened["service"] == "query-api" and opened["operation"] == "risk/factor_exposure_changes"
    assert opened["session_id"] == body["session_id"] and opened["run_id"] == body["run_id"]
    assert opened["wall_scope"] == "eu-m001" and len(opened["payload_refs"]) == 1
    assert closed["outcome"] == "ok" and closed["build_id"] == body["build"]["build_id"] and closed["decision_id"]
    assert closed["fields"]["envelope_id"] == body["envelope_id"] and closed["fields"]["fact_count"] == 8
    assert len(closed["payload_refs"]) == 1
    # the withheld count is the build's own
    live = lib.resolve("risk", "eu-m001")["build"]
    assert body["withheld"]["items_outside_view"] == live["items_outside_view"]
    assert body["build"]["synthetic"] == live["synthetic"] and body["build"]["built_at"] == live["published_at"]
    lib.close_session(session["session"]["sid"])


@pytest.mark.l3
def test_case_12_the_portfolio_of_another_wall_gives_no_facts_and_no_marker():
    session = lib.open_session()
    response = lib.ask(session, body={"portfolio": "PRT-EU-M002"})
    assert response.status_code == 200, response.text
    body = response.json()["body"]
    assert body["facts"] == [] and "WALLMARK-MEU002-" not in json.dumps(body)
    response = lib.ask(session, "portfolio_overview", {"portfolio": "PRT-EU-M002"})
    assert response.status_code == 200 and response.json()["body"]["facts"] == []
    lib.close_session(session["session"]["sid"])


@pytest.mark.l3
def test_qry_04_05_07_refusals_on_the_stack():
    session = lib.open_session()
    token = session["session_token"]
    response = lib.call("wall-tests", lib.QUERY, "POST", "/v1/risk/factor_exposure_changes",
                        json_body={"portfolio": "PRT-EU-M001"}, bearer=token)
    assert response.status_code == 403 and code_of(response) == "caller_not_allowed"
    assert response.json()["error"]["audit_ref"]  # call.refused was written
    response = lib.ask(session, identity="agent-risk-m002")
    assert response.status_code == 403 and code_of(response) == "session_holder_mismatch"
    response = lib.ask(session, "issuer_peers", {"issuer": "ISS-GL-0001"}, contract="research")
    assert response.status_code == 404 and code_of(response) == "not_found"
    keycloak = lib.person_token("rob.risk")
    response = lib.call("agent-risk-m001", lib.QUERY, "POST", "/v1/risk/factor_exposure_changes",
                        json_body={"portfolio": "PRT-EU-M001"}, bearer=keycloak)
    assert response.status_code == 401 and code_of(response) == "session_invalid"
    response = lib.ask(session, body={"portfolio": "PRT-EU-M001", "wall_scope": "eu-m002"})
    assert response.status_code == 422 and code_of(response) == "validation_failed"
    response = lib.ask(session, body={"portfolio": 'PRT"} UNION {?s ?p ?o'})
    assert response.status_code == 422 and code_of(response) == "validation_failed"
    document = lib.call(session["holder"], lib.QUERY, "GET", "/openapi/risk.json", bearer=token)
    assert document.status_code == 200 and document.content == open("/app/generated/openapi/risk.openapi.json",
                                                                       "rb").read()
    other = lib.call(session["holder"], lib.QUERY, "GET", "/openapi/client.json", bearer=token)
    assert other.status_code == 404
    lib.close_session(session["session"]["sid"])


# ------------------------------------------------------------------ QRY-14: a restriction


@pytest.mark.l3
def test_qry_14_case_18_a_restriction_removes_the_fact_and_sets_the_standing_notice():
    session = lib.open_session()
    before = lib.ask(session).json()["body"]
    assert len(before["facts"]) == 8
    restriction = lib.add_restriction([{"class": "ifp:RiskFactor", "id": "FAC-MOMENTUM"}])
    try:
        during = lib.ask(session).json()["body"]
        assert [f["values"]["factor"] for f in during["facts"]] == [
            "FAC-SIZE", "FAC-VALUE", "FAC-GROWTH", "FAC-QUALITY", "FAC-LOWVOL", "FAC-CARRY", "FAC-TERM"]
        assert during["withheld"]["standing_restriction_notice"] is True
        assert during["withheld"]["items_outside_view"] == before["withheld"]["items_outside_view"]
        assert "MOMENTUM" not in json.dumps(during)
    finally:
        lib.remove_restriction(restriction["restriction_id"])
    after = lib.ask(session).json()["body"]
    assert len(after["facts"]) == 8 and after["withheld"]["standing_restriction_notice"] is True
    lib.close_session(session["session"]["sid"])


# ------------------------------------------------------------------ QRY-31: release.loaded


@pytest.mark.release
def test_qry_31_release_loaded_carries_the_fingerprint_of_the_baked_files():
    release = json.load(open("/app/generated/release.json"))
    rows = lib.wait(lambda: lib.audit_rows(
        "SELECT fields FROM aud.event WHERE event_type = 'release.loaded' AND service = 'query-api' ORDER BY seq"),
        what="release.loaded of query-api", timeout=60)
    for row in rows:
        fields = row["fields"]
        assert fields["release"] == release["release"]
        assert fields["parts"] == release["parts"] and fields["contract_versions"] == release["contract_versions"]
        assert fields["ontology_version"] == release["ontology_version"]


# ------------------------------------------------------------------ QRY-12: the registry points elsewhere


@pytest.mark.fakereg
@pytest.mark.parametrize("labels", ["true", "lying"])
def test_qry_12_case_13_a_registry_that_points_at_a_build_of_another_scope(labels):
    other = lib.resolve("risk", "eu-m002")
    if labels == "lying":  # the build of eu-m002, said to be the build of eu-m001
        other["build"] = dict(other["build"], wall_scope="eu-m001", walls=["M-EU-001"])
    response = lib.call(None, lib.FAKE_REGISTRY, "POST", "/_test/answer", json_body=other)
    assert response.status_code == 200
    session = lib.open_session()
    response = lib.ask(session, base=lib.QUERY_FAKEREG)
    assert response.status_code == 409 and code_of(response) == "build_identity_mismatch"
    audit_ref = response.json()["error"]["audit_ref"]
    closed = lib.wait(lambda: lib.audit_rows("SELECT * FROM aud.event WHERE pair_of = %s", (audit_ref,)),
                      what="query.closed", timeout=30)[0]
    assert closed["outcome"] == "error" and closed["reason_code"] == "build_identity_mismatch"
    assert closed["fields"]["fact_count"] == 0 and closed["fields"]["envelope_id"] is None
    lib.close_session(session["session"]["sid"])


@pytest.mark.identity_altered
def test_case_13_the_build_identity_row_was_altered():
    session = lib.open_session()
    response = lib.ask(session)
    assert response.status_code == 409 and code_of(response) == "build_identity_mismatch"
    lib.close_session(session["session"]["sid"])


# ------------------------------------------------------------------ callees stopped (case 8, 13 of the contract)


@pytest.mark.prepare
def test_prepare_a_session_for_the_next_step():
    lib.save("qry-session", lib.open_session())


def _kept():
    return lib.load("qry-session")


@pytest.mark.session_down
def test_case_8_session_service_stopped():
    response = lib.ask(_kept())
    assert response.status_code == 503 and code_of(response) == "session_state_unavailable"


@pytest.mark.opa_down
def test_case_16_opa_stopped():
    response = lib.ask(_kept())
    assert response.status_code == 503 and code_of(response) == "policy_unavailable"


@pytest.mark.registry_down
def test_registry_stopped():
    response = lib.ask(_kept())
    assert response.status_code == 503 and code_of(response) == "registry_api_unavailable"


@pytest.mark.audit_down
def test_qry_11_case_17_audit_service_stopped():
    response = lib.ask(_kept())
    assert response.status_code == 503 and code_of(response) == "audit_unavailable"


@pytest.mark.slot_down
def test_case_14_the_slot_of_the_build_stopped():
    response = lib.ask(_kept())
    assert response.status_code == 503 and code_of(response) == "build_unavailable"


# ------------------------------------------------------------------ QRY-27 (REST part)


def _example(name: str, prop: dict):
    """A valid value for one parameter of an input schema."""
    found = re.search(r"for example ([A-Za-z0-9._:-]+)", prop.get("description", ""))
    if found:
        return found.group(1).rstrip(".,")
    kinds = prop.get("type")
    kinds = [kinds] if isinstance(kinds, str) else (kinds or ["string"])
    if "enum" in prop:
        return next(value for value in prop["enum"] if value is not None)
    if "integer" in kinds:
        return prop.get("minimum", 1)
    if "boolean" in kinds:
        return True
    return "X-0001"


def _bad_value(prop: dict):
    kinds = prop.get("type")
    kinds = [kinds] if isinstance(kinds, str) else (kinds or ["string"])
    return 12345 if "string" in kinds else "not-a-number"


def _requests(schema_doc: dict) -> list[tuple[str, object]]:
    props, required = schema_doc.get("properties", {}), schema_doc.get("required", [])
    valid = {name: _example(name, props[name]) for name in required}
    out = [("valid", valid), ("an unknown field", dict(valid, wall_scope="eu-m002")), ("not an object", [valid])]
    for name in required:
        out.append((f"{name} missing", {key: value for key, value in valid.items() if key != name}))
        out.append((f"{name} of the wrong type", dict(valid, **{name: _bad_value(props[name])})))
        if "pattern" in props[name]:
            out.append((f"{name} breaking its pattern", dict(valid, **{name: "a b\"}"})))
    return out


CONTRACT_SCOPES = [("research", "eu-public"), ("research", "eu-rl01"), ("risk", "eu-m001"), ("risk", "eu-m002"),
                   ("client", "eu-m001"), ("client", "eu-m002"), ("trading", "eu-m001"), ("ops", "eu-public")]


@pytest.mark.contract
@pytest.mark.parametrize("agent,scope", CONTRACT_SCOPES)
def test_qry_27_generated_requests_against_the_openapi_document_rest_part(agent, scope):
    document = json.load(open(f"/app/generated/openapi/{agent}.openapi.json"))
    components = document["components"]["schemas"]
    contract = json.load(open(f"/app/generated/contracts/{agent}.json"))
    templates = {entry["name"] for entry in contract["operations"]}
    session = lib.open_session(agent, scope)
    keyset = lib.keyset()
    seen = {"200": 0, "4xx": 0}
    for path, item in document["paths"].items():
        operation = item["post"]["operationId"]
        if operation not in templates:
            continue  # platform operations and the other-region form: their branches (test below)
        schema_doc = item["post"]["requestBody"]["content"]["application/json"]["schema"]
        for what, body in _requests(schema_doc):
            response = lib.call(session["holder"], lib.QUERY, "POST", path, json_body=body,
                                bearer=session["session_token"])
            assert response.status_code < 500, f"{path} {what}: {response.status_code} {response.text[:300]}"
            answer = response.json()
            if response.status_code == 200:
                assert not schema.errors({"$ref": "#/components/schemas/Envelope"}, answer, components), \
                    (path, what, schema.errors({"$ref": "#/components/schemas/Envelope"}, answer, components)[:5])
                verify_envelope(answer, keyset, signer="query-api", session_id=session["session"]["sid"])
                seen["200"] += 1
            else:
                assert not schema.errors({"$ref": "#/components/schemas/Error"}, answer, components), (path, what)
                assert set(answer) == {"error"} and set(answer["error"]) == {"code", "message", "audit_ref"}
                if what != "valid":
                    assert response.status_code == 422 and answer["error"]["code"] == "validation_failed", \
                        (path, what, response.status_code, answer)
                seen["4xx"] += 1
    print(agent, scope, seen)
    assert seen["200"] >= 1
    lib.close_session(session["session"]["sid"])


@pytest.mark.contract
@pytest.mark.xfail(strict=True, reason="expected to fail until 34 feat/xregion-broker (the other-region form); "
                                       "request_build: step 7b; the platform operations of 26: test_platform_mcp.py")
def test_qry_27_platform_operations_and_the_other_region_form():
    document = json.load(open("/app/generated/openapi/risk.openapi.json"))
    contract = json.load(open("/app/generated/contracts/risk.json"))
    templates = {entry["name"] for entry in contract["operations"]}
    session = lib.open_session()
    statuses = []
    for path, item in document["paths"].items():
        if item["post"]["operationId"] in templates or item["post"]["operationId"] == "request_build":
            continue  # request_build queues a real build: step 7b (test_builds_on_request.py)
        schema_doc = item["post"]["requestBody"]["content"]["application/json"]["schema"]
        valid = _requests(schema_doc)[0][1]
        statuses.append(lib.call(session["holder"], lib.QUERY, "POST", path, json_body=valid,
                                 bearer=session["session_token"]).status_code)
    lib.close_session(session["session"]["sid"])
    assert statuses and all(status < 500 for status in statuses), statuses
