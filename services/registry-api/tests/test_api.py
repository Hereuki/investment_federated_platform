"""The routes of registry-api without a database (level L1).

What is checked here is everything a route decides before and around the SQL: who may call
it, the wall scope it filters by, the approval of a restriction change, the audit event
before the commit, and the refusal of everything the contract does not name. The rows come
from stand-ins put into app.repo; the tests with a real PostgreSQL are in l2/.

Test names carry the id of the case in docs/test-plans/registry-api.md where there is one.
"""

import datetime
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ifp_common.errors import IfpError

from app import api, repo
from app.manifest import manifest_sha256

from conftest import IDENTITIES, error_code

UTC = datetime.timezone.utc
T0 = datetime.datetime(2026, 12, 21, 8, 40, 11, tzinfo=UTC)
BUILD = "b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e"
REQUEST = "req_7d1e3f5a9b2c4d6e8f0a1b2c3d4e5f6a"
RESTRICTION = "rst_0a1b2c3d4e5f60718293a4b5c6d7e8f9"
ENTITIES = [{"class": "ifp:Issuer", "id": "ISS-GL-0042"}]


def build_row(**changes) -> dict:
    row = {
        "build_id": BUILD, "projection": "risk", "wall_scope": "eu-m001", "walls": ["M-EU-001"], "region": "EU",
        "kind": "standing", "time_mode": "latest", "as_of": datetime.date(2026, 12, 21), "known_at": T0, "cutoff": T0,
        "status": "live", "slot_no": 3, "manifest_sha256": "a" * 64, "synthetic": True, "resident": True,
        "items_outside_view": 117, "sources_left_out": [], "request_id": REQUEST, "created_at": T0,
        "published_at": T0, "live_at": T0, "retired_at": None, "expires_at": None, "failure_code": None,
        "manifest": {"build_id": BUILD},
        "slot_generation": 17,  # only on the row repo.lock_build_for_publish returns
    }
    row.update(changes)
    return row


def request_row(**changes) -> dict:
    row = {
        "request_id": REQUEST, "projection": "risk", "wall_scope": "eu-m001", "kind": "standing",
        "time_mode": "latest", "as_of": None, "known_at": None, "requested_by": "service:first-builds",
        "reason": "first_start", "requested_at": T0, "status": "queued", "claimed_at": None, "finished_at": None,
        "build_id": None, "refusal_code": None, "build_status": None, "failure_code": None,
    }
    row.update(changes)
    return row


def restriction_row(**changes) -> dict:
    row = {
        "restriction_id": RESTRICTION, "entities": ENTITIES, "reason_code": "inside_information", "added_at": T0,
        "added_by": "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d", "add_approved_by": "9f8e7d6c-5b4a-4f3e-9d2c-1b0a9f8e7d6c",
        "removed_at": None, "removed_by": None, "remove_approved_by": None,
    }
    row.update(changes)
    return row


def returns(value):
    """A stand-in for a function of app.repo: returns `value`, remembers how it was called."""
    async def stand_in(*args, **kw):
        stand_in.calls.append((args, kw))
        if isinstance(value, Exception):
            raise value
        return value
    stand_in.calls = []
    return stand_in


@pytest.fixture
def rows(monkeypatch):
    """Put stand-ins into app.repo: rows(live_builds=[...], resolve=row, ...)."""
    made = {}

    def put(**functions):
        for name, value in functions.items():
            made[name] = returns(value)
            monkeypatch.setattr(repo, name, made[name])
        return made

    return put


# ------------------------------------------------------------------ who may call what

# One request per route of section 5. A good request, so that an allowed caller gets past
# every check that comes before the database.
STANDING = {"projection": "risk", "wall_scope": "eu-m001", "kind": "standing", "time_mode": "latest",
            "requested_by": "service:first-builds", "reason": "first_start"}
ROUTES = [
    # name of the line in CALLERS, method, path, params, body
    ("live_builds", "GET", "/v1/live-builds", {"wall_scope": "eu-m001"}, None),
    ("resolve", "POST", "/v1/builds/resolve", None,
     {"projection": "risk", "wall_scope": "eu-m001", "time_pair": {"mode": "latest"}}),
    ("builds_and_slots", "GET", "/v1/builds", {"wall_scope": "eu-m001"}, None),
    ("builds_and_slots", "GET", f"/v1/builds/{BUILD}", {"wall_scope": "eu-m001"}, None),
    ("builds_and_slots", "GET", "/v1/slots", {"wall_scope": "eu-m001"}, None),
    ("restrictions_read", "GET", "/v1/restrictions", None, None),
    ("restrictions_change", "POST", "/v1/restrictions", None,
     {"entities": ENTITIES, "reason_code": "inside_information"}),
    ("restrictions_change", "DELETE", f"/v1/restrictions/{RESTRICTION}", None, None),
    ("queue", "POST", "/v1/build-requests", None, STANDING),
    ("requests_read", "GET", "/v1/build-requests", {"projection": "risk", "wall_scope": "eu-m001"}, None),
    ("requests_read", "GET", f"/v1/build-requests/{REQUEST}", {"wall_scope": "eu-m001"}, None),
    ("builder", "POST", "/v1/build-requests/claim", None, {}),
    ("builder", "POST", f"/v1/build-requests/{REQUEST}/refuse", None, {"refusal_code": "standing_builds_only"}),
    ("builder", "POST", f"/v1/builds/{BUILD}/reserve-slot", None, {}),
    ("builder", "POST", f"/v1/builds/{BUILD}/publish", None, {"manifest": {}, "manifest_sha256": "0" * 64}),
    ("builder", "POST", f"/v1/builds/{BUILD}/fail", None, {"failure_code": "tests_failed", "step": "test"}),
    ("builder", "POST", f"/v1/builds/{BUILD}/expire", None, {}),
    ("builder", "POST", f"/v1/builds/{BUILD}/retire", None, {}),
    ("builder", "POST", "/v1/slots/3/release", None, {}),
    ("builder", "GET", "/v1/builds/due-for-retire", None, None),
    # Drawing 07 (branch 44)
    ("builds_and_slots", "GET", "/v1/slots", {"wall_scope": "eu-m001", "pool": "neo4j"}, None),
    ("builder", "POST", "/v1/slots/1/release", {"pool": "neo4j"}, {}),
    ("builder", "POST", f"/v1/builds/{BUILD}/reserve-slot", None, {"pool": "neo4j"}),
    ("builder", "PUT", f"/v1/builds/{BUILD}/membership", None,
     {"entity_ids": ["ISS-GL-0042"], "count": 1, "sha256": repo.membership_sha256(["ISS-GL-0042"])}),
    ("restricted_membership", "POST", "/v1/builds/restricted-membership", None, {"build_ids": [BUILD]}),
]
NOT_CALLERS = [(line, method, path, params, body, identity)
               for line, method, path, params, body in ROUTES
               for identity in IDENTITIES if identity not in api.CALLERS[line]]


def _served(routes):
    """(method, path) of every route, also of the routes inside an included router."""
    for route in routes:
        inner = getattr(route, "original_router", None)
        if inner is not None:
            yield from _served(inner.routes)
        else:
            for method in getattr(route, "methods", None) or ():
                yield method, route.path


def test_the_routes_are_exactly_those_of_the_contract(parts):
    """REG-15, first half: the registry has no route that the contract does not name - in
    particular none that returns a contract, a template or an agent's instructions."""
    runtime = parts[0]
    app = api.create_registry_app(runtime, start_release_task=False)
    served = {(method, path) for method, path in _served(app.routes) if method not in ("HEAD", "OPTIONS")}
    assert served == {
        ("GET", "/healthz"), ("GET", "/readyz"),
        ("GET", "/v1/live-builds"), ("POST", "/v1/builds/resolve"), ("GET", "/v1/builds"),
        ("GET", "/v1/builds/{build_id}"), ("GET", "/v1/slots"), ("GET", "/v1/restrictions"),
        ("POST", "/v1/restrictions"), ("DELETE", "/v1/restrictions/{restriction_id}"),
        ("POST", "/v1/build-requests"), ("GET", "/v1/build-requests"), ("GET", "/v1/build-requests/{request_id}"),
        ("POST", "/v1/build-requests/claim"), ("POST", "/v1/build-requests/{request_id}/refuse"),
        ("POST", "/v1/builds/{build_id}/reserve-slot"), ("POST", "/v1/builds/{build_id}/publish"),
        ("POST", "/v1/builds/{build_id}/fail"), ("POST", "/v1/builds/{build_id}/expire"),
        ("POST", "/v1/builds/{build_id}/retire"), ("POST", "/v1/slots/{slot_no}/release"),
        ("GET", "/v1/builds/due-for-retire"),
        # Drawing 07 (branch 44): the membership record and the restricted-membership route.
        ("PUT", "/v1/builds/{build_id}/membership"), ("POST", "/v1/builds/restricted-membership"),
    }


@pytest.mark.parametrize("path", [
    "/v1/contracts", "/v1/contracts/risk", "/v1/templates", "/v1/templates/risk", "/v1/instructions",
    "/v1/agents/agent-risk-m001/instructions", "/v1/release", "/v1/policy", "/v1/wall-scopes", "/contracts",
    "/generated/policy/data.json", "/v1/restrictions/" + RESTRICTION, "/docs", "/openapi.json",
])
def test_reg_15_no_route_returns_a_contract_a_template_or_instructions(call, parts, path):
    """REG-15: static artefacts are in images, not behind this API."""
    for identity in ("ask-service", "query-api", "oversight-service", "projection-builder", "agent-risk-m001"):
        response = call.request(identity, "GET", path)
        assert response.status_code in (404, 405), (identity, path, response.status_code)
        assert "risk" not in response.text and "instructions" not in response.text.replace(path, "")
    assert parts[2].transactions == []


@pytest.mark.parametrize("line,method,path,params,body,identity", NOT_CALLERS,
                         ids=[f"{m} {p} by {i}" for _, m, p, _, _, i in NOT_CALLERS])
def test_a_caller_that_is_not_on_the_list_of_a_route_is_refused(call, parts, line, method, path, params, body,
                                                                 identity):
    """Section 2 of the contract, for every route and every identity that has a key."""
    _, audit, database, keys = parts
    headers = {"X-IFP-Approval": keys.approval()} if line == "restrictions_change" else None
    response = call.request(identity, method, path, params=params, json=body, headers=headers)
    assert (response.status_code, error_code(response)) == (403, "caller_not_allowed")
    assert database.transactions == []  # nothing was read, nothing was changed
    refused = audit.of_type("call.refused")
    assert len(refused) == 1 and refused[0]["fields"]["caller"] == identity
    assert refused[0]["reason_code"] == "caller_not_allowed" and refused[0]["outcome"] == "refused"
    assert response.json()["error"]["audit_ref"] == refused[0]["event_id"]


@pytest.mark.parametrize("line,method,path,params,body", ROUTES, ids=[f"{m} {p}" for _, m, p, _, _ in ROUTES])
def test_every_caller_on_the_list_of_a_route_gets_past_the_list(call, parts, rows, line, method, path, params, body):
    rows(live_builds=[], resolve=None, last_restriction_change=None, restrictions=[], list_builds=[], get_build=None,
         slots=[], list_requests=[], get_request=None, claim=None, due_for_retire=[],
         queue_request=IfpError(409, "build_state_conflict", "x"), refuse=IfpError(404, "not_found", "x"),
         reserve_slot=IfpError(404, "not_found", "x"), lock_build_for_publish=IfpError(404, "not_found", "x"),
         fail=IfpError(404, "not_found", "x"), expire=IfpError(404, "not_found", "x"),
         retire=IfpError(404, "not_found", "x"), release_slot=IfpError(404, "not_found", "x"),
         add_restriction=IfpError(409, "approval_already_used", "x"),
         remove_restriction=IfpError(404, "not_found", "x"),
         write_membership=IfpError(404, "not_found", "x"), restricted_membership={BUILD: True})
    _, audit, _, keys = parts
    for identity in api.CALLERS[line]:
        headers = None
        if line == "restrictions_change":
            headers = {"X-IFP-Approval": keys.approval(
                kind="restriction_add" if method == "POST" else "restriction_remove",
                target={"entities": ENTITIES} if method == "POST" else {"restriction_id": RESTRICTION})}
        sent = body
        if line == "queue":
            kind = api.KIND_OF_CALLER[identity]
            sent = dict(STANDING, requested_by="service:" + identity) if kind == "standing" else {
                "projection": "risk", "wall_scope": "eu-m001", "kind": "requested", "time_mode": "fixed",
                "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z",
                "requested_by": "person:0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"}
        response = call.request(identity, method, path, params=params, json=sent, headers=headers)
        assert error_code(response) not in ("caller_not_allowed", "validation_failed", "approval_invalid"), \
            (identity, response.status_code, response.text)
        assert response.status_code not in (401, 403)
    assert audit.of_type("call.refused") == []


# ------------------------------------------------------------------ REG-16: the assertion


def _assertion(keys, identity="ask-service", *, key=None, kid=None, **changes) -> str:
    """A hand-built assertion (tokens.md, section 3); `changes` replace claims."""
    good = jwt.decode(keys.assertion(identity, "GET", "/v1/live-builds"), options={"verify_signature": False})
    claims = {**good, **changes}
    return jwt.encode({name: value for name, value in claims.items() if value is not ...},
                      key or keys.assertion_keys[identity], algorithm="EdDSA",
                      headers={"typ": "ifp-sa+jwt", "kid": kid or f"eu.{identity}.assertion"})


def _get(call, token):
    headers = {} if token is None else {"X-IFP-Assertion": token}
    return call.client.get("/v1/live-builds", params={"wall_scope": "eu-m001"}, headers=headers)


def test_reg_16_a_call_without_an_assertion_is_refused(call, parts):
    response = _get(call, None)
    assert (response.status_code, error_code(response)) == (401, "assertion_missing")
    assert parts[2].transactions == []


def test_reg_16_an_expired_assertion_is_refused(call, parts):
    from ifp_common import clock

    clock.freeze(datetime.datetime.now(UTC) - datetime.timedelta(minutes=5))
    old = parts[3].assertion("ask-service", "GET", "/v1/live-builds")  # made five minutes ago
    clock.unfreeze()
    response = _get(call, old)
    assert (response.status_code, error_code(response)) == (401, "assertion_expired")
    now = int(time.time())
    response = _get(call, _assertion(parts[3], iat=now + 300, exp=now + 330))  # not valid yet
    assert (response.status_code, error_code(response)) == (401, "assertion_expired")
    response = _get(call, _assertion(parts[3], iat=now - 10, exp=now + 3600))  # lives longer than an assertion may
    assert response.status_code == 401
    assert parts[2].transactions == []


def test_reg_16_an_assertion_for_another_service_is_refused(call, parts):
    for token in (parts[3].assertion("ask-service", "GET", "/v1/live-builds", audience="catalog-api"),
                  _assertion(parts[3], aud="catalog-api")):
        response = _get(call, token)
        assert (response.status_code, error_code(response)) == (401, "assertion_wrong_audience")
    assert parts[2].transactions == []


def test_reg_16_a_replayed_assertion_is_refused(call, parts, rows):
    rows(live_builds=[])
    token = parts[3].assertion("ask-service", "GET", "/v1/live-builds")
    assert _get(call, token).status_code == 200
    again = _get(call, token)
    assert (again.status_code, error_code(again)) == (401, "assertion_replayed")
    assert len(parts[2].transactions) == 1


def test_reg_16_an_assertion_signed_with_another_key_or_for_another_request_is_refused(call, parts):
    keys = parts[3]
    forged = _assertion(keys, key=Ed25519PrivateKey.generate())
    other_identity = _assertion(keys, key=keys.assertion_keys["catalog-api"])  # says ask-service, signed by catalog-api
    other_path = keys.assertion("ask-service", "GET", "/v1/builds")
    other_method = keys.assertion("ask-service", "POST", "/v1/live-builds")
    other_cell = _assertion(keys, cell="us")
    for token in (forged, other_identity, other_path, other_method, "x.y.z", ""):
        response = _get(call, token)
        assert response.status_code == 401 and error_code(response) in ("assertion_invalid", "assertion_missing"), token
    response = _get(call, other_cell)
    assert response.status_code in (401, 403) and error_code(response) in ("wrong_cell", "assertion_invalid")
    assert parts[2].transactions == []
    assert all(event["event_type"] == "call.refused" for event in parts[1].events)


def test_two_assertion_headers_are_refused(call, parts):
    keys = parts[3]
    response = call.client.get("/v1/live-builds", params={"wall_scope": "eu-m001"}, headers=[
        ("X-IFP-Assertion", keys.assertion("ask-service", "GET", "/v1/live-builds")),
        ("X-IFP-Assertion", keys.assertion("ask-service", "GET", "/v1/live-builds")),
    ])
    assert (response.status_code, error_code(response)) == (401, "assertion_invalid")


# ------------------------------------------------------------------ before release.loaded


@pytest.mark.parametrize("line,method,path,params,body", ROUTES, ids=[f"{m} {p}" for _, m, p, _, _ in ROUTES])
def test_before_release_loaded_is_recorded_no_route_is_served(call, parts, line, method, path, params, body):
    """Section 7: until release.loaded is in the audit trail every /v1/ route answers 503."""
    runtime, _, database, _ = parts
    runtime.released = False
    response = call.request(api.CALLERS[line][0], method, path, params=params, json=body)
    assert (response.status_code, error_code(response)) == (503, "registry_api_unavailable")
    assert database.transactions == []


def test_readyz_names_the_two_checks(call, parts):
    runtime, _, database, _ = parts
    assert call.client.get("/readyz").json() == {"status": "ready",
                                                "checks": {"platform_db": True, "release_recorded": True}}
    runtime.released = False
    response = call.client.get("/readyz")
    assert response.status_code == 503
    assert response.json()["checks"] == {"platform_db": True, "release_recorded": False}
    runtime.released, database.up = True, False
    response = call.client.get("/readyz")
    assert response.status_code == 503 and response.json()["checks"]["platform_db"] is False
    assert call.client.get("/healthz").status_code == 200  # health is not readiness


def test_a_database_that_is_down_is_503_and_no_event(call, parts):
    _, audit, database, _ = parts
    database.up = False
    response = call.request("ask-service", "GET", "/v1/live-builds", params={"wall_scope": "eu-m001"})
    assert (response.status_code, error_code(response)) == (503, "registry_api_unavailable")
    assert audit.events == []


# ------------------------------------------------------------------ the wall filter (section 4)


def test_reg_09_a_scope_of_one_mandate_lists_builds_of_that_mandate_and_of_no_wall_only(call, parts, rows):
    """REG-09. The stand-in gives rows of every scope, as a database with a broken filter
    would: the route's own second check must drop what is outside {M-EU-001}."""
    everything = [
        build_row(build_id="b_" + "1" * 32, wall_scope="eu-public", walls=[]),
        build_row(build_id="b_" + "2" * 32, wall_scope="eu-m001", walls=["M-EU-001"]),
        build_row(build_id="b_" + "3" * 32, wall_scope="eu-m002", walls=["M-EU-002"]),
        build_row(build_id="b_" + "4" * 32, wall_scope="eu-rl01", walls=["RL-EU-01"]),
        build_row(build_id="b_" + "5" * 32, wall_scope="eu-all", walls=["M-EU-001", "M-EU-002", "RL-EU-01"]),
    ]
    made = rows(list_builds=everything)
    response = call.request("oversight-service", "GET", "/v1/builds", params={"wall_scope": "eu-m001"})
    assert response.status_code == 200
    assert [(item["wall_scope"], item["walls"]) for item in response.json()["items"]] == \
        [("eu-public", []), ("eu-m001", ["M-EU-001"])]
    # ... and the SQL was asked for that scope
    scope = made["list_builds"].calls[0][1]["scope"]
    assert (scope.id, sorted(scope.walls), scope.all_walls) == ("eu-m001", ["M-EU-001"], False)
    assert repo._wall_filter(scope) == (" AND b.walls <@ %s::text[]", [["M-EU-001"]])


def test_reg_09_the_sql_filter_is_left_out_only_for_the_builder_and_the_all_walls_scope(policy):
    assert repo._wall_filter(None) == ("", [])
    assert repo._wall_filter(policy.scope("eu-all")) == ("", [])
    assert repo._wall_filter(policy.scope("eu-public")) == (" AND b.walls <@ %s::text[]", [[]])
    for scope_id in ("eu-m001", "eu-m002", "eu-rl01", "eu-public"):
        assert repo._wall_filter(policy.scope(scope_id))[0] != ""


def test_reg_09_one_build_and_the_build_of_a_slot_outside_the_scope_do_not_exist(call, rows):
    rows(get_build=build_row(wall_scope="eu-m002", walls=["M-EU-002"]),
         slots=[{"slot_no": 1, "state": "assigned", "build_id": BUILD, "generation": 5, "updated_at": T0,
                 "build_walls": ["M-EU-002"]},
                {"slot_no": 2, "state": "assigned", "build_id": "b_" + "2" * 32, "generation": 1, "updated_at": T0,
                 "build_walls": ["M-EU-001"]},
                {"slot_no": 3, "state": "idle", "build_id": None, "generation": 0, "updated_at": T0,
                 "build_walls": None}])
    response = call.request("oversight-service", "GET", f"/v1/builds/{BUILD}", params={"wall_scope": "eu-m001"})
    assert (response.status_code, error_code(response)) == (404, "not_found")
    slots = call.request("oversight-service", "GET", "/v1/slots", params={"wall_scope": "eu-m001"}).json()["items"]
    assert [(slot["slot_no"], slot["state"], slot["build_id"]) for slot in slots] == \
        [(1, "assigned", None), (2, "assigned", "b_" + "2" * 32), (3, "idle", None)]
    # the builder works for no session: it sees every build
    slots = call.request("projection-builder", "GET", "/v1/slots").json()["items"]
    assert [slot["build_id"] for slot in slots] == [BUILD, "b_" + "2" * 32, None]


def test_a_caller_that_acts_for_a_session_must_say_its_wall_scope(call, parts):
    for path in ("/v1/builds", f"/v1/builds/{BUILD}", "/v1/slots"):
        response = call.request("oversight-service", "GET", path)
        assert (response.status_code, error_code(response)) == (422, "validation_failed"), path
    response = call.request("ask-service", "GET", "/v1/live-builds")
    assert (response.status_code, error_code(response)) == (422, "validation_failed")
    for params in ({"projection": "risk"}, {"wall_scope": "eu-m001"}, {}):
        for identity in ("ask-service", "query-api"):
            response = call.request(identity, "GET", "/v1/build-requests", params=params)
            assert (response.status_code, error_code(response)) == (422, "validation_failed")
    assert parts[2].transactions == []


def test_one_build_request_is_read_for_a_session_only_with_its_wall_scope(call, parts, rows):
    """5.7, one request: ask-service and query-api act for a session. Without the wall scope
    they get nothing - not even a look at the database - so a queue entry of another wall
    cannot be read by leaving the parameter out."""
    made = rows(get_request=request_row(wall_scope="eu-m002", kind="requested", time_mode="fixed",
                                        requested_by="person:0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"))
    for identity in api.MUST_GIVE_PROJECTION_AND_SCOPE:
        response = call.request(identity, "GET", f"/v1/build-requests/{REQUEST}")
        assert (response.status_code, error_code(response)) == (422, "validation_failed"), identity
        assert "eu-m002" not in response.text and "person:" not in response.text
    assert made["get_request"].calls == [] and parts[2].transactions == []
    # with the scope of another wall the request does not exist; with its own it is returned
    for identity in api.MUST_GIVE_PROJECTION_AND_SCOPE:
        other = call.request(identity, "GET", f"/v1/build-requests/{REQUEST}", params={"wall_scope": "eu-m001"})
        assert (other.status_code, error_code(other)) == (404, "not_found")
        own = call.request(identity, "GET", f"/v1/build-requests/{REQUEST}", params={"wall_scope": "eu-m002"})
        assert own.status_code == 200 and own.json()["wall_scope"] == "eu-m002"
    # the two callers that act for no session (5.7) read a request by its id alone
    for identity in ("first-builds", "projection-builder"):
        assert call.request(identity, "GET", f"/v1/build-requests/{REQUEST}").status_code == 200
    assert set(api.CALLERS["requests_read"]) == {"first-builds", "projection-builder", "ask-service", "query-api"}


@pytest.mark.parametrize("scope", [
    "us-m001",                 # a scope of the other cell
    "us-all",
    "eu-m003",                 # not registered
    "eu-m001,eu-m002",         # two scopes in one text: a union is no scope
    "eu-m001 eu-m002",
    "eu-m001|eu-m002",
    "M-EU-001",                # a wall is not a scope
    '["eu-m001","eu-m002"]',
    "*", "", "EU-M001", "eu-m001 ",
])
def test_a_scope_of_the_other_cell_an_unknown_scope_and_a_union_are_no_scope(call, parts, rows, scope):
    """A wall scope is one registered scope of this cell. Anything else gets nothing - not an
    empty list of the builds it may see, and not the builds of the scopes it names."""
    made = rows(live_builds=[build_row()], list_builds=[build_row()], get_build=build_row(), slots=[],
                resolve=build_row(), last_restriction_change=None, restrictions=[], list_requests=[request_row()],
                get_request=request_row())
    calls = [
        ("ask-service", "GET", "/v1/live-builds", {"wall_scope": scope}, None),
        ("oversight-service", "GET", "/v1/builds", {"wall_scope": scope}, None),
        ("oversight-service", "GET", f"/v1/builds/{BUILD}", {"wall_scope": scope}, None),
        ("oversight-service", "GET", "/v1/slots", {"wall_scope": scope}, None),
        ("query-api", "POST", "/v1/builds/resolve", None,
         {"projection": "risk", "wall_scope": scope, "time_pair": {"mode": "latest"}}),
        ("ask-service", "GET", "/v1/build-requests", {"projection": "risk", "wall_scope": scope}, None),
        ("ask-service", "GET", f"/v1/build-requests/{REQUEST}", {"wall_scope": scope}, None),
    ]
    for identity, method, path, params, body in calls:
        response = call.request(identity, method, path, params=params, json=body)
        assert (response.status_code, error_code(response)) == (404, "not_found"), (path, response.text)
    queued = call.request("query-api", "POST", "/v1/build-requests", json={
        "projection": "risk", "wall_scope": scope, "kind": "requested", "time_mode": "fixed", "as_of": "2026-06-30",
        "known_at": "2026-07-15T23:59:59Z", "requested_by": "person:0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"})
    assert (queued.status_code, error_code(queued)) == (422, "validation_failed")
    assert parts[2].transactions == [] and all(not stand_in.calls for stand_in in made.values())


def test_two_wall_scope_parameters_get_neither(call, parts):
    """?wall_scope=eu-m001&wall_scope=eu-m002 is not the union of the two and not the first one."""
    for identity, path in (("ask-service", "/v1/live-builds"), ("oversight-service", "/v1/builds"),
                           ("oversight-service", "/v1/slots"), ("oversight-service", f"/v1/builds/{BUILD}"),
                           ("ask-service", f"/v1/build-requests/{REQUEST}")):
        response = call.request(identity, "GET", path, params=[("wall_scope", "eu-m001"), ("wall_scope", "eu-m002")])
        assert (response.status_code, error_code(response)) == (422, "validation_failed"), path
    assert parts[2].transactions == []


def test_an_unknown_query_parameter_is_refused(call, parts):
    for identity, path, params in (
        ("ask-service", "/v1/live-builds", {"wall_scope": "eu-m001", "walls": "M-EU-002"}),
        ("oversight-service", "/v1/builds", {"wall_scope": "eu-m001", "all": "true"}),
        ("oversight-service", "/v1/builds", {"wall_scope": "eu-m001", "status": "everything"}),
        ("oversight-service", "/v1/builds", {"wall_scope": "eu-m001", "limit": "0"}),
        ("oversight-service", "/v1/builds", {"wall_scope": "eu-m001", "limit": "201"}),
        ("oversight-service", "/v1/builds", {"wall_scope": "eu-m001", "cursor": "not a cursor"}),
        ("oversight-service", "/v1/builds", {"wall_scope": "eu-m001", "kind": "any"}),
        ("oversight-service", "/v1/builds", {"wall_scope": "eu-m001", "projection": "risk' OR '1'='1"}),
        ("query-api", "/v1/restrictions", {"state": "removed"}),
        ("query-api", "/v1/restrictions", {"wall_scope": "eu-m001"}),
        ("projection-builder", "/v1/builds/due-for-retire", {"wall_scope": "eu-m001"}),
        ("projection-builder", "/v1/build-requests", {"requested_by": "anyone"}),
        ("projection-builder", "/v1/build-requests", {"as_of": "30.06.2026"}),
    ):
        response = call.request(identity, "GET", path, params=params)
        assert (response.status_code, error_code(response)) == (422, "validation_failed"), (path, params)
    assert parts[2].transactions == []


def test_live_builds_shows_what_the_contract_names_and_nothing_else(call, rows):
    made = rows(live_builds=[build_row(), build_row(build_id="b_" + "9" * 32, wall_scope="eu-m002",
                                                    walls=["M-EU-002"])])
    response = call.request("ask-service", "GET", "/v1/live-builds", params={"wall_scope": "eu-m001"})
    assert response.json() == {"next_cursor": None, "items": [{
        "projection": "risk", "build_id": BUILD, "wall_scope": "eu-m001", "published_at": "2026-12-21T08:40:11Z",
        "live_at": "2026-12-21T08:40:11Z", "synthetic": True, "resident": True}]}
    assert made["live_builds"].calls[0][0][1] == "eu-m001"


def test_a_request_of_another_scope_does_not_exist_for_a_session(call, rows):
    rows(get_request=request_row(wall_scope="eu-m002"))
    response = call.request("ask-service", "GET", f"/v1/build-requests/{REQUEST}", params={"wall_scope": "eu-m001"})
    assert (response.status_code, error_code(response)) == (404, "not_found")
    response = call.request("ask-service", "GET", f"/v1/build-requests/{REQUEST}", params={"wall_scope": "eu-m002"})
    assert response.status_code == 200 and response.json()["wall_scope"] == "eu-m002"
    response = call.request("ask-service", "GET", f"/v1/build-requests/{REQUEST}", params={"wall_scope": "eu-all"})
    assert response.status_code == 200


# ------------------------------------------------------------------ resolve (5.2)


def test_resolve_gives_the_restricted_entities_to_the_query_api_instances_only(call, rows):
    restriction = restriction_row()
    for identity in ("query-api", "systems-query", "xregion-query", "ask-service"):
        made = rows(resolve=build_row(), last_restriction_change=T0 + datetime.timedelta(hours=1),
                    restrictions=[restriction])
        response = call.request(identity, "POST", "/v1/builds/resolve", json={
            "projection": "risk", "wall_scope": "eu-m001", "time_pair": {"mode": "latest"}})
        assert response.status_code == 200, response.text
        body = response.json()
        assert set(body) == {"build", "standing_restriction_notice", "last_restriction_change_at",
                             "restricted_entities"}
        assert body["standing_restriction_notice"] is True  # the list changed after the build went live
        assert body["last_restriction_change_at"] == "2026-12-21T09:40:11Z"
        if identity == "ask-service":
            assert body["restricted_entities"] is None
            assert made["restrictions"].calls == []  # not even read
            assert "ISS-GL-0042" not in response.text
        else:
            assert body["restricted_entities"] == ENTITIES


@pytest.mark.parametrize("published,live,changed,notice", [
    # (tests passed, last switch, last change of the list) in minutes after T0 -> the notice
    (0, 1, 5, True),      # made and switched before the change
    (6, 7, 5, False),     # made and switched after the change
    (0, 9, 5, True),      # a rollback: made before the change, made live again after it
    (4, 6, 5, True),      # tests passed before the change, switched after it: its content is older
    (0, 1, None, False),  # the list never changed
])
def test_the_standing_restriction_notice_is_due_for_a_build_made_before_the_last_change(call, rows, published, live,
                                                                                        changed, notice):
    """5.2, with the reading that keeps the record safe: a build is as old as its content. A
    rollback gives an old build a new live_at; it still owes the notice."""
    minute = datetime.timedelta(minutes=1)
    rows(resolve=build_row(published_at=T0 + published * minute, live_at=T0 + live * minute),
         last_restriction_change=None if changed is None else T0 + changed * minute, restrictions=[])
    response = call.request("ask-service", "POST", "/v1/builds/resolve", json={
        "projection": "risk", "wall_scope": "eu-m001", "time_pair": {"mode": "latest"}})
    assert response.status_code == 200, response.text
    assert response.json()["standing_restriction_notice"] is notice


def test_resolve_without_a_live_build_is_no_live_build(call, rows):
    rows(resolve=None, last_restriction_change=None, restrictions=[])
    response = call.request("query-api", "POST", "/v1/builds/resolve", json={
        "projection": "risk", "wall_scope": "eu-m001", "time_pair": {"mode": "latest"}})
    assert (response.status_code, error_code(response)) == (404, "no_live_build")
    fixed = {"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"}
    response = call.request("query-api", "POST", "/v1/builds/resolve", json={
        "projection": "risk", "wall_scope": "eu-m001", "time_pair": fixed})
    assert (response.status_code, error_code(response)) == (404, "no_live_build")
    unknown = call.request("query-api", "POST", "/v1/builds/resolve", json={
        "projection": "payroll", "wall_scope": "eu-m001", "time_pair": {"mode": "latest"}})
    assert (unknown.status_code, error_code(unknown)) == (404, "not_found")


def test_resolve_never_returns_a_build_of_another_scope(call, rows):
    """Even if the database gave one (it cannot: the statement asks for the scope)."""
    rows(resolve=build_row(wall_scope="eu-m002", walls=["M-EU-002"]), last_restriction_change=None, restrictions=[])
    response = call.request("query-api", "POST", "/v1/builds/resolve", json={
        "projection": "risk", "wall_scope": "eu-m001", "time_pair": {"mode": "latest"}})
    assert (response.status_code, error_code(response)) == (404, "no_live_build")
    assert "eu-m002" not in response.text


@pytest.mark.parametrize("body", [
    {"projection": "risk", "wall_scope": "eu-m001"},
    {"projection": "risk", "wall_scope": "eu-m001", "time_pair": {"mode": "newest"}},
    {"projection": "risk", "wall_scope": "eu-m001", "time_pair": {"mode": "latest", "as_of": "2026-06-30"}},
    {"projection": "risk", "wall_scope": "eu-m001", "time_pair": {"mode": "fixed", "as_of": "2026-06-30"}},
    {"projection": "risk", "wall_scope": "eu-m001", "time_pair": {"mode": "fixed", "as_of": "2026-06-30",
                                                                  "known_at": "2026-07-15 23:59:59"}},
    {"projection": "risk", "wall_scope": ["eu-m001", "eu-m002"], "time_pair": {"mode": "latest"}},
    {"projection": "risk", "wall_scope": "eu-m001", "time_pair": {"mode": "latest"}, "walls": ["M-EU-002"]},
    {"projection": 5, "wall_scope": "eu-m001", "time_pair": {"mode": "latest"}},
    [], "text", None,
])
def test_resolve_refuses_a_body_that_is_not_the_one_of_the_contract(call, parts, body):
    response = call.request("query-api", "POST", "/v1/builds/resolve", json=body)
    assert (response.status_code, error_code(response)) == (422, "validation_failed")
    assert parts[2].transactions == []


# ------------------------------------------------------------------ restrictions (5.4, 5.5)

NOT_QUERY_INSTANCES = [identity for identity in IDENTITIES if identity not in api.QUERY_INSTANCES]


@pytest.mark.parametrize("identity", NOT_QUERY_INSTANCES)
def test_reg_10_the_restriction_list_is_refused_to_everything_but_the_query_api_instances(call, parts, rows,
                                                                                         identity):
    """REG-10: ask-service, catalog-api, llm-gateway, every agent, and every other identity."""
    made = rows(restrictions=[restriction_row()], last_restriction_change=T0)
    for params in (None, {"state": "active"}, {"state": "all"}):
        response = call.request(identity, "GET", "/v1/restrictions", params=params)
        assert (response.status_code, error_code(response)) == (403, "caller_not_allowed")
        assert "ISS-GL-0042" not in response.text and "inside_information" not in response.text
    assert made["restrictions"].calls == [] and parts[2].transactions == []
    assert len(parts[1].of_type("call.refused")) == 3


def test_reg_10_the_names_the_test_plan_lists_are_among_the_refused():
    for identity in ("ask-service", "catalog-api", "llm-gateway", "agent-risk-m001", "agent-research-public",
                     "oversight-service", "projection-builder", "portal", "session-service"):
        assert identity in NOT_QUERY_INSTANCES
    assert set(api.CALLERS["restrictions_read"]) == {"query-api", "steward-query", "systems-query", "xregion-query"}


@pytest.mark.parametrize("identity", api.QUERY_INSTANCES)
def test_reg_11_a_query_api_instance_reads_the_list_with_the_time_of_the_last_change(call, rows, identity):
    made = rows(restrictions=[restriction_row()], last_restriction_change=T0 + datetime.timedelta(minutes=5))
    response = call.request(identity, "GET", "/v1/restrictions")
    assert response.status_code == 200
    assert response.json() == {
        "items": [{"restriction_id": RESTRICTION, "entities": ENTITIES, "reason_code": "inside_information",
                   "added_at": "2026-12-21T08:40:11Z", "added_by": "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d",
                   "add_approved_by": "9f8e7d6c-5b4a-4f3e-9d2c-1b0a9f8e7d6c", "removed_at": None, "removed_by": None,
                   "remove_approved_by": None}],
        "next_cursor": None,
        "last_restriction_change_at": "2026-12-21T08:45:11Z",
    }
    assert made["restrictions"].calls[0][1] == {"with_removed": False}


def test_reg_11_removed_restrictions_are_for_the_compliance_instance_only(call, parts, rows):
    made = rows(restrictions=[], last_restriction_change=None)
    assert call.request("steward-query", "GET", "/v1/restrictions", params={"state": "all"}).status_code == 200
    assert made["restrictions"].calls[0][1] == {"with_removed": True}
    for identity in ("query-api", "systems-query", "xregion-query"):
        response = call.request(identity, "GET", "/v1/restrictions", params={"state": "all"})
        assert (response.status_code, error_code(response)) == (403, "caller_not_allowed")
    refused = parts[1].of_type("call.refused")
    assert [event["fields"]["caller"] for event in refused] == ["query-api", "systems-query", "xregion-query"]
    assert len(made["restrictions"].calls) == 1


ADD = {"entities": ENTITIES, "reason_code": "inside_information"}


def _add(call, token, body=ADD, identity="oversight-service"):
    headers = {} if token is None else {"X-IFP-Approval": token}
    return call.request(identity, "POST", "/v1/restrictions", json=body, headers=headers)


def test_a_restriction_is_added_with_the_approval_of_two_people_and_audited_before_the_commit(call, parts, rows):
    _, audit, database, keys = parts
    made = rows(add_restriction=restriction_row())
    seen = []
    record = audit.event_receipt

    async def event_receipt(event_type, **kw):
        seen.append(database.transactions[-1]["outcome"])  # the state of the transaction when the event is written
        return await record(event_type, **kw)

    audit.event_receipt = event_receipt
    response = _add(call, keys.approval(apr="apr_" + "5" * 32))
    assert response.status_code == 201, response.text
    assert seen == ["open"] and database.transactions == [{"read_only": False, "outcome": "committed"}]
    added = audit.of_type("restriction.added")
    assert len(added) == 1 and response.json()["audit_ref"] == added[0]["event_id"]
    assert added[0]["fields"] == {
        "restriction_id": RESTRICTION, "approval_id": "apr_" + "5" * 32,
        "requested_by": "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d", "approved_by": "9f8e7d6c-5b4a-4f3e-9d2c-1b0a9f8e7d6c",
        "reason_code": "inside_information", "entity_count": 1}
    assert "ISS-GL-0042" not in repr(added[0])  # the event never holds an entity
    kw = made["add_restriction"].calls[0][1]
    assert (kw["approval_id"], kw["requested_by"], kw["approved_by"], kw["entities"]) == (
        "apr_" + "5" * 32, "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d", "9f8e7d6c-5b4a-4f3e-9d2c-1b0a9f8e7d6c", ENTITIES)


def test_reg_13_an_approval_of_one_person_is_refused(call, parts, rows):
    """REG-13: requested_by and approved_by are the same person."""
    made = rows(add_restriction=restriction_row())
    one = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
    response = _add(call, parts[3].approval(requested_by=one, approved_by=one))
    assert (response.status_code, error_code(response)) == (403, "approval_invalid")
    assert made["add_restriction"].calls == [] and parts[2].transactions == []
    assert parts[1].of_type("restriction.added") == []


def test_reg_13_ask_service_cannot_change_the_restriction_list(call, parts, rows):
    """REG-13: a POST by ask-service, even with a good approval, is 403."""
    made = rows(add_restriction=restriction_row(), remove_restriction=restriction_row())
    keys = parts[3]
    response = _add(call, keys.approval(), identity="ask-service")
    assert (response.status_code, error_code(response)) == (403, "caller_not_allowed")
    response = call.request("ask-service", "DELETE", f"/v1/restrictions/{RESTRICTION}", headers={
        "X-IFP-Approval": keys.approval(kind="restriction_remove", target={"restriction_id": RESTRICTION})})
    assert (response.status_code, error_code(response)) == (403, "caller_not_allowed")
    assert made["add_restriction"].calls == [] and made["remove_restriction"].calls == []
    assert parts[2].transactions == []


def _approvals(keys):
    now = int(time.time())
    other = [{"class": "ifp:Issuer", "id": "ISS-GL-0043"}]
    return {
        "no header": None,
        "empty": "",
        "not a token": "approved",
        "signed with another key": keys.approval(key=Ed25519PrivateKey.generate()),
        "signed with a service's assertion key": keys.approval(key=keys.assertion_keys["oversight-service"]),
        "a session token type": keys.approval(typ="ifp-session+jwt"),
        "expired": keys.approval(iat=now - 300, exp=now - 180),
        "not valid yet": keys.approval(iat=now + 300, exp=now + 400),
        "lives too long": keys.approval(iat=now, exp=now + 3600),
        "for another service": keys.approval(aud="audit-service"),
        "of the other cell": keys.approval(cell="us"),
        "one person": keys.approval(approved_by="0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"),
        "no approver": keys.approval(approved_by=...),
        "approver is empty": keys.approval(approved_by=""),
        "another kind": keys.approval(kind="restriction_remove", target={"restriction_id": RESTRICTION}),
        "a kind that has no token": keys.approval(kind="break_glass"),
        "other entities": keys.approval(target={"entities": other}),
        "more entities than asked": keys.approval(target={"entities": ENTITIES + other}),
        "no entities": keys.approval(target={"entities": []}),
        "target with an extra field": keys.approval(target={"entities": ENTITIES, "all": True}),
        "another reason": keys.approval(reason_code="correction"),
        "an unknown reason": keys.approval(reason_code="because"),
        "an id that is no approval id": keys.approval(apr="apr_1"),
        "jti is not the approval id": keys.approval(jti="apr_" + "7" * 32),
        "an extra claim": keys.approval(admin=True),
    }


APPROVAL_CASES = [
    "no header", "empty", "not a token", "signed with another key", "signed with a service's assertion key",
    "a session token type", "expired", "not valid yet", "lives too long", "for another service", "of the other cell",
    "one person", "no approver", "approver is empty", "another kind", "a kind that has no token", "other entities",
    "more entities than asked", "no entities", "target with an extra field", "another reason", "an unknown reason",
    "an id that is no approval id", "jti is not the approval id", "an extra claim",
]


@pytest.mark.parametrize("name", APPROVAL_CASES)
def test_a_restriction_is_not_added_with_an_approval_that_is_not_for_exactly_this_change(call, parts, rows, name):
    """5.5: signature, type, cell, audience, expiry, two people, kind, target, reason."""
    made = rows(add_restriction=restriction_row())
    _, audit, database, keys = parts
    response = _add(call, _approvals(keys)[name])
    assert (response.status_code, error_code(response)) == (403, "approval_invalid"), name
    assert made["add_restriction"].calls == [] and database.transactions == []
    assert audit.of_type("restriction.added") == []


def test_every_named_approval_case_is_tested(keys):
    assert set(APPROVAL_CASES) == set(_approvals(keys))


def test_two_approval_headers_are_refused(call, parts, rows):
    made = rows(add_restriction=restriction_row())
    keys = parts[3]
    response = call.client.post("/v1/restrictions", json=ADD, headers=[
        ("X-IFP-Assertion", keys.assertion("oversight-service", "POST", "/v1/restrictions")),
        ("X-IFP-Approval", keys.approval()), ("X-IFP-Approval", keys.approval()),
    ])
    assert (response.status_code, error_code(response)) == (403, "approval_invalid")
    assert made["add_restriction"].calls == []


def test_a_restriction_is_removed_only_with_an_approval_for_exactly_that_restriction(call, parts, rows):
    _, audit, database, keys = parts
    made = rows(remove_restriction=restriction_row(removed_at=T0, removed_by="0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d",
                                                   remove_approved_by="9f8e7d6c-5b4a-4f3e-9d2c-1b0a9f8e7d6c"))
    path = f"/v1/restrictions/{RESTRICTION}"
    other = "rst_" + "f" * 32
    for token in (keys.approval(kind="restriction_remove", target={"restriction_id": other}),
                  keys.approval(kind="restriction_remove", target={"restriction_id": RESTRICTION, "also": other}),
                  keys.approval(kind="restriction_remove", target={"entities": ENTITIES}),
                  keys.approval(kind="restriction_add", target={"restriction_id": RESTRICTION}),
                  keys.approval()):
        response = call.request("oversight-service", "DELETE", path, headers={"X-IFP-Approval": token})
        assert (response.status_code, error_code(response)) == (403, "approval_invalid")
    assert made["remove_restriction"].calls == [] and database.transactions == []
    good = keys.approval(kind="restriction_remove", target={"restriction_id": RESTRICTION})
    response = call.request("oversight-service", "DELETE", path, headers={"X-IFP-Approval": good})
    assert response.status_code == 200, response.text
    removed = audit.of_type("restriction.removed")
    assert len(removed) == 1 and response.json()["audit_ref"] == removed[0]["event_id"]
    assert response.json()["removed_at"] == "2026-12-21T08:40:11Z"


@pytest.mark.parametrize("body", [
    {"entities": [], "reason_code": "inside_information"},
    {"entities": ENTITIES},
    {"entities": ENTITIES, "reason_code": "because"},
    {"entities": [{"class": "Issuer", "id": "ISS-GL-0042"}], "reason_code": "inside_information"},
    {"entities": [{"class": "ifp:Issuer"}], "reason_code": "inside_information"},
    {"entities": [{"class": "ifp:Issuer", "id": "ISS-GL-0042", "name": "x"}], "reason_code": "inside_information"},
    {"entities": [{"class": "ifp:Issuer", "id": ""}], "reason_code": "inside_information"},
    {"entities": [{"class": "ifp:Issuer", "id": 42}], "reason_code": "inside_information"},
    {"entities": [{"class_": "ifp:Issuer", "id": "ISS-GL-0042"}], "reason_code": "inside_information"},
    {"entities": [{"class": "ifp:Issuer", "id": f"ISS-GL-{n:04d}"} for n in range(51)],
     "reason_code": "inside_information"},
    {"entities": ENTITIES, "reason_code": "inside_information", "walls": []},
    {"entities": "ifp:Issuer/ISS-GL-0042", "reason_code": "inside_information"},
])
def test_a_restriction_body_that_is_not_the_one_of_the_contract_is_refused(call, parts, rows, body):
    made = rows(add_restriction=restriction_row())
    response = _add(call, parts[3].approval(), body=body)
    assert response.status_code in (403, 422) and error_code(response) in ("validation_failed", "approval_invalid")
    assert made["add_restriction"].calls == []


# ------------------------------------------------------------------ write or refuse (section 6)


def _manifest(**changes) -> dict:
    document = {
        "build_id": BUILD, "projection": "risk", "wall_scope": "eu-m001", "walls": ["M-EU-001"], "region": "EU",
        "kind": "standing",
        "time_pair": {"mode": "latest", "as_of": "2026-12-21", "known_at": "2026-12-21T08:40:11Z"},
        "data_cutoff": "2026-12-21T08:40:11Z", "sources_left_out": [], "synthetic": True, "resident": True,
        "row_counts": {"n_holding": 80, "e_holds_instrument": 80, "chunk": 212},
        "items_outside_view": 117, "publish_tests": {"mode": "full", "passed": 14, "failed": 0},
        "built_at": "2026-12-21T08:40:58Z",
    }
    document.update(changes)
    return document


@pytest.fixture
def at_0841():
    from ifp_common import clock

    clock.freeze(datetime.datetime(2026, 12, 21, 8, 41, 31, tzinfo=UTC))
    yield
    clock.unfreeze()


def _publish(call, document, sha=None, **more):
    body = {"manifest": document, "manifest_sha256": sha or manifest_sha256(document), **more}
    return call.request("projection-builder", "POST", f"/v1/builds/{BUILD}/publish", json=body)


def test_a_switch_is_audited_before_the_commit(call, parts, rows, at_0841):
    _, audit, database, _ = parts
    testing = build_row(status="testing", manifest_sha256=None, published_at=None, live_at=None)
    rows(lock_build_for_publish=testing, switch=(build_row(), {"build_id": "b_" + "1" * 32, "slot_no": 2}))
    response = _publish(call, _manifest())
    assert response.status_code == 200, response.text
    switched = audit.of_type("build.switched")
    assert len(switched) == 1 and response.json()["audit_ref"] == switched[0]["event_id"]
    assert switched[0]["ids"] == {"build_id": BUILD, "wall_scope": "eu-m001"}
    # membership_count from branch 44 (drawing 07): null for a build without a Neo4j slot
    assert switched[0]["fields"] == {"projection": "risk", "kind": "standing", "time_mode": "latest", "slot_no": 3,
                                     "membership_count": None, "previous_build_id": "b_" + "1" * 32,
                                     "rollback": False}
    assert response.json()["replaced"] == {"build_id": "b_" + "1" * 32, "slot_no": 2}
    assert database.transactions == [{"read_only": False, "outcome": "committed"}]


def test_reg_03_a_publish_whose_manifest_is_of_another_wall_set_never_reaches_the_switch(call, parts, rows, at_0841):
    """REG-03 (L1 part): no switch, no event, the transaction is rolled back."""
    _, audit, database, _ = parts
    testing = build_row(status="testing", manifest_sha256=None, published_at=None, live_at=None)
    for document, sha in ((_manifest(walls=["M-EU-001", "M-EU-002"]), None), (_manifest(wall_scope="eu-m002"), None),
                          (_manifest(walls=[]), None), (_manifest(), "0" * 64),
                          (_manifest(publish_tests={"mode": "full", "passed": 13, "failed": 1}), None)):
        made = rows(lock_build_for_publish=testing, switch=(build_row(), None))
        response = _publish(call, document, sha)
        assert (response.status_code, error_code(response)) == (422, "manifest_mismatch")
        assert made["switch"].calls == []
    assert audit.events == [] and {record["outcome"] for record in database.transactions} == {"rolled_back"}


def test_a_build_that_did_not_reach_its_tests_is_not_switched(call, parts, rows, at_0841):
    """The switch needs the report "tests passed": a build that is not `testing` is refused
    by the state check before the manifest is even read."""
    made = rows(lock_build_for_publish=IfpError(409, "build_state_conflict", "x"), switch=(build_row(), None))
    response = _publish(call, _manifest())
    assert (response.status_code, error_code(response)) == (409, "build_state_conflict")
    assert made["switch"].calls == [] and parts[1].events == []


def test_reg_07_a_build_above_the_row_cap_is_not_switched_and_the_cap_is_named(call, parts, rows, at_0841):
    """REG-07, the row cap: caps.build_row_cap of the policy data (50000). The builder decides
    it first; the registry refuses to make a build live whose manifest counts more."""
    _, audit, database, _ = parts
    assert parts[0].policy.build_row_cap == 50000
    testing = build_row(status="testing", manifest_sha256=None, published_at=None, live_at=None)
    made = rows(lock_build_for_publish=testing, switch=(build_row(), None))
    above = _publish(call, _manifest(row_counts={"n_holding": 30000, "e_holds_instrument": 20000, "chunk": 1}))
    assert (above.status_code, error_code(above)) == (422, "row_cap_exceeded")
    assert "caps.build_row_cap" in above.json()["error"]["message"]
    assert made["switch"].calls == [] and audit.events == []
    assert database.transactions == [{"read_only": False, "outcome": "rolled_back"}]
    at_the_cap = _publish(call, _manifest(row_counts={"n_holding": 30000, "e_holds_instrument": 20000}))
    assert at_the_cap.status_code == 200, at_the_cap.text
    assert len(made["switch"].calls) == 1 and len(audit.of_type("build.switched")) == 1


# ------------------------------------------------------------------ the same change, the same event


def _keys(audit, event_type):
    return [event["idempotency_key"] for event in audit.of_type(event_type)]


def test_a_switch_that_is_repeated_after_a_lost_audit_answer_stores_one_event(call, parts, rows, at_0841):
    """audit-service stored the event but its answer came too late: 503, the switch is rolled
    back. The builder repeats the publish: the same idempotency key goes out, audit-service
    answers with the event it has, and the trail holds one build.switched for one switch."""
    _, audit, database, _ = parts
    testing = build_row(status="testing", manifest_sha256=None, published_at=None, live_at=None)
    rows(lock_build_for_publish=testing, switch=(build_row(), {"build_id": "b_" + "1" * 32, "slot_no": 2}))
    audit.lose_answer = True
    lost = _publish(call, _manifest())
    assert (lost.status_code, error_code(lost)) == (503, "audit_unavailable")
    assert database.transactions == [{"read_only": False, "outcome": "rolled_back"}]
    audit.lose_answer = False
    again = _publish(call, _manifest())
    assert again.status_code == 200, again.text
    switched = audit.of_type("build.switched")
    assert len(switched) == 1 and again.json()["audit_ref"] == switched[0]["event_id"]
    assert database.transactions[-1] == {"read_only": False, "outcome": "committed"}


def test_the_key_of_a_switch_event_tells_one_switch_from_another(call, parts, rows, at_0841):
    """Equal for the same switch tried twice; different when the build was given a slot anew
    (a second rollback of the same build), when it replaces another build, and for a rollback."""
    _, audit, _, _ = parts
    testing = build_row(status="testing", manifest_sha256=None, published_at=None, live_at=None)
    old = {"build_id": "b_" + "1" * 32, "slot_no": 2}
    cases = [
        (testing, old, {}),
        (testing, old, {}),                                                  # the same switch again
        (dict(testing, slot_generation=19), old, {}),                        # reserved anew
        (testing, {"build_id": "b_" + "2" * 32, "slot_no": 2}, {}),          # replaces another build
        (build_row(status="previous", manifest_sha256=manifest_sha256(_manifest())), old, {"rollback": True}),
    ]
    for locked, replaced, more in cases:
        audit._first.clear()  # every call is stored, so that every key can be read
        rows(lock_build_for_publish=locked, switch=(build_row(), replaced))
        assert _publish(call, _manifest(), **more).status_code == 200
    keys = _keys(audit, "build.switched")
    assert len(keys) == 5 and all(len(key) == 32 and int(key, 16) >= 0 for key in keys)
    assert keys[0] == keys[1] and len(set(keys)) == 4


def test_a_restriction_change_and_a_standing_request_send_the_same_key_when_repeated(call, parts, rows):
    """Each of the three is tried while audit-service stores the event and its answer is lost
    (503, rolled back), and then again: the repeat is answered with the event of the first
    try. Three changes, three events."""
    _, audit, database, keys = parts
    rows(add_restriction=restriction_row(), remove_restriction=restriction_row(),
         queue_request=(request_row(), False))
    token = keys.approval(apr="apr_" + "5" * 32)
    remove = {"X-IFP-Approval": keys.approval(kind="restriction_remove", target={"restriction_id": RESTRICTION},
                                              apr="apr_" + "6" * 32)}

    def three_changes():
        return [_add(call, token),
                call.request("oversight-service", "DELETE", f"/v1/restrictions/{RESTRICTION}", headers=remove),
                call.request("first-builds", "POST", "/v1/build-requests", json=STANDING)]

    audit.lose_answer = True
    assert [answer.status_code for answer in three_changes()] == [503, 503, 503]
    assert {record["outcome"] for record in database.transactions} == {"rolled_back"}
    stored = {event["event_type"]: event["event_id"] for event in audit.events}
    assert sorted(stored) == ["build.requested", "restriction.added", "restriction.removed"]
    audit.lose_answer = False
    added, removed, queued = three_changes()
    assert [added.status_code, removed.status_code, queued.status_code] == [201, 200, 201]
    assert len(audit.events) == 3  # nothing was stored a second time
    assert added.json()["audit_ref"] == stored["restriction.added"]
    assert removed.json()["audit_ref"] == stored["restriction.removed"]
    assert queued.json()["audit_ref"] == stored["build.requested"]
    # another approval is another change: another key, another event
    assert _add(call, keys.approval(apr="apr_" + "7" * 32)).status_code == 201
    assert len(set(_keys(audit, "restriction.added"))) == 2


def test_an_id_derived_from_a_change_is_the_same_for_the_same_change_and_looks_like_any_id():
    from ifp_common import ids

    first = repo.derived_id("rst", "restriction", "apr_" + "5" * 32)
    assert first == repo.derived_id("rst", "restriction", "apr_" + "5" * 32) and ids.is_id(first, "rst")
    assert first != repo.derived_id("rst", "restriction", "apr_" + "6" * 32)
    requests = {repo.derived_id("req", "build_request", projection, scope, "standing", str(n))
                for projection in ("risk", "client") for scope in ("eu-m001", "eu-m002") for n in range(3)}
    assert len(requests) == 12 and all(ids.is_id(request, "req") for request in requests)
    # the parts are kept apart: ("ab", "c") is not ("a", "bc")
    assert repo.derived_id("req", "ab", "c") != repo.derived_id("req", "a", "bc")


def _audited_changes(keys):
    remove = keys.approval(kind="restriction_remove", target={"restriction_id": RESTRICTION})
    return {
        "restriction.added": ("oversight-service", "POST", "/v1/restrictions", ADD, {"X-IFP-Approval": keys.approval()}),
        "restriction.removed": ("oversight-service", "DELETE", f"/v1/restrictions/{RESTRICTION}", None,
                                {"X-IFP-Approval": remove}),
        "build.requested": ("first-builds", "POST", "/v1/build-requests", STANDING, None),
        "build.switched": ("projection-builder", "POST", f"/v1/builds/{BUILD}/publish",
                           {"manifest": _manifest(), "manifest_sha256": manifest_sha256(_manifest())}, None),
    }


@pytest.mark.parametrize("event_type", ["restriction.added", "restriction.removed", "build.requested",
                                        "build.switched"])
def test_when_the_audit_event_cannot_be_written_the_change_is_rolled_back(call, parts, rows, event_type):
    """Section 6: "write or refuse". The answer is 503 audit_unavailable and the transaction
    that held the change is rolled back, never committed."""
    from ifp_common import clock

    _, audit, database, keys = parts
    if event_type == "build.switched":
        clock.freeze(datetime.datetime(2026, 12, 21, 8, 41, 31, tzinfo=UTC))  # the time of the manifest
    rows(add_restriction=restriction_row(), remove_restriction=restriction_row(),
         queue_request=(request_row(), False),
         lock_build_for_publish=build_row(status="testing", manifest_sha256=None, published_at=None, live_at=None),
         switch=(build_row(), None))
    identity, method, path, body, headers = _audited_changes(keys)[event_type]
    audit.fail = True
    response = call.request(identity, method, path, json=body, headers=headers)
    assert (response.status_code, error_code(response)) == (503, "audit_unavailable"), response.text
    assert database.transactions == [{"read_only": False, "outcome": "rolled_back"}]
    # ... and with the audit service back, the same change is made, with exactly one event
    audit.fail = False
    identity, method, path, body, headers = _audited_changes(keys)[event_type]
    response = call.request(identity, method, path, json=body, headers=headers)
    assert response.status_code in (200, 201), response.text
    assert database.transactions[-1] == {"read_only": False, "outcome": "committed"}
    assert [event["event_type"] for event in audit.events] == [event_type]
    assert response.json()["audit_ref"] == audit.events[0]["event_id"]


# ------------------------------------------------------------------ build requests (5.6)

REQUESTED = {"projection": "risk", "wall_scope": "eu-m001", "kind": "requested", "time_mode": "fixed",
             "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z",
             "requested_by": "person:0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"}


def test_a_standing_request_is_audited_and_an_existing_one_is_not(call, parts, rows):
    _, audit, _, _ = parts
    rows(queue_request=(request_row(), False))
    response = call.request("first-builds", "POST", "/v1/build-requests", json=STANDING)
    assert response.status_code == 201 and response.json()["existing"] is False
    asked = audit.of_type("build.requested")
    assert len(asked) == 1 and response.json()["audit_ref"] == asked[0]["event_id"]
    assert asked[0]["ids"] == {"actor": "service:first-builds", "wall_scope": "eu-m001"}
    rows(queue_request=(request_row(), True))
    response = call.request("first-builds", "POST", "/v1/build-requests", json=STANDING)
    assert response.status_code == 200 and response.json()["existing"] is True
    assert response.json()["audit_ref"] is None and len(audit.of_type("build.requested")) == 1


def test_a_requested_build_is_not_audited_here(call, parts, rows):
    """A person's request is audited by query-api, which knows the session."""
    made = rows(queue_request=(request_row(kind="requested", time_mode="fixed", reason="question",
                                           requested_by=REQUESTED["requested_by"]), False))
    response = call.request("query-api", "POST", "/v1/build-requests", json=REQUESTED)
    assert response.status_code == 201 and response.json()["audit_ref"] is None
    assert parts[1].events == []
    kw = made["queue_request"].calls[0][1]
    assert (kw["reason"], kw["cap_per_day"], kw["wall_scope"]) == ("question", 3, "eu-m001")


def test_each_caller_queues_only_its_kind_of_build(call, parts, rows):
    made = rows(queue_request=(request_row(), False))
    wrong = [("query-api", dict(STANDING, requested_by="service:query-api")), ("first-builds", REQUESTED),
             ("projection-builder", REQUESTED)]
    for identity, body in wrong:
        response = call.request(identity, "POST", "/v1/build-requests", json=body)
        assert (response.status_code, error_code(response)) == (403, "caller_not_allowed"), identity
    assert made["queue_request"].calls == [] and len(parts[1].of_type("call.refused")) == 3


@pytest.mark.parametrize("identity,body", [
    ("first-builds", dict(STANDING, wall_scope="eu-all")),                      # no build for the all-walls scope
    ("first-builds", dict(STANDING, wall_scope="us-m001")),
    ("first-builds", dict(STANDING, projection="payroll")),
    ("first-builds", dict(STANDING, requested_by="service:projection-builder")),  # in another service's name
    ("first-builds", dict(STANDING, requested_by="person:0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d")),
    ("first-builds", dict(STANDING, reason="question")),
    ("first-builds", dict(STANDING, time_mode="fixed", as_of="2026-06-30", known_at="2026-07-15T23:59:59Z")),
    ("first-builds", dict(STANDING, only_if_no_live_build="true")),
    ("first-builds", dict(STANDING, rebuild_if_older_than_seconds=0)),
    ("first-builds", dict(STANDING, rebuild_if_older_than_seconds="900")),
    ("first-builds", dict(STANDING, walls=["M-EU-001", "M-EU-002"])),
    ("first-builds", {name: value for name, value in STANDING.items() if name != "reason"}),
    ("query-api", dict(REQUESTED, time_mode="latest")),
    ("query-api", dict(REQUESTED, as_of="2026-06-31")),
    ("query-api", dict(REQUESTED, known_at="2026-07-15T23:59:59+00:00")),
    ("query-api", dict(REQUESTED, requested_by="service:query-api")),
    ("query-api", dict(REQUESTED, requested_by="person:")),
    ("query-api", dict(REQUESTED, reason="manual")),
    ("query-api", dict(REQUESTED, only_if_no_live_build=True)),
    ("query-api", dict(REQUESTED, wall_scope="eu-all")),
    ("query-api", {name: value for name, value in REQUESTED.items() if name != "known_at"}),
])
def test_a_build_request_that_is_not_one_of_the_two_kinds_is_refused(call, parts, rows, identity, body):
    made = rows(queue_request=(request_row(), False))
    response = call.request(identity, "POST", "/v1/build-requests", json=body)
    assert (response.status_code, error_code(response)) == (422, "validation_failed"), response.text
    assert made["queue_request"].calls == [] and parts[2].transactions == [] and parts[1].events == []


# ------------------------------------------------------------------ the builder steps


def test_a_claim_on_an_empty_queue_is_204(call, rows):
    rows(claim=None)
    for body in ({}, None):
        response = call.request("projection-builder", "POST", "/v1/build-requests/claim", json=body)
        assert response.status_code == 204 and response.content == b""


def test_a_claim_answer_is_the_one_of_the_contract(call, rows):
    rows(claim={"request": request_row(status="claimed", build_id=BUILD, build_status="building"), "build_id": BUILD,
                "walls": ["M-EU-001"], "region": "EU", "state": {"free_slots": 9, "requested_today": 0},
                "resumed": False})
    response = call.request("projection-builder", "POST", "/v1/build-requests/claim", json={})
    assert response.status_code == 200
    assert response.json() == {
        "request": {"request_id": REQUEST, "projection": "risk", "wall_scope": "eu-m001", "kind": "standing",
                    "time_mode": "latest", "as_of": None, "known_at": None, "requested_by": "service:first-builds",
                    "reason": "first_start", "requested_at": "2026-12-21T08:40:11Z"},
        "build_id": BUILD, "walls": ["M-EU-001"], "region": "EU",
        "state": {"free_slots": 9, "requested_today": 0}, "resumed": False,
    }


@pytest.mark.parametrize("path", [
    "/v1/builds/b_1/reserve-slot", "/v1/builds/" + "b_" + "G" * 32 + "/retire", "/v1/builds/1%20OR%201=1/expire",
    "/v1/slots/0/release", "/v1/slots/100/release", "/v1/slots/-1/release", "/v1/slots/one/release",
    "/v1/slots/01/release",
])
def test_an_id_that_cannot_be_one_is_not_found_without_a_look_at_the_database(call, parts, path):
    response = call.request("projection-builder", "POST", path, json={})
    assert (response.status_code, error_code(response)) == (404, "not_found")
    assert all(record["outcome"] == "rolled_back" for record in parts[2].transactions)


@pytest.mark.parametrize("path,body", [
    (f"/v1/builds/{BUILD}/reserve-slot", {"slot_no": 4}),
    (f"/v1/builds/{BUILD}/retire", {"force": True}),
    (f"/v1/builds/{BUILD}/expire", []),
    (f"/v1/builds/{BUILD}/fail", {"failure_code": "tests_failed"}),
    (f"/v1/builds/{BUILD}/fail", {"failure_code": "Tests Failed!", "step": "test"}),
    (f"/v1/builds/{BUILD}/fail", {"failure_code": "tests_failed", "step": "deploy"}),
    (f"/v1/builds/{BUILD}/publish", {"manifest": {}, "manifest_sha256": "abc"}),
    (f"/v1/builds/{BUILD}/publish", {"manifest": [], "manifest_sha256": "0" * 64}),
    (f"/v1/builds/{BUILD}/publish", {"manifest": {}, "manifest_sha256": "0" * 64, "rollback": "yes"}),
    (f"/v1/builds/{BUILD}/publish", {"manifest": {}, "manifest_sha256": "0" * 64, "force": True}),
    (f"/v1/build-requests/{REQUEST}/refuse", {}),
    (f"/v1/build-requests/{REQUEST}/refuse", {"refusal_code": "No!"}),
    ("/v1/build-requests/claim", {"request_id": REQUEST}),
    ("/v1/slots/3/release", {"generation": 4}),
])
def test_a_builder_step_with_a_body_the_contract_does_not_name_is_refused(call, parts, path, body):
    response = call.request("projection-builder", "POST", path, json=body)
    assert (response.status_code, error_code(response)) == (422, "validation_failed"), response.text
    assert parts[2].transactions == []


def test_lists_are_cut_at_the_limit_and_give_a_cursor(call, rows):
    many = [build_row(build_id=f"b_{n:032x}", created_at=T0 - datetime.timedelta(seconds=n)) for n in range(3)]
    made = rows(list_builds=many)
    response = call.request("projection-builder", "GET", "/v1/builds", params={"limit": "2"})
    body = response.json()
    assert [item["build_id"] for item in body["items"]] == [many[0]["build_id"], many[1]["build_id"]]
    assert made["list_builds"].calls[0][1]["limit"] == 2 and made["list_builds"].calls[0][1]["after"] is None
    made = rows(list_builds=many[2:])
    response = call.request("projection-builder", "GET", "/v1/builds",
                            params={"limit": "2", "cursor": body["next_cursor"]})
    assert response.json()["next_cursor"] is None and len(response.json()["items"]) == 1
    assert made["list_builds"].calls[0][1]["after"] == (many[1]["created_at"], many[1]["build_id"])


def test_an_error_never_shows_what_went_wrong_inside(parts, rows):
    from fastapi.testclient import TestClient
    from ifp_common.keys import KeySet

    runtime, _, _, keys = parts
    rows(live_builds=RuntimeError("relation reg.build does not exist at 10.1.2.3"))
    app = api.create_registry_app(runtime, keyset=KeySet.load(keys.folder, cell="eu"), start_release_task=False)
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/v1/live-builds", params={"wall_scope": "eu-m001"}, headers={
            "X-IFP-Assertion": keys.assertion("ask-service", "GET", "/v1/live-builds")})
    assert response.status_code == 500
    assert error_code(response) == "internal_error"
    assert "reg.build" not in response.text and "10.1.2.3" not in response.text
