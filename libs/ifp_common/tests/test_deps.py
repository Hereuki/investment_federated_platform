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
    async def needs_open(caller: Caller = fastapi.Depends(require_caller("agent-risk-*")),
                         session: SessionClaims = fastapi.Depends(require_session("query-api", check_open=True))):
        return {"sid": session.sid}

    # An allow-list for a whole router, and one inside a dependency of a dependency.
    router = fastapi.APIRouter(dependencies=[fastapi.Depends(require_caller("agent-risk-*", "ask-service"))])

    @router.get("/v1/router-guarded")
    async def router_guarded(session: SessionClaims = fastapi.Depends(require_session("query-api"))):
        return {"sid": session.sid}

    app.include_router(router)

    async def agent_with_session(caller: Caller = fastapi.Depends(require_caller("agent-risk-*")),
                                 session: SessionClaims = fastapi.Depends(require_session("query-api"))):
        return caller, session

    @app.get("/v1/nested-guarded")
    async def nested_guarded(both=fastapi.Depends(agent_with_session)):
        return {"caller": both[0].identity, "sid": both[1].sid}

    async def session_inside(session: SessionClaims = fastapi.Depends(require_session("query-api"))):
        return session

    @app.get("/v1/nested-session-only")
    async def nested_session_only(session: SessionClaims = fastapi.Depends(session_inside)):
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
    changed = token[:-40] + ("A" if token[-40] != "A" else "B") + token[-39:]  # one character of the signature
    assert code(call(Authorization="Bearer " + changed)) == (401, "session_invalid")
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


# ---------------------------------------------------------------- the default: the registered scopes of the image


def union_token(session_volume, be) -> str:
    """Signed with the real session key: the scope eu-m001 with the walls of two scopes."""
    from conftest import policy_data
    from ifp_common.walls import WallScopes

    widened = policy_data()
    widened["ifp"]["wall_scopes"]["eu-m001"]["walls"] = ["M-EU-001", "M-EU-002"]
    be(session_volume, "session-service")
    forged = sign_session_token(session_claims(walls=["M-EU-001", "M-EU-002"]) | _times(),
                                scopes=WallScopes.from_policy_data(widened))
    be(session_volume, "query-api")
    return forged


def test_a_service_that_sets_no_scopes_checks_against_the_policy_data_of_its_image(session_volume, be, app, client,
                                                                                    token):
    """LIB-10 at the door of a service. The service did nothing: app.state.wall_scopes is
    not set. The token with the walls of two scopes is refused all the same."""
    del app.state.wall_scopes
    forged = union_token(session_volume, be)
    call = headers(session_volume, "agent-risk-m001", "POST", PATH, forged)
    assert code(client.post(PATH, headers=call)) == (401, "session_invalid")
    # a good token passes, with the walls of its one scope
    good = client.post(PATH, headers=headers(session_volume, "agent-risk-m001", "POST", PATH, token))
    assert good.status_code == 200 and good.json()["walls"] == ["M-EU-001"]


def test_a_service_without_policy_data_that_did_not_say_so_accepts_no_session(session_volume, be, app, client, token,
                                                                             no_policy_data, log_lines):
    del app.state.wall_scopes
    log_lines()
    forged = union_token(session_volume, be)
    for presented in (token, forged):
        call = headers(session_volume, "agent-risk-m001", "POST", PATH, presented)
        response = client.post(PATH, headers=call)
        assert code(response) == (500, "internal_error")
        assert "policy" not in response.text and "data.json" not in response.text
    events = [line["event"] for line in log_lines()]
    assert "policy_data_unreadable" in events and "session_refused" in events


def test_a_service_whose_image_holds_no_policy_data_says_so(session_volume, be, app, client, token, no_policy_data):
    """audit-service and catalog-api hold no policy data. They say so; their tokens are then
    checked for everything but the walls of the named scope."""
    from ifp_common.walls import NOT_HELD

    app.state.wall_scopes = NOT_HELD
    good = client.post(PATH, headers=headers(session_volume, "agent-risk-m001", "POST", PATH, token))
    assert good.status_code == 200 and good.json()["wall_scope"] == "eu-m001"
    assert code(client.post(PATH, headers=headers(session_volume, "sys-sample-dashboard", "POST", PATH, token))) == (
        403, "session_holder_mismatch")


# ---------------------------------------------------------------- a route has an allow-list or no callers


def test_a_route_with_a_session_but_no_allow_list_refuses_every_caller(client, session_volume, token, log_lines):
    """Check 8 cannot be left out by accident: require_session() alone lets nobody in, not
    even the holder of the session, and says why in the log."""
    log_lines()
    for path in ("/v1/session-only", "/v1/nested-session-only"):
        for identity in ("agent-risk-m001", "wall-tests", "ask-service", "query-api"):
            call = headers(session_volume, identity, "GET", path, token)
            assert code(client.get(path, headers=call)) == (403, "caller_not_allowed"), (path, identity)
    lines = log_lines()
    assert len([line for line in lines if line["event"] == "route_without_allow_list"]) == 8
    assert all(line["level"] == "error" for line in lines if line["event"] == "route_without_allow_list")
    assert len([line for line in lines if line["event"] == "assertion_refused"]) == 8
    assert token not in str(lines)


def test_an_allow_list_on_the_router_or_inside_a_dependency_counts(client, session_volume, token):
    for path, allowed, refused in (("/v1/router-guarded", ("agent-risk-m001", "ask-service"), ("wall-tests",)),
                                   ("/v1/nested-guarded", ("agent-risk-m001",), ("wall-tests", "ask-service"))):
        for identity in allowed:
            response = client.get(path, headers=headers(session_volume, identity, "GET", path, token))
            assert response.status_code == 200 and response.json()["sid"] == SID, (path, identity)
        for identity in refused:
            call = headers(session_volume, identity, "GET", path, token)
            assert code(client.get(path, headers=call)) == (403, "caller_not_allowed"), (path, identity)


def test_wall_tests_gets_nowhere_with_someone_else_s_session(client, session_volume, token):
    """wall-tests is the identity no allow-list contains. With a valid assertion of its own
    and the session of agent-risk-m001 it is refused on every path of this service."""
    for method, path in (("POST", PATH), ("GET", "/v1/session-first"), ("GET", "/v1/session-only"),
                         ("GET", "/v1/internal"), ("GET", "/v1/open"), ("GET", "/v1/router-guarded"),
                         ("GET", "/v1/nested-guarded"), ("GET", "/v1/nested-session-only")):
        call = headers(session_volume, "wall-tests", method, path, token)
        assert code(client.request(method, path, headers=call)) == (403, "caller_not_allowed"), path


# ---------------------------------------------------------------- xregion-broker: callers of both cells


def test_the_broker_takes_callers_of_both_cells_and_knows_which(two_cells, be_broker, log_lines):
    """api/xregion-broker.md, 5.1 and test case X10, through the real dependency. The key
    sets of both cells are loaded at first use from <keys_dir>/<cell>/public."""
    be_broker(two_cells)
    app = create_app(settings.load(BaseSettings))
    path = "/v1/legs"

    @app.post(path)
    async def legs(caller: Caller = fastapi.Depends(require_caller("ask-service"))):
        return {"caller": caller.identity, "cell": caller.cell}

    def signer(cell, identity="ask-service") -> AssertionSigner:
        return AssertionSigner(identity, cell, two_cells.key(cell, identity))

    def call(test_client, token):
        return test_client.post(path, headers={"X-IFP-Assertion": token})

    with TestClient(app) as test_client:
        for cell in ("eu", "us"):
            response = call(test_client, signer(cell).make("xregion-broker", "POST", path, cell="global"))
            assert response.status_code == 200 and response.json() == {"caller": "ask-service", "cell": cell}
        assert sorted(app.state.keysets) == ["eu", "us"]

        log_lines()
        # X10: "cell" not "global"; "aud" wrong; replayed; a caller that is not on the list
        assert code(call(test_client, signer("eu").make("xregion-broker", "POST", path))) == (403, "wrong_cell")
        assert code(call(test_client, signer("us").make("session-service", "POST", path, cell="global"))) == (
            401, "assertion_wrong_audience")
        once = signer("us").make("xregion-broker", "POST", path, cell="global")
        assert call(test_client, once).status_code == 200
        assert code(call(test_client, once)) == (401, "assertion_replayed")
        assert code(call(test_client, signer("eu", "query-api").make("xregion-broker", "POST", path,
                                                                    cell="global"))) == (403, "caller_not_allowed")
        # X10: signed with a key of neither cell
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        stranger = AssertionSigner("ask-service", "eu", Ed25519PrivateKey.generate())
        assert code(call(test_client, stranger.make("xregion-broker", "POST", path, cell="global"))) == (
            401, "assertion_invalid")
        assert code(test_client.post(path)) == (401, "assertion_missing")
        refused = [line["detail"]["code"] for line in log_lines() if line["event"] == "assertion_refused"]
        assert refused == ["wrong_cell", "assertion_wrong_audience", "assertion_replayed", "caller_not_allowed",
                           "assertion_invalid", "assertion_missing"]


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
