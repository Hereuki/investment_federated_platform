"""POST /v1/sessions (api/session-service.md, 5.3): test plan cases SES-01 to SES-07, SES-16,
SES-20, SES-22, and the contract's own cases 1 to 11 and 16 (section 11).

The policy engine is the real one (opa with the generated bundle) unless a test needs it to
say no, nothing, or to be away.
"""

from __future__ import annotations

import datetime

import pytest

from conftest import SUBS, FakeOpa, decode, error_code, session_body
from ifp_common import clock
from ifp_common.session import verify_session_token

PATH = "/v1/sessions"


def opened(call, person="ria.one", **body):
    return call("ask-service", "POST", PATH, json=session_body(**body), bearer=call.parts.realm.token(person))


# ------------------------------------------------------------------ SES-01: the happy path


def test_ses01_a_risk_analyst_gets_a_session_for_one_mandate(call, parts):
    body = session_body("eu-m001", "risk")
    response = call("ask-service", "POST", PATH, json=body, bearer=parts.realm.token("ria.one"))
    assert response.status_code == 201, response.text
    answer = response.json()
    assert set(answer) == {"session_token", "session", "audit_ref"}

    # The token verifies with the shared library, as every accepting service checks it.
    claims = verify_session_token(answer["session_token"], "query-api", parts.keys.keyset())
    header, raw = decode(answer["session_token"])
    assert header == {"alg": "EdDSA", "typ": "ifp-session+jwt", "kid": "eu.session-service.session"}
    assert raw["wall_scope"] == "eu-m001" and raw["walls"] == ["M-EU-001"] and raw["all_walls"] is False
    assert raw["region"] == "EU" and raw["cell"] == "eu"
    assert raw["purpose"] == "risk_oversight"
    assert (raw["run"], raw["cnv"], raw["trn"], raw["qh"]) == (
        body["run_id"], body["conversation_id"], body["turn_id"], body["question_hash"])
    assert raw["exp"] - raw["iat"] == 600 and raw["nbf"] == raw["iat"]
    assert raw["kind"] == "agent" and raw["sub"] == "person:" + SUBS["ria.one"] and raw["sub_type"] == "person"
    assert raw["roles"] == ["risk-analyst"]
    assert (raw["agent"], raw["projection"], raw["contract"], raw["holder"]) == ("risk", "risk", "risk",
                                                                                   "agent-risk-m001")
    assert raw["aud"] == ["query-api", "llm-gateway", "graph-slot", "catalog-api", "audit-service"]  # case 30
    assert raw["flags"] == {"steward": False, "oversight": False, "aggregate_only": False,
                            "all_walls_basis": None, "approval_id": None, "all_walls_exp": None}
    assert raw["sid"] == raw["jti"] and raw["iss"] == "session-service"
    assert raw["tp"] == {"mode": "latest"}
    assert claims.pdi == raw["pdi"]

    # The facts in clear are the token's.
    session = answer["session"]
    assert session["sid"] == raw["sid"] and session["wall_scope"] == "eu-m001" and session["walls"] == ["M-EU-001"]
    assert session["policy_decision_id"] == raw["pdi"]
    assert session["expires_at"] == clock.ts(datetime.datetime.fromtimestamp(raw["exp"], datetime.timezone.utc))
    assert set(session) == {"sid", "kind", "sub", "agent", "projection", "contract", "holder", "wall_scope", "walls",
                            "all_walls", "region", "purpose", "run_id", "conversation_id", "turn_id", "time_pair",
                            "issued_at", "expires_at", "policy_decision_id"}

    # One row; session.opened written before the answer, with the row's ids.
    assert list(parts.store.rows) == [raw["sid"]]
    row = parts.store.rows[raw["sid"]]
    assert row["wall_scope"] == "eu-m001" and row["closed_at"] is None and row["policy_decision_id"] == raw["pdi"]
    [event] = parts.audit.of_type("session.opened")
    assert answer["audit_ref"] == event["event_id"]
    assert event["ids"] == {"session_id": raw["sid"], "actor": "person:" + SUBS["ria.one"], "wall_scope": "eu-m001",
                            "run_id": body["run_id"], "turn_id": body["turn_id"],
                            "conversation_id": body["conversation_id"], "decision_id": raw["pdi"]}
    assert event["fields"] == {"kind": "agent", "agent": "risk", "contract": "risk", "purpose": "risk_oversight",
                               "holder": "agent-risk-m001", "time_mode": "latest", "all_walls": False,
                               "all_walls_basis": None, "approval_id": None, "expires_at": session["expires_at"],
                               "asked_by": "ask-service"}


def test_ses01_a_fixed_time_pair_is_carried(call, parts):
    tp = {"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"}
    response = opened(call, time_pair=tp)
    assert response.status_code == 201, response.text
    assert decode(response.json()["session_token"])[1]["tp"] == tp
    assert parts.audit.of_type("session.opened")[0]["fields"]["time_mode"] == "fixed"


def test_ses01_a_session_without_a_question(call, parts):
    response = opened(call, conversation_id=None, turn_id=None, run_id=None, question_hash=None)
    assert response.status_code == 201, response.text
    raw = decode(response.json()["session_token"])[1]
    assert (raw["run"], raw["cnv"], raw["trn"], raw["qh"]) == (None, None, None, None)


def test_ses01_each_agent_of_the_role_on_its_scopes(call, parts):
    # rob.risk: risk on both mandates, research on the public scope (demo-world.md, 4).
    for context, agent, holder in (("eu-m001", "risk", "agent-risk-m001"), ("eu-m002", "risk", "agent-risk-m002"),
                                   ("eu-public", "research", "agent-research-public")):
        response = opened(call, "rob.risk", context_id=context, agent=agent)
        assert response.status_code == 201, (context, response.text)
        assert decode(response.json()["session_token"])[1]["holder"] == holder


# ------------------------------------------------------------------ SES-02: a scope outside the claims


def test_ses02_the_same_person_asking_for_m002_is_refused_without_opa(call, parts):
    fake = FakeOpa("allow")
    parts.runtime.opa = fake.engine()
    response = opened(call, "ria.one", context_id="eu-m002")
    assert response.status_code == 403 and error_code(response) == "not_entitled"
    assert fake.inputs == []  # opa is not needed to refuse
    assert parts.store.rows == {}
    [event] = parts.audit.of_type("session.refused")
    assert response.json()["error"]["audit_ref"] == event["event_id"]
    assert event["outcome"] == "refused" and event["reason_code"] == "not_entitled"
    assert event["ids"] == {"actor": "person:" + SUBS["ria.one"], "wall_scope": "eu-m002"}
    assert event["fields"] == {"kind": "agent", "agent": "risk", "policy_reasons": ["not_entitled"]}
    assert parts.audit.of_type("session.opened") == []


def test_contract_case3_clara_asks_for_m002(call, parts):
    response = opened(call, "clara.client", context_id="eu-m002", agent="client")
    assert error_code(response) == "not_entitled" and response.status_code == 403
    assert len(parts.audit.of_type("session.refused")) == 1


def test_a_refusal_is_returned_when_the_audit_event_cannot_be_written(call, parts):
    parts.audit.fail_types.add("session.refused")
    response = opened(call, "ria.one", context_id="eu-m002")
    assert error_code(response) == "not_entitled" and response.json()["error"]["audit_ref"] is None


# ------------------------------------------------------------------ SES-03: the second check is opa's own


def test_ses03_opa_refuses_a_scope_outside_the_claims_when_the_own_check_is_bypassed(call, parts, monkeypatch):
    import app.api

    monkeypatch.setattr(app.api, "entitled", lambda *args: True)  # in this unit test only
    response = opened(call, "ria.one", context_id="eu-m002")
    assert response.status_code == 403 and error_code(response) == "policy_denied"
    assert parts.store.rows == {} and parts.audit.of_type("session.opened") == []
    [event] = parts.audit.of_type("session.refused")
    assert "wall_not_entitled" in event["fields"]["policy_reasons"]  # "scope not within entitlements"
    assert event["ids"]["decision_id"]


def test_ses03_opa_also_refuses_the_other_rules(call, parts, monkeypatch):
    import app.api

    monkeypatch.setattr(app.api, "entitled", lambda *args: True)
    cases = {
        ("clara.client", "eu-m001", "risk"): "role_agent_not_allowed",
        ("rob.risk", "eu-public", "risk"): "no_agent_for_scope",
        ("ulf.risk", "eu-m001", "risk"): "region_not_entitled",
    }
    for (person, context, agent), reason in cases.items():
        response = opened(call, person, context_id=context, agent=agent)
        assert error_code(response) == "policy_denied", (person, response.text)
        assert reason in parts.audit.of_type("session.refused")[-1]["fields"]["policy_reasons"]
    assert parts.store.rows == {}


# ------------------------------------------------------------------ SES-04: no answer means no


@pytest.mark.parametrize("mode,status,code", [
    ("down", 503, "policy_unavailable"),
    ("nothing", 403, "policy_denied"),
    ("not_true", 403, "policy_denied"),
    ("error", 403, "policy_denied"),
    ("deny", 403, "policy_denied"),
])
def test_ses04_no_answer_from_opa_is_a_refusal(call, parts, mode, status, code):
    parts.runtime.opa = FakeOpa(mode).engine()
    response = opened(call)
    assert (response.status_code, error_code(response)) == (status, code)
    assert parts.store.rows == {} and parts.audit.of_type("session.opened") == []
    assert parts.audit.of_type("session.refused")[0]["reason_code"] == code


def test_ses04_a_decision_id_is_made_when_opa_sends_none(call, parts):
    # The real opa runs with its decision log off: no decision_id in the answer.
    response = opened(call)
    pdi = decode(response.json()["session_token"])[1]["pdi"]
    assert len(pdi) == 36 and pdi.count("-") == 4


def test_ses04_the_input_has_exactly_the_contracts_fields(call, parts):
    fake = FakeOpa("allow")
    parts.runtime.opa = fake.engine()
    assert opened(call).status_code == 201
    [given] = fake.inputs
    assert given == {
        "cell": "eu", "region": "EU", "caller": "ask-service", "kind": "agent",
        "subject": {"type": "person", "id": SUBS["ria.one"], "auth_time": given["subject"]["auth_time"]},
        "entitlements": {"roles": ["risk-analyst"], "regions": ["EU"], "mandates": ["M-EU-001"],
                         "restricted_lists": [], "walls": ["M-EU-001"]},
        "requested": {"wall_scope": "eu-m001", "agent": "risk", "contract": "risk", "purpose": "risk_oversight",
                      "all_walls": False, "all_walls_basis": None, "aggregate_only": False},
        "approval": None,
    }
    assert isinstance(given["subject"]["auth_time"], int)


# ------------------------------------------------------------------ SES-05: the Keycloak token


@pytest.mark.parametrize("case,changes,status,code", [
    ("wrong issuer", {"iss": "http://keycloak:8080/realms/ifp"}, 401, "keycloak_token_invalid"),
    ("expired", {"exp": "past"}, 401, "keycloak_token_invalid"),
    ("sign-in token, not exchanged", {"aud": "ifp-portal-eu"}, 401, "keycloak_wrong_audience"),
    ("audience of the other cell", {"aud": "ifp-platform-us"}, 401, "keycloak_wrong_audience"),
    ("obtained by another client", {"azp": "some-client"}, 403, "keycloak_client_not_allowed"),
    ("the other cell's portal", {"azp": "ifp-portal-us"}, 403, "keycloak_client_not_allowed"),
])
def test_ses05_each_wrong_token_is_refused_with_its_reason(call, parts, case, changes, status, code):
    if changes.get("exp") == "past":
        now = int(clock.now().timestamp())
        changes = {"exp": now - 10, "iat": now - 310}
    token = parts.realm.token("ria.one", **changes)
    response = call("ask-service", "POST", PATH, json=session_body(), bearer=token)
    assert (response.status_code, error_code(response)) == (status, code), case
    assert parts.store.rows == {}
    [event] = parts.audit.of_type("call.refused")
    assert event["reason_code"] == code and event["fields"] == {"caller": "ask-service", "path": PATH,
                                                                "method": "POST"}
    assert response.json()["error"]["audit_ref"] == event["event_id"]


def test_ses05_a_wrong_signature_and_no_token(call, parts):
    from cryptography.hazmat.primitives.asymmetric import rsa

    stranger = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    response = call("ask-service", "POST", PATH, json=session_body(), bearer=parts.realm.token(key=stranger))
    assert (response.status_code, error_code(response)) == (401, "keycloak_token_invalid")
    response = call("ask-service", "POST", PATH, json=session_body())
    assert (response.status_code, error_code(response)) == (401, "unauthenticated")
    response = call("ask-service", "POST", PATH, json=session_body(), headers={"Authorization": "Basic abc"})
    assert (response.status_code, error_code(response)) == (401, "keycloak_token_invalid")


def test_ses05_the_reasons_differ_in_the_log(call, parts, capsys):
    import json

    now = int(clock.now().timestamp())
    for changes in ({"iss": "http://evil/realms/ifp"}, {"exp": now - 10, "iat": now - 310}):
        call("ask-service", "POST", PATH, json=session_body(), bearer=parts.realm.token(**changes))
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    whys = [line["detail"]["why"] for line in lines if line["event"] == "keycloak_token_check_failed"]
    assert whys == ["issuer", "expired"]


def test_keycloak_unreachable_and_nothing_cached(call, parts):
    parts.realm.up = False
    response = opened(call)
    assert (response.status_code, error_code(response)) == (503, "identity_unavailable")


# ------------------------------------------------------------------ the assertion (contract case 9)


def test_case9_the_assertion_is_checked_first(call, parts):
    token = parts.realm.token()
    body = session_body()
    assert error_code(call(None, "POST", PATH, json=body, bearer=token)) == "assertion_missing"
    assertion = parts.keys.assertion("ask-service", "POST", PATH)
    headers = {"X-IFP-Assertion": assertion, "Authorization": "Bearer " + token}
    assert call.client.post(PATH, json=body, headers=headers).status_code == 201
    assert error_code(call.client.post(PATH, json=session_body(), headers=headers)) == "assertion_replayed"
    wrong_aud = parts.keys.assertion("ask-service", "POST", PATH, audience="registry-api")
    assert error_code(call.client.post(PATH, json=body, headers={"X-IFP-Assertion": wrong_aud,
                                                                 "Authorization": "Bearer " + token})) \
        == "assertion_wrong_audience"
    other_cell = parts.keys.assertion("ask-service", "POST", PATH, cell="us")
    assert error_code(call.client.post(PATH, json=body, headers={"X-IFP-Assertion": other_cell,
                                                                 "Authorization": "Bearer " + token})) == "wrong_cell"
    for stranger in ("agent-risk-m001", "wall-tests", "oversight-service"):
        response = call(stranger, "POST", PATH, json=session_body(), bearer=token)
        assert (response.status_code, error_code(response)) == (403, "caller_not_allowed"), stranger
    # A Keycloak token is never looked at for a caller that did not identify itself.
    response = call(None, "POST", PATH, json=session_body(), bearer="not-a-token")
    assert error_code(response) == "assertion_missing"
    assert len(parts.store.rows) == 1


# ------------------------------------------------------------------ SES-06: one scope, one run id


@pytest.mark.parametrize("change", [
    {"context_id": ["eu-m001", "eu-m002"]},
    {"wall_scopes": ["eu-m001", "eu-m002"]},
    {"walls": ["M-EU-001"]},
    {"holder": "agent-risk-m002"},
    {"run_id": None},
    {"run_id": ...},
    {"run_id": "run_123"},
    {"question_hash": None},
    {"conversation_id": "cnv_" + "0" * 31},
    {"turn_id": 7},
    {"agent": "steward"},
    {"time_pair": {"mode": "fixed", "as_of": "2026-06-30"}},
    {"time_pair": {"mode": "fixed", "as_of": "2026-07-16", "known_at": "2026-07-15T23:59:59Z"}},
    {"time_pair": {"mode": "fixed", "as_of": "2026-06-30", "known_at": "2999-01-01T00:00:00Z"}},
    {"time_pair": {"mode": "latest", "as_of": "2026-06-30"}},
    {"context_id": ...},
])
def test_ses06_and_case10_a_request_of_the_wrong_shape_is_refused(call, parts, change):
    body = session_body()
    body.update(change)
    body = {name: value for name, value in body.items() if value is not ...}
    response = call("ask-service", "POST", PATH, json=body, bearer=parts.realm.token("rob.risk"))
    assert (response.status_code, error_code(response)) == (422, "validation_failed"), change
    assert parts.store.rows == {}


def test_ses06_two_scopes_in_one_text_name_no_scope(call, parts):
    for text in ("eu-m001,eu-m002", "eu-m001 eu-m002", "eu-m001|eu-m002", "eu-m00*"):
        response = opened(call, "rob.risk", context_id=text)
        assert error_code(response) == "not_entitled", text
    assert parts.store.rows == {}
    # The text is not an id: it is not written to the audit trail as one.
    assert all("wall_scope" not in event["ids"] for event in parts.audit.of_type("session.refused"))


def test_case11_every_issued_token_names_one_scope(call, parts):
    for person, context, agent in (("rob.risk", "eu-m001", "risk"), ("rob.risk", "eu-public", "research"),
                                   ("rita.research", "eu-rl01", "research"), ("tom.trader", "eu-m001", "trading"),
                                   ("olga.ops", "eu-public", "ops")):
        response = opened(call, person, context_id=context, agent=agent)
        assert response.status_code == 201, (person, response.text)
        raw = decode(response.json()["session_token"])[1]
        scope = parts.policy.scope(context)
        assert isinstance(raw["wall_scope"], str) and raw["wall_scope"] == context
        assert raw["walls"] == sorted(scope.walls)


# ------------------------------------------------------------------ SES-04 / case 4, 5


def test_case4_a_scope_of_the_other_cell_and_the_all_walls_scope(call, parts):
    for context, person in (("us-m001", "gina.global"), ("eu-all", "carl.compliance"), ("eu-nothing", "rob.risk"),
                            ("us-public", "olga.ops")):
        agent = "ops" if person in ("carl.compliance", "olga.ops") else "risk"
        response = opened(call, person, context_id=context, agent=agent)
        assert (response.status_code, error_code(response)) == (403, "not_entitled"), context


def test_case5_role_may_not_use_the_agent_and_no_standing_build(call, parts):
    assert error_code(opened(call, "clara.client", context_id="eu-m001", agent="risk")) == "not_entitled"
    assert error_code(opened(call, "rob.risk", context_id="eu-public", agent="risk")) == "not_entitled"
    assert error_code(opened(call, "nina.none", context_id="eu-public", agent="research")) == "not_entitled"
    assert parts.store.rows == {}


def test_a_wall_of_another_cell_or_unregistered_counts_nowhere(call, parts):
    # max.many holds M-US-001 and an unregistered wall; neither opens anything in this cell.
    assert opened(call, "max.many", context_id="eu-m002").status_code == 201
    assert error_code(opened(call, "max.many", context_id="us-m001")) == "not_entitled"


# ------------------------------------------------------------------ SES-16 / case 7: the audit service


def test_ses16_no_token_when_session_opened_cannot_be_written(call, parts):
    parts.audit.fail_types.add("session.opened")
    response = opened(call)
    assert (response.status_code, error_code(response)) == (503, "audit_unavailable")
    assert "session_token" not in response.text
    assert parts.store.rows == {} and parts.store.rolled_back == 1


def test_the_database_away(call, parts):
    parts.store.up = False
    response = opened(call)
    assert (response.status_code, error_code(response)) == (503, "platform_db_unavailable")
    assert parts.audit.of_type("session.opened") == []


# ------------------------------------------------------------------ SES-20: 200 group claims


def test_ses20_a_token_with_200_groups_is_accepted_and_the_session_token_stays_small(call, parts):
    groups = ["/roles/risk-analyst", "/regions/EU", "/mandates/M-EU-001"] + \
        [f"/mandates/KCK10-{n:03d}" for n in range(1, 201)]
    token = parts.realm.token("ria.one", groups=groups)
    assert len(token) > 6000
    response = call("ask-service", "POST", PATH, json=session_body(), bearer=token)
    assert response.status_code == 201, response.text
    session_token = response.json()["session_token"]
    assert len(session_token) < 2000
    raw = decode(session_token)[1]
    assert raw["walls"] == ["M-EU-001"] and "KCK10-001" not in session_token
    assert "ifp_groups" not in raw


# ------------------------------------------------------------------ SES-22: purposes


def test_ses22_a_purpose_not_in_the_policy_is_refused(call, parts, monkeypatch):
    from app.policydata import Contract

    # A contract whose purpose policy/purposes.yaml does not list: the service would carry it,
    # opa refuses it (purpose_mismatch) and no token is issued.
    bogus = Contract(contract="risk", caller_kind="agent", agent="risk", system=None, projection="risk",
                     purpose="market_manipulation")
    monkeypatch.setattr(type(parts.policy), "agent_contract", lambda self, agent: bogus)
    response = opened(call)
    assert (response.status_code, error_code(response)) == (403, "policy_denied")
    assert "purpose_mismatch" in parts.audit.of_type("session.refused")[0]["fields"]["policy_reasons"]
    assert parts.store.rows == {}


def test_ses22_the_purpose_is_never_taken_from_the_request(call, parts):
    response = call("ask-service", "POST", PATH, json=session_body(purpose="trading"),
                    bearer=parts.realm.token("ria.one"))
    assert error_code(response) == "validation_failed"


def test_ses22_every_contract_purpose_is_listed_in_the_policy(policy):
    for contract in policy.contracts.values():
        assert contract.purpose in policy.purposes, contract.contract
