"""The stack test of ask-service (level L3, the slim cell): the slice question asked through the REAL
ask-service with rob.risk's REAL Keycloak token, on the real platform of the cell (session-service,
opa, registry, builds, Ontop slots, query-api, llm-gateway with the stub model, the agent
container agent-risk-m001-eu, audit-service). The runner plays the portal.

Test plan cases ASK-11, ASK-12, ASK-16; ASK-17, ASK-19, ASK-20 and ASK-24 belong to later branches
(strict xfail).
"""

from __future__ import annotations

import json
import os
import threading
import time

import httpx
import psycopg
import pytest
from cryptography.hazmat.primitives import serialization
from psycopg.rows import dict_row

import slice_check as sc
from ifp_common.assertion import AssertionSigner

QUERY_URL = "http://query-api-eu:8000"
GATEWAY_URL = "http://llm-gateway-eu:8000"
SESSION_URL = "http://session-service-eu:8000"
TAP_URL = os.environ.get("TAP_URL", "http://tap-risk-m001:8000")


def signer(identity: str) -> AssertionSigner:
    with open(f"/keys/private/{identity}/assertion.key", "rb") as handle:
        return AssertionSigner(identity, "eu", serialization.load_pem_private_key(handle.read(), None))


def as_(identity: str, audience: str, method: str, url: str, path: str, *, bearer=None, body=None):
    headers = {"X-IFP-Assertion": signer(identity).make(audience, method, path)}
    if bearer:
        headers["Authorization"] = "Bearer " + bearer
    return httpx.request(method, url + path, json=body, headers=headers, timeout=60, trust_env=False)


def audit_rows(turn_id: str) -> list[dict]:
    with psycopg.connect(host="audit-db-eu", dbname="audit", user="audit_owner",
                         password=os.environ["AUDIT_DB_PASSWORD"], row_factory=dict_row, connect_timeout=10) as db:
        return list(db.execute(
            "SELECT seq, event_id, event_time, event_type, service, session_id, run_id, turn_id, outcome, reason_code "
            "FROM aud.event WHERE turn_id = %s OR session_id IN (SELECT session_id FROM aud.event WHERE turn_id = %s "
            "AND session_id IS NOT NULL) OR run_id IN (SELECT run_id FROM aud.event WHERE turn_id = %s AND run_id "
            "IS NOT NULL) ORDER BY seq", (turn_id, turn_id, turn_id)).fetchall())


@pytest.fixture(scope="module")
def person() -> str:
    return sc.signin("rob.risk")


@pytest.fixture(scope="module")
def slice_turn(person):
    """ASK-11 and ASK-12 in one turn: the stream is read from the moment the turn exists, each
    event with the moment it arrived."""
    created = sc.ask("POST", "/v1/turns", person, sc.turn_body())
    assert created.status_code == 201, created.text
    made = created.json()
    arrived: list[tuple[float, str, dict]] = []
    client, stream = sc.ask("GET", f"/v1/turns/{made['turn_id']}/events", person, stream=True)
    with client, stream as response:
        assert response.status_code == 200, response.read()
        buffer = ""
        for chunk in response.iter_text():
            buffer += chunk
            while "\n\n" in buffer:
                block, buffer = buffer.split("\n\n", 1)
                for _, kind, data in sc.parse_sse(block + "\n\n"):
                    arrived.append((time.time(), kind, data))
    return made, arrived


def test_ask11_the_slice_question_end_to_end(person, slice_turn):
    made, arrived = slice_turn
    events = [(data["seq"], kind, data) for _, kind, data in arrived]
    order = sc.names(events)
    assert made["route"]["agent"] == "risk" and made["route"]["reason_code"] == "rule"
    assert made["route"]["model_route"] == {"route": "local", "engine": "stub", "rule": "walled-or-resident",
                                            "hosted_configured": False}
    expected = ["status:checking_access", "route", "status:access_confirmed", "status:reading_view",
                "status:calling_operation", "status:writing_answer", "status:filing_answer", "evidence", "text"] \
        + ["citation"] * 8 + ["withheld", "receipt", "done"]
    assert order == expected, order
    by_kind = {kind: data for _, kind, data in events}
    assert by_kind["done"]["status"] == "answered" and by_kind["done"]["evidence_state"] == "verified"
    facts = by_kind["evidence"]["envelope"]["facts"]
    got = [(f["values"]["factor"], f["values"]["weekly_change"], f["values"]["previous_value"],
            f["values"]["exposure_value"]) for f in facts]
    assert got[:3] == sc.EXPECTED_FIRST and len(facts) == 8
    text = by_kind["text"]["text"]
    positions = [text.find(f["statement"].rstrip(".")) for f in facts]
    assert all(p >= 0 for p in positions) and positions == sorted(positions)
    assert not any(marker in json.dumps(events) for marker in sc.MUST_NOT_CONTAIN)
    receipt = by_kind["receipt"]
    assert receipt["audit_ref"].startswith("evt_") and receipt["audit_ref"] == by_kind["done"]["receipt_ref"]
    assert receipt["model"] == {"route": "local", "engine": "stub", "name": "stub", "ran_in": "EU cell",
                                "plan_mode": "guided"}
    assert receipt["operations"][0]["name"] == "factor_exposure_changes" and receipt["dropped_items"] == 0
    # the answer text equals the record: what the audit service filed, read again after a fresh check
    read = sc.ask("GET", f"/v1/turns/{made['turn_id']}", person)
    assert read.status_code == 200, read.text
    stored = read.json()
    assert stored["content_state"] == "shown" and stored["answer"]["text"] == text
    assert stored["question"] == sc.QUESTION and stored["receipt"]["audit_ref"] == receipt["audit_ref"]
    assert [c["verified"] for c in stored["answer"]["citations"]] == [True] * 8


def test_case1_the_audit_trail_of_the_turn(slice_turn):
    made, _ = slice_turn
    rows = audit_rows(made["turn_id"])
    types = [row["event_type"] for row in rows]
    for expected in ("session.opened", "question.received", "run.opened", "query.opened", "query.closed",
                     "model.call.opened", "model.call.closed", "run.closed", "answer.filed", "session.closed"):
        assert expected in types, (expected, types)
    first_session = next(row["session_id"] for row in rows if row["event_type"] == "question.received")
    order = [row["event_type"] for row in rows if row["session_id"] == first_session or row["event_type"] in
             ("run.opened", "run.closed")]
    assert order.index("session.opened") < order.index("question.received") < order.index("run.opened")
    filed = next(row for row in rows if row["event_type"] == "answer.filed")
    closed = next(row for row in rows if row["event_type"] == "session.closed" and row["session_id"] == first_session)
    assert filed["seq"] < closed["seq"] and closed["reason_code"] == "answer_filed"


def test_ask12_no_answer_text_before_answer_filed_is_in_the_audit_trail(slice_turn):
    made, arrived = slice_turn
    rows = audit_rows(made["turn_id"])
    filed = next(row for row in rows if row["event_type"] == "answer.filed")
    filed_at = filed["event_time"].timestamp()
    for moment, kind, data in arrived:
        if kind in ("text", "citation", "evidence", "receipt"):
            assert moment >= filed_at - 0.5, (kind, moment, filed_at)  # same kernel clock; 0.5 s for rounding
    kinds = [kind for _, kind, _ in arrived]
    assert kinds.index("text") > [i for i, (_, k, d) in enumerate(arrived)
                                  if k == "status" and d["code"] == "filing_answer"][0]


def test_ask16_after_filing_the_turns_session_token_is_refused_at_query_api_and_the_gateway(slice_turn):
    made, _ = slice_turn
    tapped = httpx.get(TAP_URL + "/_tap/tokens", timeout=10).json()
    run_ids = [entry["run_id"] for entry in tapped]
    with psycopg.connect(host="platform-db-eu", dbname="ask", user="ask_app",
                         password=os.environ["ASK_DB_PASSWORD"], row_factory=dict_row, connect_timeout=10) as db:
        row = db.execute("SELECT session_id, run_id FROM ask.turn WHERE turn_id = %s", (made["turn_id"],)).fetchone()
    assert row["run_id"] in run_ids
    token = next(entry["token"] for entry in tapped if entry["run_id"] == row["run_id"])
    query = as_("agent-risk-m001", "query-api", "POST", QUERY_URL, "/v1/risk/factor_exposure_changes",
                bearer=token, body={"portfolio": "PRT-EU-M001"})
    assert query.status_code == 401 and query.json()["error"]["code"] == "session_closed", query.text
    step = as_("agent-risk-m001", "llm-gateway", "POST", GATEWAY_URL, f"/v1/runs/{row['run_id']}/steps",
               bearer=token, body={})
    assert step.status_code == 401 and step.json()["error"]["code"] == "session_closed", step.text
    state = as_("llm-gateway", "session-service", "GET", SESSION_URL, f"/v1/sessions/{row['session_id']}/state")
    assert state.json()["open"] is False and state.json()["close_reason"] == "answer_filed"


def test_the_stream_of_a_finished_turn_resumes_after_the_last_event_id(person, slice_turn):
    made, arrived = slice_turn
    path = f"/v1/turns/{made['turn_id']}/events"
    response = httpx.get(sc.ASK_URL + path, headers={
        "X-IFP-Assertion": sc.portal_signer().make("ask-service", "GET", path), "Authorization": "Bearer " + person,
        "Last-Event-ID": "10"}, timeout=60, trust_env=False)
    again = sc.parse_sse(response.text)
    assert [seq for seq, _, _ in again] == list(range(11, len(arrived) + 1))


def test_another_person_cannot_read_the_turn(slice_turn):
    made, _ = slice_turn
    other = sc.signin("clara.client")
    response = sc.ask("GET", f"/v1/turns/{made['turn_id']}", other)
    assert response.status_code == 404 and response.json()["error"]["code"] == "not_found"


# ------------------------------------------------------------------ later branches


def _restrict(fact_entity: str) -> httpx.Response:
    """Add a restriction on one entity, as oversight-service does it (branch 31): carl.compliance
    requests at session-service, cora.compliance approves, the one-use approval token goes to the
    registry with oversight-service's assertion. Each person acts with their own sign-in."""
    entities = [{"class": "ifp:FactorExposure", "id": fact_entity}]
    carl, cora = sc.signin("carl.compliance"), sc.signin("cora.compliance")
    asked = as_("oversight-service", "session-service", "POST", SESSION_URL, "/v1/approvals", bearer=carl,
                body={"kind": "restriction_add", "target": {"entities": entities}, "reason_code": "correction"})
    assert asked.status_code == 201, asked.text
    approval_id = asked.json()["approval_id"]
    decided = as_("oversight-service", "session-service", "POST", SESSION_URL,
                  f"/v1/approvals/{approval_id}/decision", bearer=cora, body={"decision": "approve"})
    assert decided.status_code == 200, decided.text
    token = as_("oversight-service", "session-service", "POST", SESSION_URL, f"/v1/approvals/{approval_id}/token",
                bearer=cora)
    assert token.status_code == 201, token.text
    path = "/v1/restrictions"
    headers = {"X-IFP-Assertion": signer("oversight-service").make("registry-api", "POST", path),
               "X-IFP-Approval": token.json()["approval_token"]}
    return httpx.post("http://registry-api-eu:8000" + path, json={"entities": entities, "reason_code": "correction"},
                      headers=headers, timeout=60, trust_env=False)


@pytest.mark.xfail(strict=True, reason="branch 32 feat/portal-history-and-reopen (restrictions: branch 31)")
def test_ask17_a_follow_up_gets_history_from_ask_service_without_facts_restricted_since(person, slice_turn):
    made, arrived = slice_turn
    restricted = _restrict("FXP-PRT-EU-M001-FAC-MOMENTUM")
    assert restricted.status_code == 201, restricted.text
    follow = sc.ask("POST", "/v1/turns", person, sc.turn_body("And which moved least?", made["conversation_id"]))
    assert follow.status_code == 201
    events, _ = sc.follow(person, follow.json()["turn_id"])
    assert events[-1][2]["status"] == "answered"


@pytest.mark.xfail(strict=True, reason="branch 32 feat/portal-history-and-reopen (restrictions: branch 31)")
def test_ask19_a_reopened_answer_shows_only_the_notice_after_a_restriction(person, slice_turn):
    made, _ = slice_turn
    assert sc.ask("GET", f"/v1/turns/{made['turn_id']}", person).json()["content_state"] == "shown"
    restricted = _restrict("FXP-PRT-EU-M001-FAC-VALUE")
    assert restricted.status_code == 201, restricted.text
    assert sc.ask("GET", f"/v1/turns/{made['turn_id']}", person).json()["content_state"] == "restricted_since"


@pytest.mark.xfail(strict=True, reason="branch 32 feat/portal-history-and-reopen: the entitlement changed in "
                                       "Keycloak by the realm's administration")
def test_ask20_a_reopen_after_the_entitlement_is_removed_in_keycloak_is_refused(person, slice_turn):
    made, _ = slice_turn
    admin = os.environ.get("KEYCLOAK_ADMIN_PASSWORD")
    assert admin, "no administration of the realm in this test"
    response = sc.ask("GET", f"/v1/turns/{made['turn_id']}", person)
    assert response.status_code == 403


@pytest.mark.xfail(strict=True, reason="branch 35 feat/proof-barrier-and-contract-tests: the search of every "
                                       "log after the suites (checks/l3.sh searches ask-service's log in small)")
def test_ask24_no_marker_value_or_test_question_in_any_log_after_the_suites():
    assert os.path.exists("/logs/all.txt")
