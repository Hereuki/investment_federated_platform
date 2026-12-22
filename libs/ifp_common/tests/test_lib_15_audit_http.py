"""The audit client and the outgoing HTTP client: test plan case LIB-15.

The audit service is a fake one inside the test: a small FastAPI application that checks
the service assertion with the real dependency, stores events in memory and answers with a
receipt (api/audit-service.md, 5.1). The client talks to it through httpx's in-process
transport, so no socket is opened.
"""

import asyncio
import json
import secrets
import types

import fastapi
import httpx
import pytest
from fastapi.testclient import TestClient

from conftest import session_claims
from ifp_common import audit as audit_module
from ifp_common import ids, request_id, settings
from ifp_common.app import create_app
from ifp_common.assertion import AssertionSigner, Caller, require_caller, verify_assertion
from ifp_common.audit import AuditClient, AuditReceipt, build_event, check_fields
from ifp_common.errors import IfpError, install_error_handlers
from ifp_common.http import ServiceClient, service_client, unavailable_code
from ifp_common.session import sign_session_token, verify_session_token
from ifp_common.settings import BaseSettings

BASE = "http://audit-service-eu:8000"
EVENT_TIME = "2026-12-21T09:15:00Z"


@pytest.fixture(autouse=True)
def no_pause(monkeypatch):
    monkeypatch.setattr(audit_module, "RETRY_PAUSE_SECONDS", 0)


def fake_audit_service(volume) -> fastapi.FastAPI:
    app = fastapi.FastAPI()
    app.state.settings = types.SimpleNamespace(ifp_service="audit-service", ifp_cell="eu", ifp_keys_dir=None)
    app.state.keyset = volume.keyset()
    app.state.stored = {}  # idempotency key -> receipt
    app.state.calls = []  # every call that passed the assertion check
    app.state.trouble = []  # statuses to answer before anything is stored
    install_error_handlers(app)

    @app.post("/v1/events")
    async def events(request: fastapi.Request,
                     caller: Caller = fastapi.Depends(require_caller("query-api", "ask-service", "agent-*"))):
        body = await request.json()
        app.state.calls.append({"caller": caller.identity, "body": body,
                                "bearer": request.headers.get("authorization"),
                                "request_id": request.headers.get("x-ifp-request-id")})
        if app.state.trouble:
            status = app.state.trouble.pop(0)
            raise IfpError(status, "chain_busy" if status >= 500 else "event_refused", "The event was not stored.")
        key = body["idempotency_key"]
        if key in app.state.stored:
            return fastapi.responses.JSONResponse(app.state.stored[key], status_code=200)
        receipt = {
            "event_id": ids.new_id("evt"), "seq": len(app.state.stored) + 1, "event_time": EVENT_TIME,
            "payload_refs": [{"payload_id": ids.new_id("pay"), "kind": payload["kind"], "content_hmac": "x" * 43}
                             for payload in body["payloads"]],
        }
        app.state.stored[key] = receipt
        return fastapi.responses.JSONResponse(receipt, status_code=201)

    return app


def signer_of(volume, identity="query-api") -> AssertionSigner:
    return AssertionSigner(identity, "eu", volume.keys[(identity, "assertion")])


def client_for(volume, transport, *, identity="query-api", attempts=2) -> AuditClient:
    inner = ServiceClient("audit-service", BASE, signer=signer_of(volume, identity), transport=transport)
    return AuditClient(BASE, client=inner, attempts=attempts)


@pytest.fixture
def service(volume):
    return fake_audit_service(volume)


@pytest.fixture
def audit(volume, service):
    return client_for(volume, httpx.ASGITransport(app=service))


def unavailable(run) -> None:
    with pytest.raises(IfpError) as error:
        asyncio.run(run)
    assert (error.value.status, error.value.code) == (503, "audit_unavailable")
    assert error.value.audit_ref is None


# ---------------------------------------------------------------- LIB-15: the audit service answers


def test_lib_15_when_the_audit_service_answers_the_client_returns_an_id(audit, service):
    opened = asyncio.run(audit.opened("query.opened", ids={"operation": "risk/fund_holding_weight"},
                                      fields={"surface": "rest"}))
    assert ids.is_id(opened, "evt")
    closed = asyncio.run(audit.closed(opened, "query.closed", fields={"fact_count": 1, "truncated": False}))
    assert ids.is_id(closed, "evt") and closed != opened

    first, second = service.state.calls
    assert first["caller"] == "query-api"  # the fake service checked the assertion for real
    assert first["bearer"] is None
    assert first["body"] == {
        "event_type": "query.opened", "outcome": "ok", "reason_code": None, "pair_of": None,
        "ids": {"operation": "risk/fund_holding_weight"}, "fields": {"surface": "rest"}, "payloads": [],
        "idempotency_key": first["body"]["idempotency_key"],
    }
    assert ids.is_request_id(first["body"]["idempotency_key"])
    assert second["body"]["pair_of"] == opened and second["body"]["event_type"] == "query.closed"
    assert second["body"]["idempotency_key"] != first["body"]["idempotency_key"]
    assert len(service.state.stored) == 2


def test_lib_15_the_receipt_carries_the_chain_position_and_the_payload_hashes(audit, service):
    receipt = asyncio.run(audit.event_receipt(
        "turn.opened",
        payloads=[{"kind": "question", "text": "How much of the fund is in chip makers?",
                   "subjects": ["person:7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10"]},
                  {"kind": "parameters", "json": {"fund": "FND-GL-0001"}}],
    ))
    assert isinstance(receipt, AuditReceipt)
    assert ids.is_id(receipt.event_id, "evt") and receipt.seq == 1 and receipt.event_time == EVENT_TIME
    assert [ref["kind"] for ref in receipt.payload_refs] == ["question", "parameters"]
    sent = service.state.calls[0]["body"]["payloads"]
    assert sent[0] == {"kind": "question", "text": "How much of the fund is in chip makers?",
                       "subjects": ["person:7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10"]}
    assert sent[1] == {"kind": "parameters", "json": {"fund": "FND-GL-0001"}, "subjects": []}


def test_lib_15_the_session_token_goes_along_or_the_claims_fill_the_ids(session_volume, be, scopes, frozen_now):
    be(session_volume, "session-service")
    token = sign_session_token(session_claims(), scopes=scopes)
    claims = verify_session_token(token, "audit-service", session_volume.keyset(), cell="eu")
    service = fake_audit_service(session_volume)
    audit = client_for(session_volume, httpx.ASGITransport(app=service))

    asyncio.run(audit.opened("query.opened", session_token=token))
    assert service.state.calls[0]["bearer"] == "Bearer " + token
    assert service.state.calls[0]["body"]["ids"] == {}  # the audit service takes them from the token

    asyncio.run(audit.event("query.refused", outcome="refused", reason_code="policy_denied", session=claims,
                            ids={"operation": "risk/fund_holding_weight"}))
    second = service.state.calls[1]
    assert second["bearer"] is None
    assert second["body"]["ids"] == {
        "actor": claims.sub, "session_id": claims.sid, "run_id": claims.run, "turn_id": claims.trn,
        "conversation_id": claims.cnv, "wall_scope": "eu-m001", "operation": "risk/fund_holding_weight",
    }
    with pytest.raises(ValueError):
        asyncio.run(audit.event("query.opened", session=claims, session_token=token))
    with pytest.raises(ValueError):  # an id that contradicts the session
        build_event("query.opened", session=claims, ids={"session_id": "ses_" + "f" * 32})


def test_lib_15_a_caller_the_audit_service_does_not_know_gets_no_id(volume, service):
    stranger = client_for(volume, httpx.ASGITransport(app=service), identity="sys-sample-dashboard")
    unavailable(stranger.event("query.opened"))
    assert service.state.calls == [] and service.state.stored == {}


# ---------------------------------------------------------------- LIB-15: the audit service times out


@pytest.mark.parametrize("failure", [httpx.ReadTimeout, httpx.ConnectTimeout, httpx.ConnectError,
                                     httpx.RemoteProtocolError, httpx.PoolTimeout, httpx.WriteError])
def test_lib_15_when_the_audit_service_times_out_the_client_raises(volume, log_lines, failure):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content)["idempotency_key"])
        raise failure("no answer", request=request)

    audit = client_for(volume, httpx.MockTransport(handler))
    unavailable(audit.opened("query.opened"))
    # tried twice, and the second try carries the same key: a repeat can never store twice
    assert len(seen) == 2 and seen[0] == seen[1]
    failed = [line for line in log_lines() if line["event"] == "audit_write_failed"]
    assert len(failed) == 1 and failed[0]["level"] == "error"
    assert failed[0]["detail"]["event_type"] == "query.opened" and failed[0]["detail"]["why"] == "unreachable"


def test_lib_15_a_real_timeout_is_met_within_the_time_limit(volume):
    """A callee that accepts the request and then says nothing, on a real socket."""
    import socket
    import threading
    import time

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(4)
    held = []

    def accept() -> None:
        try:
            while True:
                connection, _ = listener.accept()
                held.append(connection)  # accepted, never answered
        except OSError:
            pass

    threading.Thread(target=accept, daemon=True).start()
    try:
        port = listener.getsockname()[1]
        inner = ServiceClient("audit-service", f"http://127.0.0.1:{port}", timeout=0.3, signer=signer_of(volume))
        audit = AuditClient("unused", client=inner)
        started = time.monotonic()
        unavailable(audit.opened("query.opened"))
        assert time.monotonic() - started < 5
        assert len(held) >= 1
    finally:
        listener.close()
        for connection in held:
            connection.close()


def test_lib_15_a_closed_port_is_an_exception_too(volume):
    import socket

    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    inner = ServiceClient("audit-service", f"http://127.0.0.1:{port}", timeout=1.0, signer=signer_of(volume))
    unavailable(AuditClient("unused", client=inner).event("query.opened"))


# ---------------------------------------------------------------- LIB-15: the audit service refuses


@pytest.mark.parametrize("status,calls", [(400, 1), (401, 1), (403, 1), (409, 1), (422, 1), (500, 2), (503, 2)])
def test_lib_15_when_the_audit_service_refuses_the_client_raises(audit, service, log_lines, status, calls):
    service.state.trouble = [status, status]
    unavailable(audit.opened("query.opened"))
    # a refusal is final; only "the service had trouble" is tried again, once
    assert len(service.state.calls) == calls
    assert len({call["body"]["idempotency_key"] for call in service.state.calls}) == 1
    assert service.state.stored == {}
    failed = [line for line in log_lines() if line["event"] == "audit_write_failed"][0]
    assert failed["detail"]["status"] == status and failed["detail"]["why"] == "refused"
    assert failed["detail"]["code"] == ("chain_busy" if status >= 500 else "event_refused")


def test_lib_15_one_failed_try_then_an_answer_stores_the_event_once(audit, service):
    service.state.trouble = [503]
    event_id = asyncio.run(audit.opened("query.opened"))
    assert ids.is_id(event_id, "evt")
    assert len(service.state.calls) == 2 and len(service.state.stored) == 1


def test_lib_15_a_repeat_after_a_lost_answer_gets_the_first_event_back(volume, service):
    """The event was stored, the answer was lost. The repeat has the same key, so the audit
    service returns the stored event (200) and nothing is written twice."""
    inner = httpx.ASGITransport(app=service)
    lost = {"count": 0}

    class LosesTheFirstAnswer(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            response = await inner.handle_async_request(request)
            if lost["count"] == 0:
                lost["count"] += 1
                raise httpx.ReadTimeout("the answer was lost", request=request)
            return response

    audit = client_for(volume, LosesTheFirstAnswer())
    event_id = asyncio.run(audit.opened("query.opened"))
    assert len(service.state.calls) == 2 and len(service.state.stored) == 1
    assert event_id == next(iter(service.state.stored.values()))["event_id"]


@pytest.mark.parametrize("answer", [
    httpx.Response(201, text="<html>ok</html>"),
    httpx.Response(201, json={}),
    httpx.Response(201, json=[]),
    httpx.Response(200, json={"event_id": None, "seq": 1, "event_time": EVENT_TIME, "payload_refs": []}),
    httpx.Response(201, json={"event_id": "evt_1", "seq": 1, "event_time": EVENT_TIME, "payload_refs": []}),
    httpx.Response(201, json={"event_id": "evt_" + "a" * 32, "seq": 0, "event_time": EVENT_TIME, "payload_refs": []}),
    httpx.Response(201, json={"event_id": "evt_" + "a" * 32, "seq": True, "event_time": EVENT_TIME,
                              "payload_refs": []}),
    httpx.Response(201, json={"event_id": "evt_" + "a" * 32, "seq": 1, "event_time": "now", "payload_refs": []}),
    httpx.Response(201, json={"event_id": "evt_" + "a" * 32, "seq": 1, "event_time": EVENT_TIME,
                              "payload_refs": [{"payload_id": "pay_" + "b" * 32}]}),
    httpx.Response(202, json={"event_id": "evt_" + "a" * 32, "seq": 1, "event_time": EVENT_TIME, "payload_refs": []}),
    httpx.Response(204),
    httpx.Response(302, headers={"location": "http://elsewhere/"}),
])
def test_lib_15_an_answer_that_is_not_a_receipt_is_not_taken_for_one(volume, answer):
    audit = client_for(volume, httpx.MockTransport(lambda request: answer))
    unavailable(audit.event("query.opened"))


def test_lib_15_the_caller_cannot_ignore_the_failure(volume, be):
    """A service that writes "opened" before its work: when the audit trail cannot be
    written, the request is refused with 503 audit_unavailable and the work is not done -
    even though the service's own code does not catch anything."""
    be(volume, "query-api")
    app = create_app(settings.load(BaseSettings))
    down = {"is": True}
    work = []

    def handler(request: httpx.Request) -> httpx.Response:
        if down["is"]:
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(201, json={"event_id": ids.new_id("evt"), "seq": 1, "event_time": EVENT_TIME,
                                         "payload_refs": []})

    app.state.audit = client_for(volume, httpx.MockTransport(handler))

    @app.post("/v1/work")
    async def do_work(request: fastapi.Request):
        opened = await request.app.state.audit.opened("query.opened")
        work.append(opened)
        return {"audit_ref": opened}

    with TestClient(app) as client:
        refused = client.post("/v1/work")
        assert refused.status_code == 503
        assert refused.json()["error"]["code"] == "audit_unavailable"
        assert work == []
        down["is"] = False
        assert client.post("/v1/work").status_code == 200
        assert len(work) == 1


def test_no_method_has_a_return_value_that_means_not_written(volume):
    audit = client_for(volume, httpx.MockTransport(lambda request: httpx.Response(500, json={})))
    for call in (audit.event("query.opened"), audit.opened("query.opened"),
                 audit.closed("evt_" + "a" * 32, "query.closed"), audit.event_receipt("query.opened"),
                 audit.release_loaded({"release": "sha256:" + "a" * 64, "ontology_version": "1.0.0",
                                       "compiler_version": "1.0.0", "parts": {}, "contract_versions": {}})):
        unavailable(call)


def test_release_loaded_carries_the_fingerprint(audit, service):
    release = {"release": "sha256:" + "a" * 64, "ontology_version": "1.0.0", "compiler_version": "1.0.0",
               "parts": {"ontology": "sha256:" + "b" * 64, "policy": "sha256:" + "c" * 64},
               "contract_versions": {"risk": "1.0.0"}, "built_at": "2026-12-21T08:00:00Z"}
    assert ids.is_id(asyncio.run(audit.release_loaded(release)), "evt")
    body = service.state.calls[0]["body"]
    assert body["event_type"] == "release.loaded"
    assert body["fields"] == {key: release[key] for key in
                              ("release", "ontology_version", "compiler_version", "parts", "contract_versions")}


# ---------------------------------------------------------------- what the client refuses to send


@pytest.mark.parametrize("kwargs", [
    {"event_type": "opened"}, {"event_type": "Query.opened"}, {"event_type": "query opened"}, {"event_type": ""},
    {"outcome": "maybe"}, {"outcome": "refused"}, {"outcome": "error"}, {"reason_code": "Not Snake"},
    {"pair_of": "evt_1"}, {"pair_of": "ses_" + "a" * 32},
    {"ids": {"fund": "FND-GL-0001"}}, {"ids": {"actor": 5}}, {"ids": {"actor": ""}},
    {"fields": {"weight": 4.5}}, {"fields": {"note": "free text with spaces"}},
    {"fields": {"question": "How much of the fund is in chip makers?"}},
    {"fields": {"name": "x" * 201}}, {"fields": {"a": {"b": {"c": {"d": {"e": 1}}}}}},
    {"fields": {"nested": [{"deep": "has a space"}]}}, {"fields": {"when": object()}}, {"fields": ["a"]},
    {"fields": {"line": "one\ntwo"}},
    {"payloads": [{"kind": "note", "text": "x"}]}, {"payloads": [{"kind": "question"}]},
    {"payloads": [{"kind": "question", "text": "x", "json": {}}]}, {"payloads": [{"kind": "question", "text": 5}]},
    {"payloads": [{"kind": "question", "text": "x", "subjects": "person:1"}]},
    {"payloads": [{"kind": "question", "text": "x", "more": 1}]}, {"payloads": ["text"]},
    {"idempotency_key": "not-hex"}, {"idempotency_key": "A" * 32},
])
def test_an_event_that_breaks_the_rules_is_not_built(kwargs):
    kwargs = dict(kwargs)
    event_type = kwargs.pop("event_type", "query.opened")
    with pytest.raises((ValueError, TypeError)):
        build_event(event_type, **kwargs)


def test_fields_hold_codes_and_numbers_and_payloads_hold_the_text():
    check_fields({"count": 3, "ok": True, "none": None, "code": "policy_denied", "ref": "sha256:" + "a" * 64,
                  "operation": "risk/fund_holding_weight", "list": ["a", "b"], "nested": {"a": {"b": [1, 2]}}})
    event = build_event("turn.closed", outcome="error", reason_code="model_failed",
                        payloads=[{"kind": "answer", "text": "Free text, with spaces. It is stored encrypted."}],
                        idempotency_key="0" * 32)
    assert event["idempotency_key"] == "0" * 32 and event["outcome"] == "error"
    with pytest.raises(TypeError):
        build_event("query.closed", payloads=[{"kind": "envelope", "json": {"weight": 4.5}}])


def test_opened_and_closed_check_their_names(audit):
    with pytest.raises(ValueError):
        asyncio.run(audit.opened("query.closed"))
    with pytest.raises(ValueError):
        asyncio.run(audit.closed("evt_" + "a" * 32, "query.opened"))
    with pytest.raises(ValueError):
        asyncio.run(audit.closed("not-an-id", "query.closed"))
    with pytest.raises(ValueError):
        asyncio.run(audit.closed("evt_" + "a" * 32, "query.closed", session_token="x.y.z"))
    with pytest.raises(ValueError):
        AuditClient(BASE, attempts=0)


# ---------------------------------------------------------------- the outgoing HTTP client


def recording_client(volume, answers=None, audience="session-service"):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return answers(request) if answers else httpx.Response(200, json={"ok": True})

    client = ServiceClient(audience, "http://session-service-eu:8000/", signer=signer_of(volume, "ask-service"),
                           transport=httpx.MockTransport(handler))
    return client, seen


def test_every_request_carries_a_fresh_assertion_for_exactly_this_call(volume, frozen_now):
    client, seen = recording_client(volume)
    keyset = volume.keyset()
    asyncio.run(client.request("POST", "/v1/sessions", json={"kind": "agent"}))
    asyncio.run(client.request("POST", "/v1/sessions", json={"kind": "agent"}))
    asyncio.run(client.request("GET", "/v1/sessions/ses_1/state", params={"full": "1"}))
    asyncio.run(client.request("get", "/v1/things/a b/\u00e9"))

    tokens = [request.headers["x-ifp-assertion"] for request in seen]
    assert len(set(tokens)) == 4  # never reused, not even for the same call
    first = verify_assertion(tokens[0], "POST", "/v1/sessions", keyset, audience="session-service", cell="eu")
    assert first.identity == "ask-service"
    assert verify_assertion(tokens[1], "POST", "/v1/sessions", keyset, audience="session-service", cell="eu")
    # the query string is not part of the path the assertion names
    assert seen[2].url.query == b"full=1"
    assert verify_assertion(tokens[2], "GET", "/v1/sessions/ses_1/state", keyset, audience="session-service",
                            cell="eu")
    # the path is named as it goes over the wire
    assert seen[3].url.raw_path == b"/v1/things/a%20b/%C3%A9"
    assert verify_assertion(tokens[3], "GET", "/v1/things/a%20b/%C3%A9", keyset, audience="session-service",
                            cell="eu")
    # and each one only for its own call
    for method, path in (("GET", "/v1/sessions"), ("POST", "/v1/sessions/"), ("POST", "/v1/session")):
        with pytest.raises(IfpError):
            verify_assertion(signer_of(volume, "ask-service").make("session-service", "POST", "/v1/sessions"),
                             method, path, keyset, audience="session-service", cell="eu")


def test_the_request_id_the_bearer_and_the_approval_go_along(volume):
    client, seen = recording_client(volume)
    asyncio.run(client.request("GET", "/v1/a"))
    assert ids.is_request_id(seen[0].headers["x-ifp-request-id"])  # a new one outside a request
    assert "authorization" not in seen[0].headers and "x-ifp-approval" not in seen[0].headers

    async def inside_a_request():
        token = request_id.set_request_id("ab" * 16)
        try:
            await client.request("POST", "/v1/b", bearer="aaa.bbb.ccc", approval="ddd.eee.fff")
        finally:
            request_id.reset_request_id(token)

    asyncio.run(inside_a_request())
    assert seen[1].headers["x-ifp-request-id"] == "ab" * 16
    assert seen[1].headers["authorization"] == "Bearer aaa.bbb.ccc"
    assert seen[1].headers["x-ifp-approval"] == "ddd.eee.fff"


@pytest.mark.parametrize("path", ["v1/a", "/v1/a?x=1", "/v1/a#b", "", None, "http://elsewhere/v1/a"])
def test_a_path_that_is_not_a_plain_path_is_refused(volume, path):
    client, seen = recording_client(volume)
    with pytest.raises(ValueError):
        asyncio.run(client.request("GET", path))
    assert seen == []


def test_a_callee_that_cannot_be_reached_is_its_own_unavailable_code(volume):
    assert unavailable_code("audit-service") == "audit_unavailable"
    assert unavailable_code("opa") == "policy_unavailable"
    assert unavailable_code("session-service") == "session_service_unavailable"
    assert unavailable_code("llm-gateway") == "llm_gateway_unavailable"

    def down(request):
        raise httpx.ConnectError("refused", request=request)

    client, _ = recording_client(volume, down)
    with pytest.raises(IfpError) as error:
        asyncio.run(client.request("GET", "/v1/a"))
    assert (error.value.status, error.value.code) == (503, "session_service_unavailable")
    with pytest.raises(ValueError):
        ServiceClient("", BASE)
    assert isinstance(service_client("session-service", "http://session-service-eu:8000"), ServiceClient)


def test_an_answer_is_returned_whatever_its_status_and_redirects_are_not_followed(volume):
    answers = {"/v1/ok": httpx.Response(200, json={"a": 1}),
               "/v1/gone": httpx.Response(404, json={"error": {"code": "not_found", "message": "No.", "audit_ref": None}}),
               "/v1/moved": httpx.Response(302, headers={"location": "http://elsewhere.example/"})}
    client, seen = recording_client(volume, lambda request: answers[request.url.path])
    assert asyncio.run(client.request("GET", "/v1/ok")).json() == {"a": 1}
    assert asyncio.run(client.request("GET", "/v1/gone")).status_code == 404
    assert asyncio.run(client.request("GET", "/v1/moved")).status_code == 302
    assert len(seen) == 3  # the redirect was not followed


def test_pass_on_takes_only_a_success_for_a_success(volume):
    """A redirect is not followed, and it is not an answer either: no service of the
    platform sends one, so something else answered. The same for every other status that
    is neither a success nor an error."""
    client, _ = recording_client(volume)
    for status in (200, 201, 202, 204):
        answer = httpx.Response(status)
        assert client.pass_on(answer) is answer
    for status in (301, 302, 303, 304, 307, 308, 399):
        with pytest.raises(IfpError) as error:
            client.pass_on(httpx.Response(status, headers={"location": "http://elsewhere.example/"}))
        assert (error.value.status, error.value.code) == (503, "session_service_unavailable"), status
    with pytest.raises(IfpError) as error:  # a redirect that brings the standard error body is still no answer
        client.pass_on(httpx.Response(302, json={"error": {"code": "moved", "message": "x", "audit_ref": None}}))
    assert (error.value.status, error.value.code) == (503, "session_service_unavailable")


def test_pass_on_keeps_status_code_message_and_audit_ref(volume):
    client, _ = recording_client(volume)
    ok = httpx.Response(200, json={"a": 1})
    assert client.pass_on(ok) is ok
    ref = "evt_" + "a" * 32
    with pytest.raises(IfpError) as error:
        client.pass_on(httpx.Response(403, json={"error": {"code": "policy_denied", "message": "Not allowed.",
                                                           "audit_ref": ref}}))
    assert error.value.status == 403 and error.value.body() == {
        "error": {"code": "policy_denied", "message": "Not allowed.", "audit_ref": ref}}
    for odd in (httpx.Response(502, text="<html>Bad Gateway</html>"), httpx.Response(500, json={"detail": "x"}),
                httpx.Response(400, json={"error": {"code": "Not Snake", "message": "x"}}),
                httpx.Response(400, json={"error": {"code": "a_code", "message": 5}})):
        with pytest.raises(IfpError) as error:
            client.pass_on(odd)
        assert (error.value.status, error.value.code) == (503, "session_service_unavailable")


def test_the_proxy_settings_of_the_environment_are_not_used(volume, monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.invalid:3128")
    monkeypatch.setenv("ALL_PROXY", "http://proxy.invalid:3128")
    client = ServiceClient("session-service", "http://session-service-eu:8000", signer=signer_of(volume))
    assert client._client.trust_env is False
    asyncio.run(client.aclose())


def test_the_client_signs_as_this_service_when_no_signer_is_given(volume, be):
    be(volume, "ask-service")
    seen = []

    def handler(request):
        seen.append(request.headers["x-ifp-assertion"])
        return httpx.Response(200, json={})

    client = ServiceClient("query-api", "http://query-api-eu:8000", transport=httpx.MockTransport(handler))
    asyncio.run(client.request("GET", "/v1/catalog"))
    caller = verify_assertion(seen[0], "GET", "/v1/catalog", volume.keyset(), audience="query-api", cell="eu")
    assert caller.identity == "ask-service"
    assert secrets.compare_digest(caller.identity, "ask-service")


# ---------------------------------------------------------------- calls to and from xregion-broker


def test_a_call_to_the_broker_names_the_global_cell_and_the_broker_names_the_cell_it_calls(
        two_cells, be, be_broker):
    """api/xregion-broker.md, 5.1: the claim "cell" is the called service's cell, the key id
    carries the cell of the key."""
    from ifp_common import keys

    seen = []

    def handler(request):
        seen.append(request.headers["x-ifp-assertion"])
        return httpx.Response(200, json={})

    transport = httpx.MockTransport(handler)

    # query-api of the US cell calls the broker
    be(two_cells.volumes["us"], "query-api")
    client = ServiceClient("xregion-broker", "http://xregion-broker:8000", cell="global", transport=transport)
    asyncio.run(client.request("POST", "/v1/aggregate"))
    be_broker(two_cells)
    caller = verify_assertion(seen[0], "POST", "/v1/aggregate", keys.load_keysets())
    assert (caller.identity, caller.cell) == ("query-api", "us")

    # the broker calls a service of each cell, with that cell's key
    for cell, other in (("eu", "us"), ("us", "eu")):
        client = ServiceClient("xregion-query", f"http://xregion-query-{cell}:8000", cell=cell, transport=transport)
        asyncio.run(client.request("POST", "/v1/risk/holding_totals"))
        held = keys.KeySet.load(two_cells.volumes[cell].mount("verifier-only"), cell=cell)
        caller = verify_assertion(seen[-1], "POST", "/v1/risk/holding_totals", held, audience="xregion-query",
                                  cell=cell)
        assert (caller.identity, caller.cell) == ("xregion-broker", cell)
        asyncio.run(client.request("POST", "/v1/risk/holding_totals"))
        elsewhere = keys.KeySet.load(two_cells.volumes[other].mount("verifier-only"), cell=other)
        with pytest.raises(IfpError) as error:
            verify_assertion(seen[-1], "POST", "/v1/risk/holding_totals", elsewhere, audience="xregion-query",
                             cell=other)
        assert error.value.code == "wrong_cell"

    # the broker must say which cell it calls: it has no key otherwise
    sent = len(seen)
    for cell in (None, "global"):
        client = ServiceClient("session-service", "http://session-service-eu:8000", cell=cell, transport=transport)
        with pytest.raises(ValueError):
            asyncio.run(client.request("GET", "/v1/a"))
    # a service of a cell cannot name the other cell, and nobody can name a cell that is none
    be(two_cells.volumes["eu"], "ask-service")
    client = ServiceClient("session-service", "http://session-service-us:8000", cell="us", transport=transport)
    with pytest.raises(ValueError):
        asyncio.run(client.request("GET", "/v1/a"))
    assert len(seen) == sent  # nothing went out
    with pytest.raises(ValueError):
        ServiceClient("session-service", "http://session-service-eu:8000", cell="mars")
    assert service_client("xregion-broker", "http://xregion-broker:8000", cell="global").cell == "global"
    assert service_client("session-service", "http://session-service-eu:8000").cell is None
