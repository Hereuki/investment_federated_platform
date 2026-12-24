"""request_build, the platform operation of branch 27 (level L1): QRY-22 and case 23 of
api/query-api.md, section 14, against a stand-in of registry-api 5.6 that is as strict as the
real route on what this service sends and that applies the same caps (three requests of kind
requested per person and day; two idle slots), and the real policy engine.

What needs the queue, the builder and a slot (the request followed to a live build and the
answer from it) is the full-stack check `services/ask-service/checks/build_on_request_check.sh`,
run at integration."""

from __future__ import annotations

import datetime
import json
import re

import httpx
import pytest

from ifp_common.assertion import ReplayCache, verify_assertion

from conftest import FakeAudit, new_id

PATH = "/v1/risk/request_build"
PAIR = {"as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"}
REQUEST_FIELDS = {"projection", "wall_scope", "kind", "time_mode", "as_of", "known_at", "requested_by"}
ANSWER_FIELDS = {"request_id", "status", "projection", "wall_scope", "time_pair", "build_id", "refusal_code",
                 "audit_ref"}


def code_of(response) -> str:
    return response.json()["error"]["code"]


class Audit(FakeAudit):
    """The audit stand-in with the one event this operation adds: build.requested, written by
    query-api with the assertion and the session token (api/audit-service.md 6)."""

    WITH_SESSION = ("query.opened", "build.requested")


class Queue:
    """POST /v1/build-requests of registry-api (5.6) for a person's request: the assertion of
    query-api, exactly the fields of a requested build, the de-duplication by pair, the two early
    refusals (429 queue_cap_reached, 503 no_free_slot) and no row on a refusal. Every other path
    goes to the conftest stand-in (resolve, restrictions)."""

    def __init__(self, keys, other):
        self.keys = keys
        self.other = other
        self.replay = ReplayCache()
        self.rows: dict[str, dict] = {}
        self.bodies: list[dict] = []
        self.idle_slots = 2
        self.cap = 3
        self.answer: httpx.Response | None = None
        self.down = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path != "/v1/build-requests":
            return self.other(request)
        if self.down:
            raise httpx.ConnectError("registry-api is stopped")
        caller = verify_assertion(request.headers.get("X-IFP-Assertion"), request.method, request.url.path,
                                  self.keys.keyset(), audience="registry-api", cell="eu", replay=self.replay)
        assert caller.identity == "query-api" and request.method == "POST"
        body = json.loads(request.content)
        assert set(body) == REQUEST_FIELDS, body
        assert (body["kind"], body["time_mode"]) == ("requested", "fixed")
        assert re.fullmatch(r"person:[A-Za-z0-9][A-Za-z0-9._-]{0,127}", body["requested_by"])
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", body["known_at"])
        self.bodies.append(body)
        if self.answer is not None:
            return self.answer
        key = (body["projection"], body["wall_scope"], body["as_of"], body["known_at"])
        for row in self.rows.values():
            if row["_key"] == key and row["status"] in ("queued", "claimed", "done"):
                return httpx.Response(200, json=self.view(row, existing=True))
        if sum(1 for row in self.rows.values() if row["requested_by"] == body["requested_by"]) >= self.cap:
            return httpx.Response(429, json={"error": {"code": "queue_cap_reached", "message": "cap",
                                                       "audit_ref": None}})
        if self.idle_slots < 2:
            return httpx.Response(503, json={"error": {"code": "no_free_slot", "message": "slots",
                                                       "audit_ref": None}})
        row = dict(body, request_id=new_id("req"), reason="question", requested_at="2026-12-23T09:00:00Z",
                   status="queued", claimed_at=None, finished_at=None, build_id=None, build_status=None,
                   refusal_code=None, failure_code=None, _key=key)
        self.rows[row["request_id"]] = row
        return httpx.Response(201, json=self.view(row, existing=False))

    @staticmethod
    def view(row: dict, *, existing: bool) -> dict:
        return {**{k: v for k, v in row.items() if not k.startswith("_")}, "existing": existing, "audit_ref": None}

    def finish(self, request_id: str, status: str = "done", **changes) -> None:
        self.rows[request_id].update(status=status, build_id="b_" + "7" * 32, **changes)


@pytest.fixture
def queue(instance):
    audit = Audit()
    instance.rt.audit = audit
    instance.audit = audit
    fake = Queue(instance.keys, instance.registry.handler)
    instance.rt.registry.client._client._transport = httpx.MockTransport(fake.handler)
    return fake


def ask_build(instance, body=None, *, identity=None, token=None, claims=None):
    if token is None:
        token, claims = instance.session()
    return instance(identity or claims["holder"], "POST", PATH, json=PAIR if body is None else body, bearer=token)


# ------------------------------------------------------------------ case 23 and QRY-22


def test_qry_22_case_23_the_first_call_queues_a_request_and_writes_build_requested(instance, queue):
    token, claims = instance.session()
    response = ask_build(instance, token=token, claims=claims)
    assert response.status_code == 202, response.text
    answer = response.json()
    assert set(answer) == ANSWER_FIELDS
    assert answer["status"] == "queued" and re.fullmatch(r"req_[0-9a-f]{32}", answer["request_id"])
    assert (answer["projection"], answer["wall_scope"]) == ("risk", "eu-m001")
    assert answer["time_pair"] == {"mode": "fixed", **PAIR}
    assert answer["build_id"] is None and answer["refusal_code"] is None
    # the request is for the token's projection, scope and person, never for anything of the body
    assert queue.bodies == [{"projection": "risk", "wall_scope": "eu-m001", "kind": "requested", "time_mode": "fixed",
                             **PAIR, "requested_by": claims["sub"]}]
    # query.opened, build.requested (with the session), query.closed; audit_ref is the opened event
    assert instance.audit.types() == ["query.opened", "build.requested", "query.closed"]
    opened, asked, closed = instance.audit.events
    assert answer["audit_ref"] == opened["event_id"]
    assert opened["ids"]["operation"] == "risk/request_build" and opened["with_session"] is True
    assert asked["with_session"] is True
    assert asked["fields"] == {"request_id": answer["request_id"], "projection": "risk", "time_mode": "fixed"}
    assert closed["outcome"] == "ok" and closed["pair_of"] == opened["event_id"] and closed["ids"].get("decision_id")
    # no build is read: no resolve, no slot, no build table
    assert instance.registry.calls == [] and instance.slot.queries == [] and instance.build_db.reads == []


def test_qry_22_request_build_as_an_mcp_tool_runs_the_same_steps(instance, queue):
    """Integration of 26 and 27: the MCP tool request_build is the REST operation, surface mcp;
    the tool result is the status document."""
    token, claims = instance.session()
    response = instance.call_tool("request_build", PAIR, token=token, claims=claims)
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    assert result["isError"] is False, result
    answer = result["structuredContent"]
    assert set(answer) == ANSWER_FIELDS and answer["status"] == "queued"
    assert queue.bodies == [{"projection": "risk", "wall_scope": "eu-m001", "kind": "requested", "time_mode": "fixed",
                             **PAIR, "requested_by": claims["sub"]}]
    assert instance.audit.types() == ["query.opened", "build.requested", "query.closed"]
    assert instance.audit.events[0]["fields"]["surface"] == "mcp"
    # the same pair on REST gives the same request
    again = ask_build(instance, token=token, claims=claims)
    assert again.status_code == 202 and again.json()["request_id"] == answer["request_id"]


def test_case_23_the_same_pair_again_gives_the_same_request_and_no_second_event(instance, queue):
    token, claims = instance.session()
    first = ask_build(instance, token=token, claims=claims).json()
    second = ask_build(instance, token=token, claims=claims)
    assert second.status_code == 202 and second.json()["request_id"] == first["request_id"]
    assert len(instance.audit.of_type("build.requested")) == 1
    assert len(instance.audit.of_type("query.opened")) == 2 == len(instance.audit.of_type("query.closed"))


def test_qry_22_case_23_above_the_daily_cap_of_one_person_is_refused(instance, queue):
    token, claims = instance.session()
    for known_at in ("2026-07-01T23:59:59Z", "2026-07-02T23:59:59Z", "2026-07-03T23:59:59Z"):
        assert ask_build(instance, {"as_of": "2026-06-30", "known_at": known_at}, token=token,
                         claims=claims).status_code == 202
    response = ask_build(instance, {"as_of": "2026-06-30", "known_at": "2026-07-04T23:59:59Z"}, token=token,
                         claims=claims)
    assert response.status_code == 429 and code_of(response) == "queue_cap_reached"
    assert response.json()["error"]["audit_ref"] == instance.audit.of_type("query.opened")[-1]["event_id"]
    assert len(instance.audit.of_type("build.requested")) == 3
    closed = instance.audit.of_type("query.closed")[-1]
    assert (closed["outcome"], closed["reason_code"]) == ("refused", "queue_cap_reached")
    # another person still may ask
    other, other_claims = instance.session()
    assert ask_build(instance, {"as_of": "2026-06-30", "known_at": "2026-07-04T23:59:59Z"}, token=other,
                     claims=other_claims).status_code == 202


def test_case_23_no_free_slot_is_passed_on(instance, queue):
    queue.idle_slots = 1
    response = ask_build(instance)
    assert response.status_code == 503 and code_of(response) == "no_free_slot"
    assert instance.audit.of_type("build.requested") == []
    closed = instance.audit.of_type("query.closed")[-1]
    assert (closed["outcome"], closed["reason_code"]) == ("error", "no_free_slot")


@pytest.mark.parametrize("body", [
    {"as_of": "2999-01-01", "known_at": "2999-01-01T23:59:59Z"},          # known_at in the future
    {"as_of": "2026-07-16", "known_at": "2026-07-15T23:59:59Z"},          # as_of after the date of known_at
    {"as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59+00:00"},     # not the form of the contract
    {"as_of": "2026-06-31", "known_at": "2026-07-15T23:59:59Z"},          # no such date
    {"as_of": "2026-06-30"},
    {**PAIR, "wall_scope": "eu-m002"},                                     # names a field of the token
    {**PAIR, "projection": "client"},
    {**PAIR, "requested_by": "person:someone-else"},
    [PAIR],
])
def test_case_23_a_pair_the_contract_does_not_allow_is_validation_failed(instance, queue, body):
    response = ask_build(instance, body)
    assert response.status_code == 422 and code_of(response) == "validation_failed"
    assert queue.bodies == [] and instance.audit.of_type("build.requested") == []
    assert instance.audit.types() == ["query.opened", "query.closed"]


def test_case_23_known_at_now_and_as_of_on_its_date_are_allowed(instance, queue):
    moment = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0) - datetime.timedelta(seconds=5)
    body = {"as_of": moment.date().isoformat(), "known_at": moment.strftime("%Y-%m-%dT%H:%M:%SZ")}
    assert ask_build(instance, body).status_code == 202


def test_case_23_by_ask_service_with_the_turn_s_session(instance, queue):
    token, claims = instance.session()
    response = ask_build(instance, identity="ask-service", token=token, claims=claims)
    assert response.status_code == 202 and response.json()["status"] == "queued"
    assert queue.bodies[0]["requested_by"] == claims["sub"]
    assert instance.audit.of_type("query.opened")[0]["fields"]["caller"] == "ask-service"


def test_case_23_the_session_s_own_time_pair_does_not_matter(instance, queue):
    tp = {"mode": "fixed", "as_of": "2026-01-31", "known_at": "2026-02-01T23:59:59Z"}
    token, claims = instance.session(tp=tp)
    response = ask_build(instance, token=token, claims=claims)
    assert response.status_code == 202 and response.json()["time_pair"] == {"mode": "fixed", **PAIR}


def test_qry_22_case_23_once_the_build_is_live_the_answer_is_200_done(instance, queue):
    token, claims = instance.session()
    first = ask_build(instance, token=token, claims=claims).json()
    queue.finish(first["request_id"], "claimed", build_status="building")
    progress = ask_build(instance, token=token, claims=claims)
    assert progress.status_code == 202 and progress.json()["status"] == "claimed"
    assert progress.json()["build_id"] == "b_" + "7" * 32
    queue.finish(first["request_id"])
    live = ask_build(instance, token=token, claims=claims)
    assert live.status_code == 200
    assert live.json()["status"] == "done" and live.json()["request_id"] == first["request_id"]
    assert instance.audit.of_type("query.closed")[-1]["ids"].get("build_id") == "b_" + "7" * 32
    assert len(instance.audit.of_type("build.requested")) == 1


def test_a_refusal_or_failure_of_the_build_is_named_in_refusal_code():
    from types import SimpleNamespace

    from app.build_requests import answer_of

    session = SimpleNamespace(projection="risk", wall_scope="eu-m001")
    for row, code in (({"status": "refused", "refusal_code": "time_pair_not_allowed", "failure_code": None},
                       "time_pair_not_allowed"),
                      ({"status": "failed", "refusal_code": None, "failure_code": "publish_test_failed"},
                       "publish_test_failed"),
                      ({"status": "failed", "refusal_code": None, "failure_code": "row_cap_exceeded"},
                       "row_cap_exceeded")):
        answer = answer_of({"request_id": "req_" + "1" * 32, "build_id": None, **row}, session, "evt_" + "2" * 32,
                           PAIR["as_of"], PAIR["known_at"])
        assert answer["refusal_code"] == code and answer["status"] == row["status"]


# ------------------------------------------------------------------ the checks before and around


def test_policy_says_no_nothing_is_queued(instance, queue):
    token, claims = instance.session(purpose="trading")  # opa: contract_mismatch
    response = ask_build(instance, token=token, claims=claims)
    assert response.status_code == 403 and code_of(response) == "policy_denied"
    assert queue.bodies == []
    closed = instance.audit.of_type("query.closed")[0]
    assert closed["outcome"] == "refused" and closed["ids"].get("decision_id")


def test_another_contract_s_request_build_is_not_found(instance, queue):
    token, claims = instance.session()
    response = instance(claims["holder"], "POST", "/v1/client/request_build", json=PAIR, bearer=token)
    assert response.status_code == 404 and code_of(response) == "not_found"
    assert queue.bodies == []


def test_an_agent_that_is_not_the_holder_is_refused(instance, queue):
    token, claims = instance.session()
    response = instance("agent-risk-m002", "POST", PATH, json=PAIR, bearer=token)
    assert response.status_code == 403 and code_of(response) == "session_holder_mismatch"
    assert queue.bodies == []


def test_audit_unavailable_nothing_is_queued(instance, queue):
    instance.audit.fail = True
    response = ask_build(instance)
    assert response.status_code == 503 and code_of(response) == "audit_unavailable"
    assert queue.bodies == []


def test_registry_down_or_answering_nonsense_is_registry_api_unavailable(instance, queue):
    queue.down = True
    response = ask_build(instance)
    assert response.status_code == 503 and code_of(response) == "registry_api_unavailable"
    queue.down = False
    queue.answer = httpx.Response(200, json={"request_id": "nope"})
    response = ask_build(instance)
    assert response.status_code == 503 and code_of(response) == "registry_api_unavailable"
    queue.answer = httpx.Response(403, json={"error": {"code": "caller_not_allowed", "message": "x",
                                                       "audit_ref": None}})
    response = ask_build(instance)
    assert response.status_code == 503 and code_of(response) == "registry_api_unavailable"
    assert instance.audit.of_type("build.requested") == []


def test_case_30_no_time_value_in_a_log_line_or_an_audit_field(instance, queue, capsys):
    ask_build(instance)
    captured = capsys.readouterr()
    out = captured.out + captured.err
    fields = json.dumps([event["fields"] for event in instance.audit.events])
    for value in (PAIR["as_of"], PAIR["known_at"]):
        assert value not in out and value not in fields
