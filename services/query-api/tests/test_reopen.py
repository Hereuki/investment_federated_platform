"""QRY-21 (branch 32, feat/portal-history-and-reopen): reopening a stored answer under today's
restrictions, the query API's part.

The design (4.5) calls the step "the query API's reopen_answer operation". The contracts that were
written after it split it in two, and these tests follow the contracts:

- ask-service fetches the stored answer from audit-service with a fresh session token of the
  person (api/ask-service.md 5.6 steps 2 and 3); audit-service itself checks the owner and the wall
  scope (fix B2; api/audit-service.md 5.4; AUD-08, AUD-09). Another person with the same wall
  scope is refused there (404), before any envelope reaches the query API.
- ask-service hands the stored envelopes to POST /v1/_platform/restriction_check (api/query-api.md
  5.5), the only reader of the restriction list, and learns which cited facts are restricted
  today. There is no path /v1/<contract>/reopen_answer: no contract names one.

So the query API's half of QRY-21 is restriction_check with the reopen session ask-service opens:
kind agent, the conversation's context, agent and time pair, and no run, conversation, turn or
question hash (api/session-service.md 5.3: the four are given together or not at all). The barrier
"another person" is audit-service's (its tests AUD-09 and services/ask-service/l3, QRY-21 at L3).
"""

from __future__ import annotations

import json

from conftest import OTHER_BUILD_ID, MANIFEST
from test_agents import code_of, stored

REOPEN = {"run": None, "cnv": None, "trn": None, "qh": None}  # a session that carries no question


def test_qry_21_the_owners_reopen_session_gets_the_check_of_its_stored_envelopes(instance):
    token, claims = instance.session(**REOPEN)
    envelope = stored(instance, claims, [("FEX-1", {"factor": "FAC-VALUE"}), ("FEX-2", {"factor": "FAC-SIZE"})])
    response = instance("ask-service", "POST", "/v1/_platform/restriction_check",
                        json={"envelopes": [envelope]}, bearer=token)
    assert response.status_code == 200, response.text
    answer = response.json()
    assert answer["restricted_fact_ids"] == [] and answer["standing_restriction_notice"] is False
    # the check itself is audited as a query of the reopen session (query.opened, query.closed)
    assert instance.audit.types() == ["query.opened", "query.closed"]
    opened = instance.audit.of_type("query.opened")[0]
    assert opened["ids"] == {"operation": "_platform/restriction_check"}
    assert opened["with_session"] is True


def test_qry_21_a_cited_fact_restricted_since_is_named_and_the_entity_is_not(instance):
    token, claims = instance.session(**REOPEN)
    envelope = stored(instance, claims, [("FEX-1", {"factor": "FAC-VALUE"}), ("FEX-2", {"factor": "FAC-SIZE"})])
    instance.registry.restricted = [{"class": "ifp:RiskFactor", "id": "FAC-VALUE"}]
    instance.registry.last_change = "2026-12-22T09:00:00Z"
    response = instance("ask-service", "POST", "/v1/_platform/restriction_check",
                        json={"envelopes": [envelope]}, bearer=token)
    assert response.status_code == 200, response.text
    answer = response.json()
    assert answer["restricted_fact_ids"] == [envelope["body"]["envelope_id"] + ":1"]
    assert answer["standing_restriction_notice"] is True  # the restriction is newer than the envelope
    assert "FAC-VALUE" not in json.dumps(answer) and "FAC-VALUE" not in json.dumps(instance.audit.events)


def test_qry_21_an_answer_of_another_wall_scope_is_refused(instance):
    """A stored answer of eu-m002 handed over with a reopen session of eu-m001: refused, so a
    session can never be used to learn the restrictions of another scope's answer."""
    token, claims = instance.session(**REOPEN)
    foreign = stored(instance, claims, [("FEX-9", {"factor": "FAC-SIZE"})], build={
        "build_id": OTHER_BUILD_ID, "manifest_ref": "sha256:" + MANIFEST, "projection": "risk",
        "wall_scope": "eu-m002", "synthetic": True, "resident": True, "built_at": "2026-12-22T08:00:00Z"})
    response = instance("ask-service", "POST", "/v1/_platform/restriction_check",
                        json={"envelopes": [foreign]}, bearer=token)
    assert response.status_code == 403 and code_of(response) == "envelope_foreign_session"


def test_qry_21_only_ask_service_may_ask_and_there_is_no_reopen_answer_operation(instance):
    token, claims = instance.session(**REOPEN)
    envelope = stored(instance, claims, [("FEX-1", {"factor": "FAC-VALUE"})])
    agent = instance("agent-risk-m001", "POST", "/v1/_platform/restriction_check",
                     json={"envelopes": [envelope]}, bearer=token)
    assert agent.status_code == 403 and code_of(agent) == "caller_not_allowed"
    named = instance("agent-risk-m001", "POST", "/v1/risk/reopen_answer", json={"ref": "x"}, bearer=token)
    assert named.status_code == 404 and code_of(named) == "not_found"
