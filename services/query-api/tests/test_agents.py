"""The agents instance over REST (level L1): docs/test-plans/query-api.md and the cases of
api/query-api.md, section 14, that a unit test can hold. See TESTPLAN.md for the map."""

from __future__ import annotations

import copy
import json
import os
import time

import pytest

from ifp_common import _b64, _jws, clock
from ifp_common.envelope import canonical_json, verify_envelope
from ifp_common.errors import IfpError

from conftest import (BUILD_ID, ID, MANIFEST, OTHER_BUILD_ID, KeyVolume, Tokens, a_build, literal, new_id,
                      slice_bindings, write_creds)

PATH = "/v1/risk/factor_exposure_changes"
SLICE = {"portfolio": "PRT-EU-M001"}


def error_of(response) -> dict:
    body = response.json()
    assert set(body) == {"error"} and set(body["error"]) == {"code", "message", "audit_ref"}, body
    return body["error"]


def code_of(response) -> str:
    return error_of(response)["code"]


# ------------------------------------------------------------------ the happy path (QRY-01 in small)


def test_case_1_38_the_slice_answers_a_signed_envelope_with_eight_facts(instance):
    token, claims = instance.session()
    response = instance.ask(token=token, claims=claims)
    assert response.status_code == 200, response.text
    envelope = response.json()
    body = verify_envelope(envelope, instance.keys.keyset(), signer="query-api", session_id=claims["sid"],
                           run_id=claims["run"])
    assert body["kind"] == "graph" and body["signer"] == "query-api" and body["cell"] == "eu"
    assert body["region"] == "EU" and body["origin"] is None and body["truncated"] is False
    assert body["operation"] == {"contract": "risk", "name": "factor_exposure_changes", "template_version": "1.0.0",
                                 "surface": "rest"}
    assert body["build"] == {"build_id": BUILD_ID, "manifest_ref": "sha256:" + MANIFEST, "projection": "risk",
                             "wall_scope": "eu-m001", "synthetic": True, "resident": True,
                             "built_at": instance.registry.builds[("risk", "eu-m001", "latest")]["published_at"]}
    assert body["time_pair"] == {"mode": "latest", "as_of": "2026-12-18", "known_at": "2026-12-18T20:00:00Z"}
    release = json.load(open("/app/generated/release.json"))
    assert body["versions"] == {"contract": "1.0.0", "ontology": release["ontology_version"],
                                "mapping": release["files"]["ontop/risk/mapping.obda"],
                                "policy": release["parts"]["policy"], "release": release["release"]}
    assert body["withheld"] == {"items_outside_view": 117, "standing_restriction_notice": False}
    facts = body["facts"]
    assert [f["values"]["factor"] for f in facts] == ["FAC-MOMENTUM", "FAC-SIZE", "FAC-VALUE", "FAC-GROWTH",
                                                     "FAC-QUALITY", "FAC-LOWVOL", "FAC-CARRY", "FAC-TERM"]
    first = facts[0]
    assert first["fact_id"] == body["envelope_id"] + ":1"
    assert first["values"] == {"portfolio": "PRT-EU-M001", "factor": "FAC-MOMENTUM", "factor_name": "Momentum",
                               "exposure_value": "-0.31", "previous_value": "-0.19", "weekly_change": "-0.12"}
    assert first["statement"] == ("The exposure of Mandate M-EU-001 portfolio to the factor Momentum changed by "
                                  "-0.12 over the week, from -0.19 to -0.31.")
    assert first["subject"] == {"class": "ifp:FactorExposure", "id": "FEX-PRT-EU-M001-FAC-MOMENTUM",
                                "label": "Mandate M-EU-001 portfolio / Momentum"}
    assert first["provenance"] == {"data_product": "derived.factor_exposures", "owner": "risk-data",
                                   "valid_from": "2026-12-18", "valid_to": None, "known_at": "2026-12-18T18:00:00Z",
                                   "quality_score": "1.000", "freshness_ok": True, "synthetic": True}
    assert first["live"] is False
    assert facts[-1]["values"]["weekly_change"] == "0.00"  # case 36: a zero with the column's scale
    # step 6 and 16: query.opened (with the session token), then query.closed with the envelope
    assert instance.audit.types() == ["query.opened", "query.closed"]
    opened, closed = instance.audit.events
    assert body["audit_ref"] == opened["event_id"] and closed["pair_of"] == opened["event_id"]
    assert opened["with_session"] is True and opened["ids"] == {"operation": "risk/factor_exposure_changes"}
    assert opened["fields"] == {"surface": "rest", "caller": "agent-risk-m001", "instance": "query-api"}
    assert opened["payloads"] == [{"kind": "parameters", "subjects": [], "json": SLICE}]
    assert closed["with_session"] is False and closed["outcome"] == "ok"
    assert closed["ids"]["build_id"] == BUILD_ID and closed["ids"]["decision_id"]
    assert closed["fields"]["envelope_id"] == body["envelope_id"] and closed["fields"]["fact_count"] == 8
    assert closed["payloads"][0]["kind"] == "envelope" and closed["payloads"][0]["json"] == envelope
    # step 4 asked once, never cached; the registry with the token's values
    assert instance.sessions.asked == [claims["sid"]]
    assert instance.registry.calls[0]["body"] == {"projection": "risk", "wall_scope": "eu-m001",
                                                  "time_pair": {"mode": "latest"}}


def test_the_identity_probe_runs_in_both_forms_on_every_request(instance):
    token, claims = instance.session()
    for _ in range(2):
        assert instance.ask(token=token, claims=claims).status_code == 200
    assert instance.build_db.reads == [BUILD_ID, BUILD_ID]
    asks = [q for q in instance.slot.queries if "ASK" in q]
    assert len(asks) == 2 and all(f'ifp:buildId "{BUILD_ID}"' in q and 'ifp:buildWallScope "eu-m001"' in q
                                  for q in asks)
    assert instance.sessions.asked == [claims["sid"], claims["sid"]]


def test_qry_02_the_envelope_verifies_and_one_changed_byte_does_not(instance):
    envelope = instance.ask().json()
    keyset = instance.keys.keyset()
    verify_envelope(envelope, keyset, signer="query-api")
    changed = copy.deepcopy(envelope)
    changed["body"]["facts"][0]["values"]["weekly_change"] = "-0.13"
    with pytest.raises(IfpError) as refused:
        verify_envelope(changed, keyset, signer="query-api")
    assert refused.value.code == "envelope_invalid"
    signature = bytearray(_b64.decode(envelope["sig"]["value"]))
    signature[0] ^= 1
    broken = copy.deepcopy(envelope)
    broken["sig"]["value"] = _b64.encode(bytes(signature))
    with pytest.raises(IfpError):
        verify_envelope(broken, keyset, signer="query-api")
    # the signature is over the canonical JSON of the body, with the public envelope key
    public = keyset.public_key("eu.query-api.envelope")
    public.verify(_b64.decode(envelope["sig"]["value"]), canonical_json(envelope["body"]))


# ------------------------------------------------------------------ QRY-03: the token decides, not the body


@pytest.mark.parametrize("name,value", [("wall_scope", "eu-m002"), ("region", "US"), ("agent", "client"),
                                        ("build_id", OTHER_BUILD_ID), ("projection", "client"), ("unknown", 1)])
def test_qry_03_case_10_a_body_that_names_what_the_token_owns_is_refused(instance, name, value):
    response = instance.ask(body={"portfolio": "PRT-EU-M001", name: value})
    assert response.status_code == 422 and code_of(response) == "validation_failed"
    assert instance.registry.calls == [] and instance.slot.queries == []
    opened, closed = instance.audit.events
    assert error_of(response)["audit_ref"] == opened["event_id"]
    assert closed["outcome"] == "refused" and closed["reason_code"] == "validation_failed"


def test_qry_03_the_build_is_looked_up_with_the_tokens_scope(instance):
    token, claims = instance.session(scope="eu-m002", holder="agent-risk-m002")
    instance.registry.builds[("risk", "eu-m002", "latest")] = a_build(OTHER_BUILD_ID, scope="eu-m002", slot_no=4)
    instance.slot.assignments["ontop-slot-04"] = {"build_id": OTHER_BUILD_ID, "projection": "risk",
                                                  "wall_scope": "eu-m002", "region": "EU"}
    response = instance.ask(token=token, claims=claims, body={"portfolio": "PRT-EU-M001"})
    assert response.status_code == 200, response.text
    assert response.json()["body"]["build"]["wall_scope"] == "eu-m002"
    assert instance.registry.calls[0]["body"]["wall_scope"] == "eu-m002"


# ------------------------------------------------------------------ QRY-04: the assertion


def test_qry_04_case_5_assertion_missing_wrong_audience_replayed_expired_unknown(instance):
    token, claims = instance.session()
    response = instance(None, "POST", PATH, json=SLICE, bearer=token)
    assert response.status_code == 401 and code_of(response) == "assertion_missing"
    wrong = instance.keys.assertion("agent-risk-m001", "POST", PATH, audience="llm-gateway")
    response = instance(None, "POST", PATH, json=SLICE, bearer=token, headers={"X-IFP-Assertion": wrong})
    assert response.status_code == 401 and code_of(response) == "assertion_wrong_audience"
    once = instance.keys.assertion("agent-risk-m001", "POST", PATH)
    first = instance(None, "POST", PATH, json=SLICE, bearer=token, headers={"X-IFP-Assertion": once})
    assert first.status_code == 200
    again = instance(None, "POST", PATH, json=SLICE, bearer=token, headers={"X-IFP-Assertion": once})
    assert again.status_code == 401 and code_of(again) == "assertion_replayed"
    now = int(time.time())
    expired = _jws.encode("ifp-sa+jwt", "eu.agent-risk-m001.assertion",
                          {"iss": "agent-risk-m001", "aud": "query-api", "cell": "eu", "iat": now - 120,
                           "exp": now - 60, "jti": new_id("x")[2:], "mth": "POST", "pth": PATH},
                          instance.keys.assertion_keys["agent-risk-m001"])
    response = instance(None, "POST", PATH, json=SLICE, bearer=token, headers={"X-IFP-Assertion": expired})
    assert response.status_code == 401 and code_of(response) == "assertion_expired"
    us = KeyVolume(instance.keys.folder + "-us", cell="us")
    other_cell = us.assertion("agent-risk-m001", "POST", PATH)
    response = instance(None, "POST", PATH, json=SLICE, bearer=token, headers={"X-IFP-Assertion": other_cell})
    assert response.status_code in (401, 403) and code_of(response) in ("assertion_invalid", "wrong_cell")
    # the wall-tests identity is on no allow-list
    response = instance("wall-tests", "POST", PATH, json=SLICE, bearer=token)
    assert response.status_code == 403 and code_of(response) == "caller_not_allowed"
    refused = [e["reason_code"] for e in instance.audit.of_type("call.refused")]
    assert refused[:4] == ["assertion_missing", "assertion_wrong_audience", "assertion_replayed",
                           "assertion_expired"]
    assert refused[4] in ("assertion_invalid", "wrong_cell") and refused[5] == "caller_not_allowed"
    assert all(e["ids"] == {} and e["outcome"] == "refused" for e in instance.audit.of_type("call.refused"))


def test_ask_service_may_not_call_a_template(instance):
    token, claims = instance.session()
    response = instance("ask-service", "POST", PATH, json=SLICE, bearer=token)
    assert response.status_code == 403 and code_of(response) == "caller_not_allowed"
    assert instance.audit.of_type("call.refused")[0]["fields"]["caller"] == "ask-service"
    assert instance.registry.calls == []


# ------------------------------------------------------------------ QRY-05: the session token


def test_qry_05_case_6_session_missing_bad_expired_other_cell_keycloak_steward(instance):
    tokens = instance.tokens
    response = instance("agent-risk-m001", "POST", PATH, json=SLICE)
    assert response.status_code == 401 and code_of(response) == "session_missing"
    claims = tokens.claims()
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    forged = tokens.sign(claims, key=Ed25519PrivateKey.generate())
    response = instance("agent-risk-m001", "POST", PATH, json=SLICE, bearer=forged)
    assert response.status_code == 401 and code_of(response) == "session_invalid"
    old = int(time.time()) - 1200
    expired = tokens.sign(tokens.claims(iat=old, nbf=old, exp=old + 600))
    response = instance("agent-risk-m001", "POST", PATH, json=SLICE, bearer=expired)
    assert response.status_code == 401 and code_of(response) == "session_expired"
    us = KeyVolume(instance.keys.folder + "-us2", cell="us")
    us_claims = Tokens(us).claims(scope="us-m001", holder="agent-risk-m001")
    us_claims.update({"cell": "us", "region": "US"})
    us_token = Tokens(us).sign(us_claims)
    response = instance("agent-risk-m001", "POST", PATH, json=SLICE, bearer=us_token)
    assert response.status_code == 403 and code_of(response) == "wrong_cell"
    keycloak = (_b64.encode(json.dumps({"alg": "RS256", "typ": "JWT", "kid": "k"}).encode()) + "."
                + _b64.encode(json.dumps({"iss": "http://localhost:8082/realms/ifp", "sub": "x",
                                          "aud": ["ifp-platform-eu"], "exp": int(time.time()) + 300}).encode())
                + "." + _b64.encode(b"\x00" * 256))
    response = instance("agent-risk-m001", "POST", PATH, json=SLICE, bearer=keycloak)
    assert response.status_code == 401 and code_of(response) == "session_invalid"
    steward = tokens.sign(tokens.claims(aud=["steward-query", "ontop-steward", "catalog-api", "audit-service"]))
    response = instance("agent-risk-m001", "POST", PATH, json=SLICE, bearer=steward)
    assert response.status_code == 403 and code_of(response) == "session_wrong_audience"
    assert instance.registry.calls == [] and instance.audit.of_type("query.opened") == []


def test_case_7_an_agent_presenting_another_agents_session(instance):
    token, claims = instance.session()
    response = instance("agent-client-m001", "POST", PATH, json=SLICE, bearer=token)
    assert response.status_code == 403 and code_of(response) == "session_holder_mismatch"


def test_step_3_a_session_of_another_kind(instance):
    token, claims = instance.session(kind="build_test", holder=None, sub="service:projection-builder",
                                     sub_type="service", aud=["ontop-slot", "query-api"], roles=[], run=None,
                                     cnv=None, trn=None)
    response = instance("ask-service", "POST", "/v1/risk/request_build",
                        json={"as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"}, bearer=token)
    assert response.status_code == 403 and code_of(response) == "session_kind_not_allowed"
    assert instance.audit.of_type("call.refused")[0]["reason_code"] == "session_kind_not_allowed"


def test_case_8_closed_session_and_session_service_down(instance):
    token, claims = instance.session()
    instance.sessions.closed.add(claims["sid"])
    response = instance.ask(token=token, claims=claims)
    assert response.status_code == 401 and code_of(response) == "session_closed"
    instance.sessions.down = True
    token2, claims2 = instance.session()
    response = instance.ask(token=token2, claims=claims2)
    assert response.status_code == 503 and code_of(response) == "session_state_unavailable"
    assert instance.registry.calls == [] and instance.audit.of_type("query.opened") == []


# ------------------------------------------------------------------ QRY-07 and QRY-20: other contracts


def test_qry_07_case_9_another_contracts_template_and_an_unknown_name(instance):
    token, claims = instance.session()
    for path in ("/v1/research/issuer_peers", "/v1/client/mandate_client", "/v1/risk/no_such_operation",
                 "/v1/nothing/factor_exposure_changes", "/v1/sys-sample-dashboard/funds_by_domicile"):
        response = instance("agent-risk-m001", "POST", path, json={"issuer": "ISS-GL-0001"}, bearer=token)
        assert response.status_code == 404 and code_of(response) == "not_found", path
        assert error_of(response)["message"] == "Nothing was found at this address."
    assert [e["reason_code"] for e in instance.audit.of_type("call.refused")] == ["not_found"] * 5
    assert instance.audit.of_type("query.opened") == [] and instance.registry.calls == []


def test_qry_20_case_9_only_the_own_openapi_document_and_tool_list(instance):
    token, claims = instance.session()
    own = instance("agent-risk-m001", "GET", "/openapi/risk.json", bearer=token)
    assert own.status_code == 200
    assert own.content == open("/app/generated/openapi/risk.openapi.json", "rb").read()
    for path in ("/openapi/client.json", "/openapi/research.json", "/openapi/sys-sample-dashboard.json",
                 "/openapi/risk", "/openapi/nothing.json"):
        response = instance("agent-risk-m001", "GET", path, bearer=token)
        assert response.status_code == 404 and code_of(response) == "not_found", path
    tools = instance("agent-risk-m001", "POST", "/mcp/client",
                     json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, bearer=token)
    assert tools.status_code == 404 and code_of(tools) == "not_found"
    # no audit pair for the document (5.3), only call.refused for the refusals
    assert instance.audit.of_type("query.opened") == []


# ------------------------------------------------------------------ QRY-08: parameters and encoders


@pytest.mark.parametrize("value", [
    5, None, True, ["PRT-EU-M001"], {"id": "PRT-EU-M001"}, "", "PRT EU", 'PRT"EU', "PRT>EU", "PRT-EU-M001\n",
    "PRT-EU-M001> } ; DROP", '"} UNION { ?s ?p ?o }', "<https://ifp.example/id/portfolio/PRT-EU-M002>",
    "PRT-EU-M001 . ?x ?y ?z", "a" * 65, "PRT-EU-M001'", "{{_build_id}}",
])
def test_qry_08_case_11_a_value_the_encoder_refuses_never_reaches_the_slot(instance, value):
    response = instance.ask(body={"portfolio": value})
    assert response.status_code == 422 and code_of(response) == "validation_failed"
    assert instance.slot.queries == [] and instance.registry.calls == []


def test_qry_08_the_query_that_reaches_ontop_has_the_templates_shape_only(instance):
    from ifp_common.templates import fill

    assert instance.ask().status_code == 200
    template = json.load(open("/app/generated/templates/risk/factor_exposure_changes.json"))
    expected = fill(template, SLICE, {"_build_id": BUILD_ID, "_projection": "risk", "_wall_scope": "eu-m001",
                                      "_region": "EU"})
    assert instance.slot.queries[-1] == expected
    assert "<https://ifp.example/id/portfolio/PRT-EU-M001>" in expected


@pytest.mark.parametrize("raw", [b"", b"not json", b"[1, 2]", b'"PRT-EU-M001"', b'{"portfolio": 1.5}',
                                 b'{"portfolio": NaN}', b"{" * 5000])
def test_a_body_that_is_not_one_json_object_is_refused_after_query_opened(instance, raw):
    token, claims = instance.session()
    response = instance("agent-risk-m001", "POST", PATH, content=raw, bearer=token)
    assert response.status_code == 422 and code_of(response) == "validation_failed"
    assert instance.audit.types() == ["query.opened", "query.closed"]


def test_a_body_larger_than_the_limit_is_refused_and_not_kept(instance):
    token, claims = instance.session()
    raw = json.dumps({"portfolio": "x" * 20000}).encode()
    response = instance("agent-risk-m001", "POST", PATH, content=raw, bearer=token)
    assert response.status_code == 422
    payload = instance.audit.of_type("query.opened")[0]["payloads"][0]
    assert "text" in payload and "x" * 100 not in payload["text"]


# ------------------------------------------------------------------ QRY-09, QRY-10: build look-up and age


def test_qry_09_case_14_no_build_for_a_fixed_time_pair(instance):
    tp = {"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"}
    token, claims = instance.session(tp=tp)
    response = instance.ask(token=token, claims=claims)
    assert response.status_code == 409 and code_of(response) == "no_build_for_time_pair"
    assert "request" in error_of(response)["message"].lower()
    closed = instance.audit.of_type("query.closed")[0]
    assert closed["outcome"] == "refused" and closed["reason_code"] == "no_build_for_time_pair"
    assert instance.slot.queries == []


def test_case_14_a_fixed_time_pair_with_its_build_is_answered(instance):
    tp = {"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"}
    instance.registry.builds[("risk", "eu-m001", "fixed")] = a_build(mode="fixed", as_of="2026-06-30",
                                                                    known_at="2026-07-15T23:59:59Z",
                                                                    published_at="2020-01-01T00:00:00Z")
    token, claims = instance.session(tp=tp)
    response = instance.ask(token=token, claims=claims)
    assert response.status_code == 200, response.text  # a fixed pair is never too stale
    assert response.json()["body"]["time_pair"] == {"mode": "fixed", "as_of": "2026-06-30",
                                                    "known_at": "2026-07-15T23:59:59Z"}


def test_case_14_latest_without_a_build_credential_file_removed_no_slot_slot_idle(instance, tmp_path):
    instance.registry.builds.clear()
    response = instance.ask()
    assert response.status_code == 503 and code_of(response) == "build_unavailable"
    instance.registry.builds[("risk", "eu-m001", "latest")] = a_build()
    os.remove(tmp_path / "build-creds" / (BUILD_ID + ".json"))
    response = instance.ask()
    assert response.status_code == 503 and code_of(response) == "build_unavailable"
    write_creds(str(tmp_path / "build-creds"), BUILD_ID)
    instance.registry.builds[("risk", "eu-m001", "latest")] = a_build(slot_no=None)
    response = instance.ask()
    assert response.status_code == 503 and code_of(response) == "build_unavailable"
    instance.registry.builds[("risk", "eu-m001", "latest")] = a_build()
    instance.slot.assignments.clear()
    response = instance.ask()
    assert response.status_code == 503 and code_of(response) == "build_unavailable"
    instance.build_db.refuse = True
    response = instance.ask()
    assert response.status_code == 503 and code_of(response) == "build_unavailable"
    assert all(e["outcome"] == "error" for e in instance.audit.of_type("query.closed"))


def test_qry_10_case_15_a_build_older_than_the_contract_allows(instance):
    old = clock.ts(clock.now().replace(microsecond=0) - __import__("datetime").timedelta(hours=169))
    instance.registry.builds[("risk", "eu-m001", "latest")] = a_build(published_at=old)
    response = instance.ask()
    assert response.status_code == 409 and code_of(response) == "build_too_stale"
    assert instance.slot.queries == [] and instance.build_db.reads == []
    fresh = clock.ts(clock.now().replace(microsecond=0) - __import__("datetime").timedelta(hours=167))
    instance.registry.builds[("risk", "eu-m001", "latest")] = a_build(published_at=fresh)
    assert instance.ask().status_code == 200


def test_registry_down_or_answering_without_the_restriction_list(instance):
    instance.registry.down = True
    response = instance.ask()
    assert response.status_code == 503 and code_of(response) == "registry_api_unavailable"
    instance.registry.down = False
    original = instance.registry.handler

    def without_list(request):
        answer = original(request)
        body = json.loads(answer.content)
        body["restricted_entities"] = None
        import httpx

        return httpx.Response(200, json=body)

    instance.rt.registry.client._client._transport = __import__("httpx").MockTransport(without_list)
    response = instance.ask()
    assert response.status_code == 503 and code_of(response) == "registry_api_unavailable"
    assert instance.slot.queries == []


# ------------------------------------------------------------------ QRY-11: audit first


def test_qry_11_case_17_audit_down_before_the_request(instance):
    instance.audit.fail = True
    response = instance.ask()
    assert response.status_code == 503 and code_of(response) == "audit_unavailable"
    assert instance.registry.calls == [] and instance.slot.queries == [] and instance.build_db.reads == []


def test_case_17_audit_down_after_query_opened_no_envelope_leaves(instance):
    instance.audit.fail_types = {"query.closed"}
    response = instance.ask()
    assert response.status_code == 503 and code_of(response) == "audit_unavailable"
    assert "body" not in response.json()
    assert instance.audit.types() == ["query.opened"]


# ------------------------------------------------------------------ QRY-12 (in small) and case 13


def test_qry_12_case_13_the_build_identity_row_names_another_scope(instance, capsys):
    instance.build_db.identity[BUILD_ID] = [(BUILD_ID, "risk", "eu-m002", "EU")]
    response = instance.ask()
    assert response.status_code == 409 and code_of(response) == "build_identity_mismatch"
    closed = instance.audit.of_type("query.closed")[0]
    assert closed["outcome"] == "error" and closed["reason_code"] == "build_identity_mismatch"
    assert closed["fields"]["fact_count"] == 0 and closed["fields"]["envelope_id"] is None
    assert instance.slot.queries == []
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    alarm = [line for line in lines if line["event"] == "build_identity_alarm"]
    assert alarm and alarm[0]["level"] == "error" and alarm[0]["ids"]["build_id"] == BUILD_ID


def test_case_13_the_registry_points_at_a_build_of_another_scope(instance):
    instance.registry.builds[("risk", "eu-m001", "latest")] = a_build(OTHER_BUILD_ID, scope="eu-m002")
    response = instance.ask()
    assert response.status_code == 409 and code_of(response) == "build_identity_mismatch"
    # the registry lies about the label: the SQL probe finds the other scope
    instance.registry.builds[("risk", "eu-m001", "latest")] = a_build(OTHER_BUILD_ID, scope="eu-m001")
    response = instance.ask()
    assert response.status_code == 409 and code_of(response) == "build_identity_mismatch"
    assert instance.slot.queries == []


def test_case_13_the_slots_ask_answers_false(instance):
    instance.slot.ask = False
    response = instance.ask()
    assert response.status_code == 409 and code_of(response) == "build_identity_mismatch"
    assert len(instance.slot.queries) == 1  # the ASK; the template is never sent


def test_a_slot_that_was_re_pointed_is_asked_once_more_after_a_new_look_up(instance):
    calls = {"n": 0}
    original = instance.slot.handler

    def moved_once(request):
        calls["n"] += 1
        if calls["n"] == 1:
            import httpx

            return httpx.Response(409, json={"error": {"code": "build_identity_mismatch", "message": "x",
                                                       "audit_ref": None}})
        return original(request)

    import httpx

    instance.rt.slots.transport = httpx.MockTransport(moved_once)
    instance.rt.slots.clients.clear()
    response = instance.ask()
    assert response.status_code == 200, response.text
    assert len(instance.registry.calls) == 2
    instance.slot.assignments["ontop-slot-03"]["build_id"] = OTHER_BUILD_ID  # always another build
    instance.rt.slots.transport = httpx.MockTransport(original)
    instance.rt.slots.clients.clear()
    response = instance.ask()
    assert response.status_code == 409 and code_of(response) == "build_identity_mismatch"


@pytest.mark.parametrize("status,code,expected", [
    (504, "query_timeout", (504, "query_timeout")), (502, "ontop_error", (503, "build_unavailable")),
    (503, "slot_not_ready", (503, "build_unavailable")), (413, "result_too_large", (503, "build_unavailable")),
    (403, "slot_assignment_mismatch", (409, "build_identity_mismatch")),
    (422, "sparql_rejected", (500, "internal_error")),
])
def test_the_slots_refusals_become_the_codes_of_this_service(instance, status, code, expected):
    instance.slot.answer = (status, code)
    response = instance.ask()
    assert (response.status_code, code_of(response)) == expected
    assert error_of(response)["audit_ref"] == instance.audit.of_type("query.opened")[0]["event_id"]


# ------------------------------------------------------------------ policy (case 16)


def test_case_16_policy_says_no_and_policy_stopped(instance):
    token, claims = instance.session(purpose="trading")  # opa: contract_mismatch
    response = instance.ask(token=token, claims=claims)
    assert response.status_code == 403 and code_of(response) == "policy_denied"
    closed = instance.audit.of_type("query.closed")[0]
    assert closed["outcome"] == "refused" and closed["ids"].get("decision_id")
    assert instance.slot.queries == [] and instance.build_db.reads == []
    from app import clients

    instance.rt.policy = clients.Policy("http://127.0.0.1:9")  # nothing listens
    response = instance.ask()
    assert response.status_code == 503 and code_of(response) == "policy_unavailable"


# ------------------------------------------------------------------ restrictions (QRY-14 in small, case 18)


def test_qry_14_case_18_a_restricted_entity_removes_its_fact_and_counts_nothing(instance):
    before = instance.ask().json()["body"]
    assert len(before["facts"]) == 8
    instance.registry.restricted = [{"class": "ifp:RiskFactor", "id": "FAC-MOMENTUM"}]
    instance.registry.notice = True
    body = instance.ask().json()["body"]
    assert [f["values"]["factor"] for f in body["facts"]] == ["FAC-SIZE", "FAC-VALUE", "FAC-GROWTH", "FAC-QUALITY",
                                                             "FAC-LOWVOL", "FAC-CARRY", "FAC-TERM"]
    assert [f["fact_id"] for f in body["facts"]] == [f"{body['envelope_id']}:{n}" for n in range(1, 8)]
    assert body["withheld"] == {"items_outside_view": 117, "standing_restriction_notice": True}
    assert "MOMENTUM" not in json.dumps(body)
    closed = instance.audit.of_type("query.closed")[-1]
    assert closed["fields"]["fact_count"] == 7 and "MOMENTUM" not in json.dumps(closed["fields"])
    instance.registry.restricted = []
    body = instance.ask().json()["body"]
    assert len(body["facts"]) == 8 and body["withheld"]["standing_restriction_notice"] is True


def test_a_restricted_subject_removes_its_fact(instance):
    instance.registry.restricted = [{"class": "ifp:FactorExposure", "id": "FEX-PRT-EU-M001-FAC-SIZE"}]
    body = instance.ask().json()["body"]
    assert "FAC-SIZE" not in [f["values"]["factor"] for f in body["facts"]] and len(body["facts"]) == 7


def test_case_12_the_portfolio_of_another_wall_gives_no_facts(instance):
    instance.slot.bindings = []  # the build of eu-m001 holds nothing of PRT-EU-M002
    response = instance.ask(body={"portfolio": "PRT-EU-M002"})
    assert response.status_code == 200
    body = response.json()["body"]
    assert body["facts"] == [] and "WALLMARK-MEU002-" not in json.dumps(body)


# ------------------------------------------------------------------ shapes: truncation, totals, decimals


def test_case_25_more_rows_than_the_limit(instance):
    rows = slice_bindings() * 13  # 104 rows; the template's limit is 100
    instance.slot.bindings = rows[:101]
    body = instance.ask().json()["body"]
    assert len(body["facts"]) == 100 and body["truncated"] is True


def total_rows(*bands) -> list[dict]:
    INT = "http://www.w3.org/2001/XMLSchema#integer"
    return [{"weight_band": literal(band), "holding_count": literal(str(n), INT), "group_size": literal(str(n), INT)}
            for band, n in bands]


def test_case_37_a_total_in_an_ordinary_session_names_no_entity(instance):
    instance.slot.bindings = total_rows(("large", 3), ("other", 7))
    response = instance.ask("holding_totals", {})
    assert response.status_code == 200, response.text
    facts = response.json()["body"]["facts"]
    assert [f["subject"] for f in facts] == [{"class": None, "id": None, "label": "Weight band large"},
                                             {"class": None, "id": None, "label": "Weight band other"}]
    assert facts[0]["values"] == {"weight_band": "large", "holding_count": 3, "group_size": 3}
    for fact in facts:
        provenance = fact["provenance"]
        assert all(provenance[name] is None for name in
                   ("data_product", "owner", "valid_from", "valid_to", "known_at", "quality_score"))
        assert provenance["synthetic"] is True and provenance["freshness_ok"] is True


@pytest.mark.parametrize("row", [
    {"weight_band": literal("Aurora Pension Trust")},
    {"weight_band": {"type": "uri", "value": "https://ifp.example/id/client/CLI-EU-0001"}},
    {"weight_band": literal("large"), "holding_count": literal("https://ifp.example/id/holding/HLD-1")},
])
def test_case_39_a_total_with_a_label_outside_its_list_or_an_address_is_refused_whole(instance, row):
    good = total_rows(("other", 7))[0]
    instance.slot.bindings = [good, dict(good, **row)]
    response = instance.ask("holding_totals", {})
    assert response.status_code == 500 and code_of(response) == "internal_error"
    closed = instance.audit.of_type("query.closed")[0]
    assert closed["outcome"] == "error" and not closed["payloads"]


def test_case_36_40_written_forms_of_decimals_and_moments(instance):
    from app.shaping import column_value, utc_timestamp

    assert column_value({"type": "decimal", "scale": 1}, literal("4.50")) == "4.5"
    assert column_value({"type": "decimal", "scale": 2}, literal("37.40000000000000000000")) == "37.40"
    assert column_value({"type": "decimal", "scale": 2}, literal("-0.001")) == "0.00"
    assert column_value({"type": "decimal", "scale": 2}, literal("0.125")) == "0.13"
    assert utc_timestamp("2026-12-18T06:00:00+00:00") == "2026-12-18T06:00:00Z"
    assert utc_timestamp("2026-12-18T07:00:00.123+01:00") == "2026-12-18T06:00:00Z"
    assert column_value({"type": "entity"}, {"type": "uri", "value": ID + "fund/FND-GL-0001"}) == "FND-GL-0001"
    assert column_value({"type": "integer"}, literal("7")) == 7
    assert column_value({"type": "boolean"}, literal("true")) is True
    assert column_value({"type": "string"}, None) is None


def test_a_timed_out_operation_is_504(instance):
    instance.slot.answer = (504, "query_timeout")
    response = instance.ask()
    assert response.status_code == 504 and code_of(response) == "query_timeout"


# ------------------------------------------------------------------ what is answered 501 until its branch


@pytest.mark.parametrize("operation,body,branch", [
    ("request_build", {"as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"}, "27"),
])
def test_platform_operations_answer_501_after_the_credentials_until_their_branch(instance, operation, body, branch):
    response = instance.ask(operation, body)
    assert response.status_code == 501 and code_of(response) == "not_implemented"
    assert branch in error_of(response)["message"]
    assert instance.audit.of_type("query.opened") == []


def test_latest_value_answers_501_until_branch_30(instance):
    token, claims = instance.session(agent="trading", scope="eu-m001", holder="agent-trading-m001")
    response = instance.ask("latest_value", {"series": "TICK-INS-GL-0001"}, contract="trading", token=token,
                            claims=claims)
    assert response.status_code == 501 and "30" in error_of(response)["message"]


def test_other_region_answers_501_until_branch_34(instance):
    token, claims = instance.session()
    response = instance("agent-risk-m001", "POST", "/v1/risk/holding_totals/other-region", json={}, bearer=token)
    assert response.status_code == 501 and "34" in error_of(response)["message"]
    response = instance("agent-risk-m001", "POST", "/v1/risk/factor_exposure_changes/other-region", json=SLICE,
                        bearer=token)
    assert response.status_code == 404


# ------------------------------------------------------------------ restriction_check (5.5; cases 26, 33)


def stored(instance, claims, facts_values, *, build=..., origin=None, operation="factor_exposure_changes"):
    """An envelope as this service signs it, for restriction_check."""
    from ifp_common.envelope import sign_envelope

    envelope_id = new_id("env")
    facts = []
    for number, (subject_id, values) in enumerate(facts_values, start=1):
        facts.append({"fact_id": f"{envelope_id}:{number}", "statement": "s",
                      "subject": {"class": "ifp:FactorExposure", "id": subject_id, "label": "l"},
                      "values": values,
                      "provenance": {"data_product": None, "owner": None, "valid_from": None, "valid_to": None,
                                     "known_at": None, "quality_score": None, "freshness_ok": True,
                                     "synthetic": True}, "live": False})
    if build is ...:
        build = {"build_id": BUILD_ID, "manifest_ref": "sha256:" + MANIFEST, "projection": claims["projection"],
                 "wall_scope": claims["wall_scope"], "synthetic": True, "resident": True,
                 "built_at": "2026-12-22T08:00:00Z"}
    return sign_envelope({
        "envelope_id": envelope_id, "kind": "graph" if build else "catalog", "cell": "eu", "region": "EU",
        "signer": "query-api", "issued_at": "2026-12-22T08:30:00Z", "session_id": new_id("ses"),
        "run_id": None, "audit_ref": new_id("evt"),
        "operation": {"contract": "risk", "name": operation, "template_version": "1.0.0", "surface": "rest"},
        "build": build, "time_pair": {"mode": "latest", "as_of": "2026-12-18", "known_at": "2026-12-18T20:00:00Z"},
        "versions": {"contract": "1.0.0", "ontology": "1.0.0", "mapping": "sha256:" + "b" * 64,
                     "policy": "sha256:" + "c" * 64, "release": "sha256:" + "d" * 64},
        "facts": facts, "withheld": {"items_outside_view": 0, "standing_restriction_notice": False},
        "truncated": False, "origin": origin})


def test_case_26_33_restriction_check_lists_the_restricted_facts(instance):
    token, claims = instance.session()
    graph = stored(instance, claims, [("FEX-1", {"factor": "FAC-MOMENTUM", "factor_name": "Momentum"}),
                                      ("FEX-2", {"factor": "FAC-SIZE", "factor_name": "FAC-MOMENTUM"})])
    catalog = stored(instance, claims, [("X", {"product": "FAC-MOMENTUM"})], build=None)
    total = stored(instance, claims, [("Y", {"weight_band": "FAC-MOMENTUM"})], origin={
        "cell": "us", "region": "US", "envelope_id": new_id("env"), "signer": "xregion-query",
        "kid": "us.xregion-query.envelope", "audit_ref": new_id("evt")})
    instance.registry.restricted = [{"class": "ifp:RiskFactor", "id": "FAC-MOMENTUM"}]
    instance.registry.last_change = "2026-12-22T09:00:00Z"
    response = instance("ask-service", "POST", "/v1/_platform/restriction_check",
                        json={"envelopes": [graph, catalog, total]}, bearer=token)
    assert response.status_code == 200, response.text
    answer = response.json()
    assert set(answer) == {"checked_at", "restricted_fact_ids", "standing_restriction_notice", "audit_ref"}
    # factor is an entity column; factor_name is text, so the same id there does not count
    assert answer["restricted_fact_ids"] == [graph["body"]["envelope_id"] + ":1"]
    assert answer["standing_restriction_notice"] is True
    assert answer["audit_ref"] == instance.audit.of_type("query.opened")[0]["event_id"]
    assert "FAC-MOMENTUM" not in json.dumps(instance.audit.events)
    assert instance.audit.types() == ["query.opened", "query.closed"]


def test_case_26_restriction_check_refusals(instance):
    token, claims = instance.session()
    good = stored(instance, claims, [("FEX-1", {"factor": "FAC-MOMENTUM"})])
    response = instance("agent-risk-m001", "POST", "/v1/_platform/restriction_check",
                        json={"envelopes": [good]}, bearer=token)
    assert response.status_code == 403 and code_of(response) == "caller_not_allowed"
    broken = copy.deepcopy(good)
    broken["body"]["facts"][0]["statement"] = "changed"
    response = instance("ask-service", "POST", "/v1/_platform/restriction_check",
                        json={"envelopes": [broken]}, bearer=token)
    assert response.status_code == 422 and code_of(response) == "envelope_invalid"
    foreign = stored(instance, claims, [("FEX-1", {"factor": "FAC-SIZE"})], build={
        "build_id": OTHER_BUILD_ID, "manifest_ref": "sha256:" + MANIFEST, "projection": "risk",
        "wall_scope": "eu-m002", "synthetic": True, "resident": True, "built_at": "2026-12-22T08:00:00Z"})
    response = instance("ask-service", "POST", "/v1/_platform/restriction_check",
                        json={"envelopes": [foreign]}, bearer=token)
    assert response.status_code == 403 and code_of(response) == "envelope_foreign_session"
    for body in ({"envelopes": []}, {"envelopes": [good] * 51}, {"envelopes": [good], "x": 1}, {}):
        response = instance("ask-service", "POST", "/v1/_platform/restriction_check", json=body, bearer=token)
        assert response.status_code == 422, body


# ------------------------------------------------------------------ QRY-31: release.loaded


def test_qry_31_release_loaded_carries_the_fingerprints_of_the_baked_files(instance):
    import asyncio

    from app.api import record_release

    instance.audit.fail = True
    pauses = []

    async def sleep(seconds):
        pauses.append(seconds)
        if len(pauses) == 3:
            instance.audit.fail = False

    asyncio.run(record_release(instance.rt, sleep=sleep))
    assert pauses == [1.0, 2.0, 4.0]
    event = instance.audit.of_type("release.loaded")[0]
    release = json.load(open("/app/generated/release.json"))
    assert event["fields"] == {name: release[name] for name in
                               ("release", "ontology_version", "compiler_version", "parts", "contract_versions")}
    assert set(event["fields"]["parts"]) >= {"contracts", "mappings", "policy"}
    assert event["with_session"] is False and event["ids"] == {}
    assert instance.rt.released is True


def test_readyz_names_the_checks_of_the_agents_mode(instance):
    answer = instance(None, "GET", "/readyz").json()
    assert set(answer["checks"]) == {"keys", "generated", "session_service", "policy", "audit", "registry",
                                     "build_creds", "live_db"}
    assert answer["checks"]["keys"] is True and answer["checks"]["generated"] is True
    assert answer["checks"]["build_creds"] is True
    health = instance(None, "GET", "/healthz")
    assert health.json() == {"status": "ok", "service": "query-api", "cell": "eu"}


# ------------------------------------------------------------------ logs and audit fields (case 30, in small)


def test_case_30_logs_and_audit_fields_hold_no_parameter_or_fact_value(instance, capsys):
    instance.ask()
    instance.ask(body={"portfolio": "PRT-EU-M001 ; DROP"})
    out = capsys.readouterr().out
    for secret in ("PRT-EU-M001", "Momentum", "-0.31", "DROP", "throw-away"):
        assert secret not in out
    fields = json.dumps([event["fields"] for event in instance.audit.events])
    for secret in ("PRT-EU-M001", "Momentum", "-0.31"):
        assert secret not in fields


def test_data_subjects_of_classes_that_describe_a_person(instance):
    from app.shaping import data_subjects

    person = instance.rt.generated.person_classes
    assert {"client_contact", "employee", "person"} <= person
    subjects = data_subjects([[ID + "client_contact/CCT-EU-0001", ID + "client/CLI-EU-0001"],
                              [ID + "person/PER-GL-0002"]], person)
    assert subjects == ["data_subject:ClientContact/CCT-EU-0001", "data_subject:Person/PER-GL-0002"]
