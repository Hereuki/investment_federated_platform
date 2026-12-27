"""The stack test of ask-service (level L3, the slim cell): the slice question asked through the REAL
ask-service with rob.risk's REAL Keycloak token, on the real platform of the cell (session-service,
opa, registry, builds, Neo4j slots, query-api, llm-gateway with the stub model, the agent
container agent-risk-m001-eu, audit-service). The runner plays the portal.

Test plan cases ASK-11, ASK-12, ASK-16; branch 32: ASK-17, ASK-18, ASK-19, ASK-20 (two phases, see
checks/l3.sh), QRY-21, AUD-08, AUD-09 on the real services; the restriction step needs branch 31
(strict xfail "needs 31"); ASK-24 (L4) passes in the barrier suite, tests/wall/check.sh part 6 (strict xfail here).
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


# ------------------------------------------------------------------ branch 32: follow-ups, reopening, the release

AUDIT_URL = "http://audit-service-eu:8000"
FOLLOW_UP = "And which of these factor exposures moved least this week in mandate M-EU-001?"


def audit_query(sql: str, params: tuple) -> list[dict]:
    with psycopg.connect(host="audit-db-eu", dbname="audit", user="audit_owner",
                         password=os.environ["AUDIT_DB_PASSWORD"], row_factory=dict_row, connect_timeout=10) as db:
        return list(db.execute(sql, params).fetchall())


def history_turns(turn_id: str) -> int | None:
    """run.opened of the turn's run (written by llm-gateway): how many history turns it received."""
    rows = audit_query("SELECT fields->>'history_turns' AS h FROM aud.event WHERE event_type = 'run.opened' "
                       "AND turn_id = %s ORDER BY seq DESC LIMIT 1", (turn_id,))
    return int(rows[0]["h"]) if rows and rows[0]["h"] is not None else None


def ask_row(turn_id: str) -> dict:
    with psycopg.connect(host="platform-db-eu", dbname="ask", user="ask_app",
                         password=os.environ["ASK_DB_PASSWORD"], row_factory=dict_row, connect_timeout=10) as db:
        return db.execute("SELECT session_id, run_id, answer_ref FROM ask.turn WHERE turn_id = %s",
                          (turn_id,)).fetchone()


def cited_subject(stored: dict) -> dict | None:
    """The subject of the first verified cited fact of a stored turn (5.6)."""
    cited = [c["fact_id"] for c in (stored.get("answer") or {}).get("citations", []) if c.get("verified")]
    for item in stored.get("evidence") or []:
        for fact in item["envelope"].get("facts") or []:
            if fact["fact_id"] in cited and (fact.get("subject") or {}).get("id"):
                return {"class": fact["subject"]["class"], "id": fact["subject"]["id"]}
    return None


def _approved_token(kind: str, target: dict) -> str:
    """Branch 31, as oversight-service does it (api/oversight-service.md 5.8, 5.10): carl.compliance
    requests at session-service, cora.compliance approves, the one-use approval token is issued.
    Each person acts with their own sign-in; the slim cell has no oversight-service container, so
    this test makes oversight-service's calls with its assertion key."""
    carl, cora = sc.signin("carl.compliance"), sc.signin("cora.compliance")
    asked = as_("oversight-service", "session-service", "POST", SESSION_URL, "/v1/approvals", bearer=carl,
                body={"kind": kind, "target": target, "reason_code": "correction"})
    assert asked.status_code == 201, asked.text
    approval_id = asked.json()["approval_id"]
    decided = as_("oversight-service", "session-service", "POST", SESSION_URL,
                  f"/v1/approvals/{approval_id}/decision", bearer=cora, body={"decision": "approve"})
    assert decided.status_code == 200, decided.text
    token = as_("oversight-service", "session-service", "POST", SESSION_URL, f"/v1/approvals/{approval_id}/token",
                bearer=cora)
    assert token.status_code == 201, token.text
    return token.json()["approval_token"]


def restrict_by_two_people(subject: dict) -> str:
    """A restriction on one entity, executed at registry-api with the approval token."""
    approval = _approved_token("restriction_add", {"entities": [subject]})
    path = "/v1/restrictions"
    headers = {"X-IFP-Assertion": signer("oversight-service").make("registry-api", "POST", path),
               "X-IFP-Approval": approval}
    response = httpx.post("http://registry-api-eu:8000" + path, json={"entities": [subject], "reason_code": "correction"},
                          headers=headers, timeout=60, trust_env=False)
    assert response.status_code == 201, response.text
    return response.json()["restriction_id"]


def lift(restriction_id: str) -> httpx.Response:
    """The restriction lifted by two people (kind restriction_remove, target {restriction_id}:
    tokens.md 5.2; registry-api.md 5.5), as oversight-service does it (oversight-service.md 5.10)."""
    approval = _approved_token("restriction_remove", {"restriction_id": restriction_id})
    path = f"/v1/restrictions/{restriction_id}"
    headers = {"X-IFP-Assertion": signer("oversight-service").make("registry-api", "DELETE", path),
               "X-IFP-Approval": approval}
    return httpx.delete("http://registry-api-eu:8000" + path, headers=headers, timeout=60, trust_env=False)


def open_session(person: str, context_id: str, agent: str) -> str:
    """A session without a run, as ask-service opens one to reopen a stored answer (5.6 step 2)."""
    body = {"context_id": context_id, "agent": agent, "time_pair": {"mode": "latest"}, "conversation_id": None,
            "turn_id": None, "run_id": None, "question_hash": None}
    response = as_("ask-service", "session-service", "POST", SESSION_URL, "/v1/sessions", bearer=person, body=body)
    assert response.status_code == 201, response.text
    return response.json()["session_token"]


@pytest.fixture(scope="module")
def follow_up(person, slice_turn):
    made, _ = slice_turn
    created = sc.ask("POST", "/v1/turns", person, sc.turn_body(FOLLOW_UP, made["conversation_id"]))
    assert created.status_code == 201, created.text
    follow = created.json()
    events, _ = sc.follow(person, follow["turn_id"])
    return follow, events


def test_ask17_the_gateway_receives_history_built_by_ask_service_and_the_agent_no_earlier_turn(slice_turn, follow_up):
    import hashlib

    made, _ = slice_turn
    follow, events = follow_up
    assert follow["conversation_id"] == made["conversation_id"] and follow["seq"] == 2
    assert events[-1][1] == "done" and events[-1][2]["status"] == "answered", events[-1:]
    # the gateway received the earlier turn, rebuilt by ask-service from the audit store
    assert (history_turns(follow["turn_id"]) or 0) >= 1
    # the history was fetched for that purpose: answer.reopened, purpose history, stage released
    first_ref = ask_row(made["turn_id"])["answer_ref"]
    released = audit_query("SELECT fields FROM aud.event WHERE event_type = 'answer.reopened' "
                           "AND fields->>'answer_ref' = %s AND fields->>'purpose' = 'history'", (first_ref,))
    assert released, "no answer.reopened with purpose history for the earlier turn"
    # the agent received this turn's question only: no history field, no earlier question
    run_id = ask_row(follow["turn_id"])["run_id"]
    tapped = [entry for entry in httpx.get(TAP_URL + "/_tap/tokens", timeout=10).json() if entry["run_id"] == run_id]
    assert len(tapped) == 1
    assert tapped[0]["keys"] == ["cross_region", "plan_mode", "question", "run_id", "time_pair"]
    assert tapped[0]["question_sha256"] == hashlib.sha256(FOLLOW_UP.encode()).hexdigest()


def test_ask18_a_follow_up_naming_another_context_is_pinned(person, slice_turn):
    made, _ = slice_turn
    body = sc.turn_body(FOLLOW_UP, made["conversation_id"])
    body["context_id"] = "eu-m002"
    response = sc.ask("POST", "/v1/turns", person, body)
    assert response.status_code == 409 and response.json()["error"]["code"] == "conversation_pinned"


def test_ask19_first_half_a_reopened_answer_opens_and_leaves_two_events(person, slice_turn):
    made, _ = slice_turn
    read = sc.ask("GET", f"/v1/turns/{made['turn_id']}", person)
    assert read.status_code == 200 and read.json()["content_state"] == "shown"
    ref = read.json()["receipt"]["audit_ref"]
    rows = audit_query("SELECT service, fields FROM aud.event WHERE event_type = 'answer.reopened' "
                       "AND fields->>'answer_ref' = %s ORDER BY seq", (ref,))
    released = [r for r in rows if r["service"] == "audit-service" and r["fields"].get("purpose") == "reopen"]
    states = [r["fields"].get("state") for r in rows if r["service"] == "ask-service"]
    assert released and "shown" in states


def test_ask17_ask19_after_a_restriction_on_a_cited_fact(person, slice_turn, follow_up):
    made, _ = slice_turn
    stored = sc.ask("GET", f"/v1/turns/{made['turn_id']}", person).json()
    subject = cited_subject(stored)
    assert subject is not None
    restriction_id = restrict_by_two_people(subject)
    try:
        # ASK-19: the text is not shown, only the question (the screen adds the "since restricted" notice)
        after = sc.ask("GET", f"/v1/turns/{made['turn_id']}", person).json()
        assert after["content_state"] == "restricted_since" and after["question"] == sc.QUESTION
        assert after["answer"] is None and after["evidence"] == []
        assert subject["id"] not in json.dumps(after)
        # ASK-17: a later follow-up's history leaves out every earlier turn that cites the fact
        follow, _ = follow_up
        still_shown = sum(sc.ask("GET", f"/v1/turns/{t}", person).json()["content_state"] == "shown"
                          for t in (made["turn_id"], follow["turn_id"]))
        third = sc.ask("POST", "/v1/turns", person, sc.turn_body(sc.QUESTION + " Once more.", made["conversation_id"]))
        assert third.status_code == 201, third.text
        events, _ = sc.follow(person, third.json()["turn_id"])
        assert events[-1][2]["status"] == "answered"
        assert (history_turns(third.json()["turn_id"]) or 0) <= still_shown
    finally:
        lifted = lift(restriction_id)
    # the lift is checked too: a restriction left in force would change the cases after this one
    assert lifted.status_code == 200, lifted.text
    assert sc.ask("GET", f"/v1/turns/{made['turn_id']}", person).json()["content_state"] == "shown"


def test_qry21_aud08_aud09_the_audit_service_releases_a_stored_answer_to_its_owner_only(person, slice_turn):
    """QRY-21 at L3 and AUD-08/AUD-09 on the real services: audit-service's own check of owner and
    wall scope, behind ask-service's ownership check (which answers 404 first: ASK-03)."""
    made, _ = slice_turn
    ref = ask_row(made["turn_id"])["answer_ref"]
    path = f"/v1/answers/{ref}"

    def release(token: str | None):
        headers = {"X-IFP-Assertion": signer("ask-service").make("audit-service", "GET", path)}
        if token:
            headers["Authorization"] = "Bearer " + token
        return httpx.get(AUDIT_URL + path, params={"purpose": "reopen"}, headers=headers, timeout=30, trust_env=False)

    owner = release(open_session(person, "eu-m001", "risk"))
    assert owner.status_code == 200, owner.text                                      # AUD-08, QRY-21 owner
    assert owner.json()["answer"]["text"] and owner.json()["envelopes"]
    other = sc.signin("clara.client")                                                # same wall scope, M-EU-001
    refused = release(open_session(other, "eu-m001", "client"))
    assert refused.status_code == 404 and refused.json()["error"]["code"] == "not_found"   # QRY-21 other, AUD-09
    assert release(None).status_code in (401, 403)                                   # AUD-09: assertion only
    elsewhere = release(open_session(person, "eu-m002", "risk"))                     # AUD-09: another wall scope
    assert elsewhere.status_code == 404


def test_ask20_phase_1_the_turn_that_is_reopened_after_the_entitlement_change(person, slice_turn):
    """ASK-20 runs in two phases (checks/l3.sh step 3b): this one prints the turn; l3.sh then removes
    rob.risk from /mandates/M-EU-001 with a temporary Keycloak administrator (an operator action,
    api/keycloak-realm.md 9.5) and runs phase 2 with ASK20_TURN_ID."""
    made, _ = slice_turn
    assert sc.ask("GET", f"/v1/turns/{made['turn_id']}", person).json()["content_state"] == "shown"
    print(f"ASK20_TURN {made['turn_id']}")


@pytest.mark.skipif(not os.environ.get("ASK20_TURN_ID"), reason="phase 2 of ASK-20: run by checks/l3.sh step 3b")
def test_ask20_phase_2_after_the_entitlement_is_removed_in_keycloak_the_reopen_is_refused():
    turn_id = os.environ["ASK20_TURN_ID"]
    person = sc.signin("rob.risk")  # a new token: the group /mandates/M-EU-001 is gone
    response = sc.ask("GET", f"/v1/turns/{turn_id}", person)
    assert response.status_code == 403 and response.json()["error"]["code"] == "not_entitled", response.text
    assert sc.QUESTION not in response.text


@pytest.mark.skipif(not os.environ.get("AUD15_PHASE"), reason="AUD-15: run by checks/l3.sh step 3a, with "
                                                               "audit-service-eu stopped")
def test_aud15_the_audit_service_stopped_before_a_question_the_turn_is_refused_and_nothing_starts():
    """AUD-15 (docs/test-plans/audit-service.md; branch 39): with the audit service stopped, the
    slice question cannot be recorded (ask-service 5.4 step 12, case 3): 503 audit_unavailable, no
    turn, no run at the agent (the tap receives nothing). checks/l3.sh reads the logs: no run at
    the gateway, no query at query-api."""
    person = sc.signin("rob.risk")  # Keycloak only: the audit service is not asked
    runs_before = len(httpx.get(TAP_URL + "/_tap/tokens", timeout=10).json())
    created = sc.ask("POST", "/v1/turns", person, sc.turn_body())
    assert created.status_code == 503, created.text
    assert created.json()["error"]["code"] == "audit_unavailable", created.text
    assert "turn_id" not in created.json() and sc.QUESTION not in created.text
    assert len(httpx.get(TAP_URL + "/_tap/tokens", timeout=10).json()) == runs_before, "the agent was started"


@pytest.mark.xfail(strict=True, reason="L4: the search of every log after the suites is part 6 of the barrier "
                                       "suite tests/wall/check.sh on the running platform (ASK-24 passes there); "
                                       "checks/l3.sh searches ask-service's log in small")
def test_ask24_no_marker_value_or_test_question_in_any_log_after_the_suites():
    assert os.path.exists("/logs/all.txt")
