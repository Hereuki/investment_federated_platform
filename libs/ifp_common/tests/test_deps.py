"""The FastAPI dependencies require_caller() and require_session(), through a real
application and real HTTP requests (tokens.md, 8.5 and 8.8)."""

import fastapi
import httpx
import pytest
from fastapi.testclient import TestClient

from conftest import session_claims
from ifp_common import ids, settings
from ifp_common.app import create_app
from ifp_common.assertion import AssertionSigner, Caller, require_caller
from ifp_common.audit import AuditClient
from ifp_common.http import ServiceClient
from ifp_common.session import SessionClaims, require_session, sign_session_token
from ifp_common.settings import BaseSettings

SID = "ses_0b6e1f4a9c2d4e7f8a1b3c5d7e9f0a2b"


def signer_of(volume, identity) -> AssertionSigner:
    return AssertionSigner(identity, "eu", volume.keys[(identity, "assertion")])


def assertion(volume, identity, method, path, audience="query-api") -> str:
    return signer_of(volume, identity).make(audience, method, path)


@pytest.fixture
def token(session_volume, be, scopes):
    be(session_volume, "session-service")
    return sign_session_token(session_claims(iat=..., nbf=..., exp=...) | _times(), scopes=scopes)


def _times() -> dict:
    import time

    now = int(time.time())
    return {"iat": now, "nbf": now, "exp": now + 600}


@pytest.fixture
def app(session_volume, be, scopes, token):
    """A small query-api: one path for agents with a session, one for trusted services."""
    be(session_volume, "query-api")
    app = create_app(settings.load(BaseSettings))
    app.state.wall_scopes = scopes

    @app.post("/v1/risk/{operation}")
    async def run(operation: str,
                  caller: Caller = fastapi.Depends(require_caller("agent-risk-*", "sys-*", "ask-service")),
                  session: SessionClaims = fastapi.Depends(require_session("query-api"))):
        return {"caller": caller.identity, "sid": session.sid, "wall_scope": session.wall_scope,
                "walls": sorted(session.walls), "operation": operation}

    @app.get("/v1/session-first")
    async def session_first(session: SessionClaims = fastapi.Depends(require_session("query-api")),
                            caller: Caller = fastapi.Depends(require_caller("agent-risk-*"))):
        return {"caller": caller.identity, "sid": session.sid}

    @app.get("/v1/session-only")
    async def session_only(session: SessionClaims = fastapi.Depends(require_session("query-api"))):
        return {"sid": session.sid}

    @app.get("/v1/internal")
    async def internal(caller: Caller = fastapi.Depends(require_caller("ask-service"))):
        return {"caller": caller.identity}

    @app.get("/v1/open")
    async def needs_open(session: SessionClaims = fastapi.Depends(require_session("query-api", check_open=True))):
        return {"sid": session.sid}

    return app


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client


def code(response) -> tuple[int, str]:
    body = response.json()
    assert set(body) == {"error"} and set(body["error"]) == {"code", "message", "audit_ref"}
    return response.status_code, body["error"]["code"]


def headers(volume, identity, method, path, token=None, **more) -> dict:
    out = {"X-IFP-Assertion": assertion(volume, identity, method, path)}
    if token is not None:
        out["Authorization"] = "Bearer " + token
    out.update(more)
    return out


PATH = "/v1/risk/fund_holding_weight"


def test_a_checked_call_yields_the_caller_and_the_session(client, session_volume, token):
    response = client.post(PATH, headers=headers(session_volume, "agent-risk-m001", "POST", PATH, token))
    assert response.status_code == 200
    assert response.json() == {"caller": "agent-risk-m001", "sid": SID, "wall_scope": "eu-m001",
                               "walls": ["M-EU-001"], "operation": "fund_holding_weight"}
    assert ids.is_request_id(response.headers["X-IFP-Request-Id"])


def test_the_dependencies_can_be_named_in_any_order_and_check_the_assertion_once(client, session_volume, token):
    path = "/v1/session-first"
    response = client.get(path, headers=headers(session_volume, "agent-risk-m001", "GET", path, token))
    assert response.status_code == 200 and response.json() == {"caller": "agent-risk-m001", "sid": SID}


def test_a_call_without_an_assertion_is_refused_even_with_a_valid_session(client, token, log_lines):
    log_lines()
    for path in ("/v1/session-only", "/v1/session-first"):
        assert code(client.get(path, headers={"Authorization": "Bearer " + token})) == (401, "assertion_missing")
    assert code(client.post(PATH, headers={"Authorization": "Bearer " + token})) == (401, "assertion_missing")
    assert code(client.get("/v1/internal")) == (401, "assertion_missing")
    refused = [line for line in log_lines() if line["event"] == "assertion_refused"]
    assert len(refused) == 4 and all(line["detail"]["code"] == "assertion_missing" for line in refused)


def test_a_caller_that_is_not_on_the_list_is_refused(client, session_volume, token, log_lines):
    log_lines()
    path = "/v1/internal"
    for identity in ("agent-risk-m001", "sys-sample-dashboard", "wall-tests", "query-api"):
        assert code(client.get(path, headers=headers(session_volume, identity, "GET", path))) == (
            403, "caller_not_allowed")
    assert client.get(path, headers=headers(session_volume, "ask-service", "GET", path)).json() == {
        "caller": "ask-service"}
    refused = [line for line in log_lines() if line["event"] == "assertion_refused"]
    assert [line["detail"]["iss"] for line in refused] == ["agent-risk-m001", "sys-sample-dashboard", "wall-tests",
                                                          "query-api"]
    assert all(line["detail"]["aud"] == "query-api" for line in refused)


def test_an_assertion_is_accepted_once(client, session_volume, token):
    once = headers(session_volume, "agent-risk-m001", "POST", PATH, token)
    assert client.post(PATH, headers=once).status_code == 200
    assert code(client.post(PATH, headers=once)) == (401, "assertion_replayed")
    assert code(client.post(PATH, headers=once)) == (401, "assertion_replayed")
    # a new assertion for the same call is fine
    fresh = headers(session_volume, "agent-risk-m001", "POST", PATH, token)
    assert client.post(PATH, headers=fresh).status_code == 200


def test_an_assertion_is_bound_to_method_path_and_audience(client, session_volume, token):
    for method, path, audience in (("GET", PATH, "query-api"), ("POST", PATH + "/", "query-api"),
                                   ("POST", "/v1/risk/other", "query-api")):
        bad = {"X-IFP-Assertion": assertion(session_volume, "agent-risk-m001", method, path, audience),
               "Authorization": "Bearer " + token}
        assert code(client.post(PATH, headers=bad)) == (401, "assertion_invalid")
    elsewhere = {"X-IFP-Assertion": assertion(session_volume, "agent-risk-m001", "POST", PATH, "catalog-api"),
                 "Authorization": "Bearer " + token}
    assert code(client.post(PATH, headers=elsewhere)) == (401, "assertion_wrong_audience")
    # the query string is not part of the path
    ok = headers(session_volume, "agent-risk-m001", "POST", PATH, token)
    assert client.post(PATH + "?page=2", headers=ok).status_code == 200


def test_the_path_is_compared_as_it_came_over_the_wire(client, session_volume, token):
    wire = "/v1/risk/a%20b"
    ok = headers(session_volume, "agent-risk-m001", "POST", wire, token)
    response = client.post(wire, headers=ok)
    assert response.status_code == 200 and response.json()["operation"] == "a b"
    # an assertion for the same path spelled in another way does not fit
    other = headers(session_volume, "agent-risk-m001", "POST", "/v1/risk/a+b", token)
    assert code(client.post(wire, headers=other)) == (401, "assertion_invalid")


def test_two_assertion_headers_are_refused(client, session_volume, token):
    first = assertion(session_volume, "agent-risk-m001", "POST", PATH)
    second = assertion(session_volume, "agent-risk-m001", "POST", PATH)
    twice = [("X-IFP-Assertion", first), ("X-IFP-Assertion", second), ("Authorization", "Bearer " + token)]
    assert code(client.post(PATH, headers=twice)) == (401, "assertion_invalid")
    # neither was used up by the refusal of the pair, and each still works alone
    assert client.post(PATH, headers={"X-IFP-Assertion": first, "Authorization": "Bearer " + token}).status_code == 200


def test_a_call_without_a_session_or_with_a_wrong_header_is_refused(client, session_volume, token, log_lines):
    log_lines()

    def call(**more):
        return client.post(PATH, headers=headers(session_volume, "agent-risk-m001", "POST", PATH, **more))

    assert code(call()) == (401, "session_missing")
    assert code(call(Authorization="Basic dXNlcjpwYXNz")) == (401, "session_invalid")
    assert code(call(Authorization="Bearer")) == (401, "session_invalid")
    assert code(call(Authorization="Bearer a b")) == (401, "session_invalid")
    assert code(call(Authorization=token)) == (401, "session_invalid")
    assert code(call(Authorization="Bearer " + token[:-4] + "AAAA")) == (401, "session_invalid")
    assert call(Authorization="bearer " + token).status_code == 200  # the scheme name has no case
    refused = [line for line in log_lines() if line["event"] == "session_refused"]
    assert len(refused) == 6
    assert all(line["detail"]["iss"] == "agent-risk-m001" for line in refused)
    assert token not in str(refused)


def test_an_untrusted_container_may_present_only_its_own_session(client, session_volume, token):
    """The session belongs to agent-risk-m001. Another untrusted container that got hold of
    the token cannot use it; a trusted service that passes it on can."""
    thief = headers(session_volume, "sys-sample-dashboard", "POST", PATH, token)
    assert code(client.post(PATH, headers=thief)) == (403, "session_holder_mismatch")
    relay = headers(session_volume, "ask-service", "POST", PATH, token)
    assert client.post(PATH, headers=relay).status_code == 200


def test_a_session_for_another_service_is_refused(session_volume, be, scopes, app, client):
    be(session_volume, "session-service")
    elsewhere = sign_session_token(session_claims(aud=["llm-gateway"]) | _times(), scopes=scopes)
    be(session_volume, "query-api")
    call = headers(session_volume, "agent-risk-m001", "POST", PATH, elsewhere)
    assert code(client.post(PATH, headers=call)) == (403, "session_wrong_audience")


def test_a_session_whose_walls_differ_from_the_registered_scope_is_refused(session_volume, be, app, client):
    """A token signed with the real key but naming walls its scope does not have: refused,
    because the service checks the token against the registered scopes."""
    from conftest import policy_data
    from ifp_common.walls import WallScopes

    widened = policy_data()
    widened["ifp"]["wall_scopes"]["eu-m001"]["walls"] = ["M-EU-001", "M-EU-002"]
    be(session_volume, "session-service")
    forged = sign_session_token(session_claims(walls=["M-EU-001", "M-EU-002"]) | _times(),
                                scopes=WallScopes.from_policy_data(widened))
    be(session_volume, "query-api")
    call = headers(session_volume, "agent-risk-m001", "POST", PATH, forged)
    assert code(client.post(PATH, headers=call)) == (401, "session_invalid")


# ---------------------------------------------------------------- check_open


def state_client(volume, handler) -> ServiceClient:
    return ServiceClient("session-service", "http://session-service-eu:8000", signer=signer_of(volume, "query-api"),
                         transport=httpx.MockTransport(handler))


def test_check_open_asks_session_service_and_fails_closed(app, client, session_volume, token):
    path = "/v1/open"

    def call():
        return client.get(path, headers=headers(session_volume, "agent-risk-m001", "GET", path, token))

    # no client configured: the state cannot be checked, so the call is refused
    assert code(call()) == (503, "session_state_unavailable")

    answer = {"value": httpx.Response(200, json={"sid": SID, "open": True})}
    asked = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path)
        if answer["value"] is None:
            raise httpx.ConnectError("refused", request=request)
        return answer["value"]

    app.state.session_client = state_client(session_volume, handler)
    assert call().status_code == 200
    answer["value"] = httpx.Response(200, json={"sid": SID, "open": False})
    assert code(call()) == (401, "session_closed")
    answer["value"] = httpx.Response(404, json={"error": {"code": "not_found", "message": "No.", "audit_ref": None}})
    assert code(call()) == (401, "session_closed")
    answer["value"] = httpx.Response(200, json={"sid": "ses_" + "f" * 32, "open": True})
    assert code(call()) == (503, "session_state_unavailable")
    answer["value"] = httpx.Response(500, json={})
    assert code(call()) == (503, "session_state_unavailable")
    answer["value"] = None
    assert code(call()) == (503, "session_state_unavailable")
    assert asked == [f"/v1/sessions/{SID}/state"] * 6


# ---------------------------------------------------------------- the audit hook


def test_a_refused_credential_is_audited_where_the_service_has_an_audit_client(app, client, session_volume, token):
    events = []
    down = {"is": False}

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        if down["is"]:
            raise httpx.ConnectError("refused", request=request)
        events.append(json.loads(request.content))
        return httpx.Response(201, json={"event_id": "evt_" + f"{len(events):032x}", "seq": len(events),
                                         "event_time": "2026-12-21T09:15:00Z", "payload_refs": []})

    inner = ServiceClient("audit-service", "http://audit-service-eu:8000", signer=signer_of(session_volume, "query-api"),
                          transport=httpx.MockTransport(handler))
    app.state.audit = AuditClient("unused", client=inner)

    path = "/v1/internal"
    refused = client.get(path, headers=headers(session_volume, "agent-risk-m001", "GET", path))
    assert code(refused) == (403, "caller_not_allowed")
    assert refused.json()["error"]["audit_ref"] == "evt_" + f"{1:032x}"
    assert events[0]["event_type"] == "call.refused" and events[0]["outcome"] == "refused"
    assert events[0]["reason_code"] == "caller_not_allowed"
    assert events[0]["fields"] == {"caller": "agent-risk-m001", "path": path, "method": "GET"}

    missing = client.get(path)
    assert code(missing) == (401, "assertion_missing") and missing.json()["error"]["audit_ref"] == "evt_" + f"{2:032x}"
    assert events[1]["fields"] == {"caller": None, "path": path, "method": "GET"}

    # a path that is not a plain identifier is not written into the trail
    odd = "/v1/risk/a%20b%0Ac"
    assert code(client.post(odd)) == (401, "assertion_missing")
    assert events[2]["fields"]["path"] in (odd, None) and "\n" not in str(events[2]["fields"]["path"])

    # the session token never reaches the audit event of a refusal
    thief = headers(session_volume, "sys-sample-dashboard", "POST", PATH, token)
    assert code(client.post(PATH, headers=thief)) == (403, "session_holder_mismatch")
    assert events[3]["reason_code"] == "session_holder_mismatch" and token not in str(events[3])

    # the audit trail is down: the call is refused all the same, with its own code
    down["is"] = True
    still = client.get(path, headers=headers(session_volume, "agent-risk-m001", "GET", path))
    assert code(still) == (403, "caller_not_allowed") and still.json()["error"]["audit_ref"] is None
    assert len(events) == 4


# ---------------------------------------------------------------- how the dependencies are declared


@pytest.mark.parametrize("allowed", [(), ("",), ("*",), ("Ask-Service",), ("ask service",), ("agent-*-m001",),
                                     ("ask-service", 5), ("**",)])
def test_require_caller_refuses_a_list_that_allows_nobody_or_everybody(allowed):
    with pytest.raises(ValueError):
        require_caller(*allowed)


@pytest.mark.parametrize("audience", ["", "Query-Api", "query api", None, "*"])
def test_require_session_needs_an_audience_name(audience):
    with pytest.raises(ValueError):
        require_session(audience)


def test_the_health_paths_need_no_credential(client):
    assert client.get("/healthz").status_code == 200
    assert client.get("/readyz").status_code == 200
