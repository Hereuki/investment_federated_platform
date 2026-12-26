"""steward-query (QUERY_API_MODE=steward; branch 31): QRY-24, the contract's cases 28 and 31, and the
read-only check of a steward query (api/query-api.md, section 8).

The instance is built from its parts (app.steward) with the stand-ins of conftest.py (session
state, audit) and three of its own, each as strict as the real service where it matters here:
the steward Ontop endpoints (assertion addressed to ontop-steward or ontop-steward-allwalls,
caller steward-query, session token with that audience, kind steward, and for the all-walls
endpoint the checks of tokens.md 3.3, line 10), and the registry's restriction list. The
policy engine is the real one.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from types import SimpleNamespace

import httpx
import pytest

from conftest import (ENV_OF_MODE, FakeAudit, FakeSessionService, KeyVolume, Tokens, _clear_env, _fresh_app_modules,
                      _private_pem, new_id)
from ifp_common import clock
from ifp_common.assertion import ReplayCache, verify_assertion
from ifp_common.envelope import verify_envelope
from ifp_common.session import verify_session_token

ID = "https://ifp.example/id/"
PUBLIC_ROWS = [
    {"f": {"type": "uri", "value": f"{ID}fund/FND-GL-0001"}, "n": {"type": "literal", "value": "Aurora Global Equity Fund"}},
    {"f": {"type": "uri", "value": f"{ID}issuer/ISS-GL-0042"}, "n": {"type": "literal", "value": "Halcyon Robotics"}},
]
WALLED_ROWS = PUBLIC_ROWS + [
    {"f": {"type": "uri", "value": f"{ID}portfolio/PRT-EU-M002"},
     "n": {"type": "literal", "value": "WALLMARK-MEU002-portfolio"}},
]
QUERY = "PREFIX ifp: <https://ifp.example/ontology#> SELECT ?f ?n WHERE { ?f a ifp:Fund ; ifp:name ?n } LIMIT 10"


class FakeOntopSteward:
    """POST /v1/sparql of ontop-steward-eu and ontop-steward-allwalls-eu (api/ontop-supervisor.md, 6.1)."""

    def __init__(self, keys: KeyVolume):
        self.keys = keys
        self.replay = ReplayCache()
        self.queries: list[tuple[str, str]] = []
        self.answer: tuple[int, str] | None = None
        self.down = False
        self.ask = True

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("the steward endpoint is stopped")
        identity = {"ontop-steward-eu": "ontop-steward",
                    "ontop-steward-allwalls-eu": "ontop-steward-allwalls"}[request.url.host]
        caller = verify_assertion(request.headers.get("X-IFP-Assertion"), request.method, request.url.path,
                                  self.keys.keyset(), audience=identity, cell="eu", replay=self.replay)
        assert caller.identity == "steward-query"
        token = request.headers["Authorization"].split(" ", 1)[1]
        claims = verify_session_token(token, identity, self.keys.keyset(), caller, cell="eu")
        body = json.loads(request.content)
        assert set(body) == {"query", "timeout_seconds"}  # never a build id in the steward modes
        if claims.kind != "steward" or claims.flags.get("steward") is not True:
            return error(403, "steward_session_required")
        if identity == "ontop-steward-allwalls" and not (
                claims.all_walls and claims.flags.get("all_walls_basis") and claims.flags["all_walls_exp"] > time.time()):
            return error(403, "all_walls_not_approved")
        if self.answer is not None:
            return error(*self.answer)
        self.queries.append((identity, body["query"]))
        if body["query"].lstrip().upper().startswith("ASK") or " ASK " in body["query"].upper():
            return httpx.Response(200, json={"head": {}, "boolean": self.ask})
        rows = WALLED_ROWS if identity == "ontop-steward-allwalls" else PUBLIC_ROWS
        return httpx.Response(200, json={"head": {"vars": ["f", "n"]}, "results": {"bindings": rows}})


class FakeStewardRegistry:
    """GET /v1/restrictions of registry-api (5.4), as steward-query may call it (state active or all)."""

    def __init__(self, keys: KeyVolume):
        self.keys = keys
        self.replay = ReplayCache()
        self.items: list[dict] = []
        self.down = False
        self.calls: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("registry-api is stopped")
        caller = verify_assertion(request.headers.get("X-IFP-Assertion"), request.method, request.url.path,
                                  self.keys.keyset(), audience="registry-api", cell="eu", replay=self.replay)
        assert caller.identity == "steward-query" and request.url.path == "/v1/restrictions"
        state = request.url.params.get("state")
        self.calls.append(state)
        items = [item for item in self.items if state == "all" or item["removed_at"] is None]
        return httpx.Response(200, json={"items": items, "next_cursor": None,
                                         "last_restriction_change_at": "2026-12-21T10:05:49Z" if self.items else None})


def error(status: int, code: str) -> httpx.Response:
    return httpx.Response(status, json={"error": {"code": code, "message": "x", "audit_ref": None}})


def restriction(removed: bool = False) -> dict:
    return {"restriction_id": new_id("rst"),
            "entities": [{"class": "ifp:Issuer", "id": "ISS-GL-0042"}, {"class": "ifp:Instrument", "id": "INS-GL-0042"}],
            "reason_code": "inside_information", "added_at": "2026-12-21T10:05:49Z", "added_by": "a",
            "add_approved_by": "b", "removed_at": "2026-12-21T11:00:00Z" if removed else None,
            "removed_by": "c" if removed else None, "remove_approved_by": "d" if removed else None}


def _overwrite(path: str, data: bytes) -> None:
    os.chmod(path, 0o600)
    with open(path, "wb") as handle:
        handle.write(data)
    os.chmod(path, 0o400)


class Steward:
    def __init__(self, client, rt, keys, audit, sessions, ontop, registry):
        self.client, self.rt, self.keys, self.audit = client, rt, keys, audit
        self.sessions, self.ontop, self.registry = sessions, ontop, registry
        self.tokens = Tokens(keys)

    def session(self, *, roles=("data-steward",), all_walls=False, basis=None, approval_id=None, exp_in=1800,
                **changes) -> tuple[str, dict]:
        officer = "compliance-officer" in roles
        scope = "eu-all" if all_walls else "eu-public"
        aud = ["steward-query", "ontop-steward", "catalog-api", "audit-service"] + (
            ["ontop-steward-allwalls"] if all_walls else [])
        now = int(time.time())
        flags = {"steward": True, "oversight": officer, "aggregate_only": False, "all_walls_basis": basis,
                 "approval_id": approval_id, "all_walls_exp": now + exp_in if all_walls else None}
        sid = new_id("ses")
        claims = {
            "iss": "session-service", "cell": "eu", "region": "EU", "aud": aud, "sid": sid, "jti": sid,
            "kind": "steward", "sub": "person:" + str(uuid.uuid4()), "sub_type": "person", "roles": list(roles),
            "agent": None, "projection": None, "contract": "steward", "holder": None, "wall_scope": scope,
            "walls": [], "all_walls": all_walls, "purpose": "compliance_oversight" if officer else "stewardship",
            "run": None, "cnv": None, "trn": None, "qh": None, "tp": {"mode": "latest"}, "flags": flags,
            "pdi": str(uuid.uuid4()), "iat": now, "nbf": now, "exp": min(now + 600, flags["all_walls_exp"] or now + 600),
        }
        claims.update(changes)
        return self.tokens.sign(claims), claims

    def call(self, method, path, *, json=None, token=None, identity="oversight-service", content=None):
        headers = {}
        if identity is not None:
            headers["X-IFP-Assertion"] = self.keys.assertion(identity, method, path.split("?")[0],
                                                             audience="steward-query")
        if token is not None:
            headers["Authorization"] = "Bearer " + token
        if content is not None:
            headers["Content-Type"] = "application/json"
            return self.client.request(method, path, content=content, headers=headers)
        return self.client.request(method, path, json=json, headers=headers)

    def sparql(self, body=None, token=None, **kw):
        if token is None:
            token, _ = self.session()
        return self.call("POST", "/v1/steward/sparql", json=body or {"query": QUERY, "all_walls": False}, token=token,
                         **kw)


@pytest.fixture
def steward(monkeypatch, tmp_path, real_opa):
    from fastapi.testclient import TestClient

    import ifp_common.logging as ifp_logging
    from ifp_common.http import ServiceClient

    _clear_env(monkeypatch)
    for name, value in ENV_OF_MODE["steward"].items():
        monkeypatch.setenv(name, value)
    # The SPARQL route on the Ontop steward endpoints (until branch 54): since branch 53 the
    # topology sets STEWARD_ENGINE=neo4j, so this world sets ontop to keep testing that route.
    monkeypatch.setenv("STEWARD_ENGINE", "ontop")
    monkeypatch.setenv("STEWARD_ONTOP_URL", "http://ontop-steward-eu:8000")
    monkeypatch.setenv("STEWARD_ALLWALLS_ONTOP_URL", "http://ontop-steward-allwalls-eu:8000")
    monkeypatch.setenv("IFP_KEYS_DIR", str(tmp_path / "keys"))
    monkeypatch.setattr(ifp_logging, "_threshold", None)
    keys = KeyVolume(str(tmp_path / "keys"))
    _overwrite(os.path.join(keys.folder, "own", "assertion.key"), _private_pem(keys.assertion_keys["steward-query"]))
    _overwrite(os.path.join(keys.folder, "own", "envelope.key"), _private_pem(keys.envelope_keys["steward-query"]))
    _fresh_app_modules()
    from app import clients
    from app.config import load_settings
    from app.steward import build_steward_runtime, create_steward_app

    settings = load_settings()
    rt = build_steward_runtime(settings)
    audit, sessions, ontop, registry = FakeAudit(), FakeSessionService(), FakeOntopSteward(keys), FakeStewardRegistry(keys)
    rt.audit = audit
    rt.session_client = ServiceClient("session-service", settings.session_url,
                                      transport=httpx.MockTransport(sessions.handler))
    rt.registry = ServiceClient("registry-api", settings.registry_url, transport=httpx.MockTransport(registry.handler))
    rt.policy = clients.Policy(real_opa)
    transport = httpx.MockTransport(ontop.handler)
    rt.ontop = ServiceClient("ontop-steward", settings.steward_ontop_url, transport=transport)
    rt.ontop_allwalls = ServiceClient("ontop-steward-allwalls", settings.steward_allwalls_ontop_url, transport=transport)
    app = create_steward_app(rt, start_tasks=False)
    with TestClient(app) as client:
        yield Steward(client, rt, keys, audit, sessions, ontop, registry)
    clock.unfreeze()


def code_of(response) -> str:
    return response.json()["error"]["code"]


# ------------------------------------------------------------------ case 28: the steward query


def test_qry_24_case_28_a_steward_query_behind_no_wall(steward):
    response = steward.sparql()
    assert response.status_code == 200, response.text
    body = verify_envelope(response.json(), steward.keys.keyset(), signer="steward-query")
    assert body["kind"] == "graph" and body["build"] is None and body["origin"] is None
    assert body["operation"] == {"contract": "steward", "name": "sparql", "template_version": "free-form",
                                 "surface": "rest"}
    assert body["withheld"] == {"items_outside_view": 0, "standing_restriction_notice": False}
    assert [fact["statement"] for fact in body["facts"]] == ["Row 1 of a steward query.", "Row 2 of a steward query."]
    first = body["facts"][0]
    assert first["subject"] == {"class": None, "id": None, "label": None}
    assert first["values"] == {"f": f"{ID}fund/FND-GL-0001", "n": "Aurora Global Equity Fund"}
    assert set(first["provenance"].values()) == {None} and first["live"] is False
    assert "WALLMARK" not in response.text
    assert steward.ontop.queries == [("ontop-steward", QUERY)]
    assert steward.registry.calls == ["active"]
    opened, closed = steward.audit.of_type("query.opened")[0], steward.audit.of_type("query.closed")[0]
    assert opened["ids"]["operation"] == "steward/sparql" and opened["fields"]["kind"] == "steward_sparql"
    assert opened["payloads"][0]["kind"] == "parameters" and opened["payloads"][0]["json"]["query"] == QUERY
    assert closed["pair_of"] == opened["event_id"] == body["audit_ref"]
    assert closed["fields"]["fact_count"] == 2 and closed["ids"]["decision_id"]
    assert QUERY not in json.dumps([opened["fields"], closed["fields"]])  # the query text only as a payload


def test_case28_all_walls_without_the_claim(steward):
    response = steward.sparql({"query": QUERY, "all_walls": True})
    assert (response.status_code, code_of(response)) == (403, "all_walls_not_approved")
    assert steward.ontop.queries == []
    assert steward.audit.of_type("query.closed")[0]["outcome"] == "refused"


def test_case28_an_approved_all_walls_session_reads_every_row(steward):
    token, _ = steward.session(all_walls=True, basis="approval", approval_id=new_id("apr"))
    response = steward.sparql({"query": QUERY, "all_walls": True}, token=token)
    assert response.status_code == 200, response.text
    assert "WALLMARK-MEU002-portfolio" in response.text
    assert steward.ontop.queries[-1][0] == "ontop-steward-allwalls"
    assert steward.registry.calls == []  # an all-walls session sees every row of the cell


def test_case28_a_compliance_officers_all_walls_session(steward):
    token, _ = steward.session(roles=("compliance-officer",), all_walls=True, basis="compliance_role")
    assert steward.sparql({"query": QUERY, "all_walls": True}, token=token).status_code == 200


def test_all_walls_needs_a_basis_a_future_end_and_an_approval_for_the_approval_basis(steward):
    from app.steward import all_walls_holds

    ahead, past = int(time.time()) + 300, int(time.time()) - 1

    def session(all_walls=True, **flags):
        base = {"all_walls_basis": "approval", "approval_id": new_id("apr"), "all_walls_exp": ahead}
        return SimpleNamespace(all_walls=all_walls, flags=dict(base, **flags))

    assert all_walls_holds(session()) is True
    assert all_walls_holds(session(all_walls_basis="compliance_role", approval_id=None)) is True
    assert all_walls_holds(session(all_walls=False)) is False
    assert all_walls_holds(session(all_walls_exp=past)) is False
    assert all_walls_holds(session(all_walls_basis=None)) is False
    assert all_walls_holds(session(approval_id=None)) is False


@pytest.mark.parametrize("query", [
    "INSERT DATA { <https://ifp.example/id/fund/X> <https://ifp.example/ontology#name> 'x' }",
    "PREFIX ifp: <https://ifp.example/ontology#> SELECT * WHERE { SERVICE <http://elsewhere/sparql> { ?s ?p ?o } }",
    "CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o }",
    "PREFIX ifp: <https://ifp.example/ontology#> SELECT ?a WHERE { ?a ifp:parent+ ?b }",
    "DELETE WHERE { ?s ?p ?o }",
])
def test_case28_an_update_a_service_clause_or_an_unbounded_path_is_refused(steward, query):
    response = steward.sparql({"query": query, "all_walls": False})
    assert (response.status_code, code_of(response)) == (422, "query_not_allowed")
    assert steward.ontop.queries == []
    (closed,) = steward.audit.of_type("query.closed")
    assert (closed["outcome"], closed["reason_code"]) == ("refused", "query_not_allowed")


@pytest.mark.parametrize("identity", ["agent-risk-m001", "query-api", "ask-service", "wall-tests"])
def test_case28_any_caller_but_oversight_service_is_refused(steward, identity):
    response = steward.sparql(identity=identity)
    assert (response.status_code, code_of(response)) == (403, "caller_not_allowed")
    assert steward.ontop.queries == []


def test_an_agent_session_is_refused(steward):
    token, _ = steward.tokens.session()  # an agent session: its aud lacks steward-query
    response = steward.sparql(token=token)
    assert (response.status_code, code_of(response)) == (403, "session_wrong_audience")


def test_a_session_of_another_kind_with_the_audience_is_refused(steward):
    token, claims = steward.tokens.session(aud=["steward-query"])
    response = steward.sparql(token=token)
    assert (response.status_code, code_of(response)) == (403, "session_kind_not_allowed")
    assert steward.audit.of_type("call.refused")


def test_a_closed_session_is_refused(steward):
    token, claims = steward.session()
    steward.sessions.closed.add(claims["sid"])
    response = steward.sparql(token=token)
    assert (response.status_code, code_of(response)) == (401, "session_closed")


def test_rows_naming_a_restricted_entity_are_removed(steward):
    steward.registry.items = [restriction()]
    body = steward.sparql().json()["body"]
    assert [fact["values"]["f"] for fact in body["facts"]] == [f"{ID}fund/FND-GL-0001"]
    assert "ISS-GL-0042" not in json.dumps(body)


def test_an_ask_query_gives_one_fact(steward):
    response = steward.sparql({"query": "ASK { ?s ?p ?o }", "all_walls": False})
    assert response.status_code == 200
    assert [fact["values"] for fact in response.json()["body"]["facts"]] == [{"result": "true"}]


def test_the_limit_cuts_the_result(steward):
    body = steward.sparql({"query": QUERY, "all_walls": False, "limit": 1}).json()["body"]
    assert len(body["facts"]) == 1 and body["truncated"] is True


@pytest.mark.parametrize("body", [
    {"query": QUERY}, {"query": QUERY, "all_walls": "no"}, {"query": "", "all_walls": False},
    {"query": QUERY, "all_walls": False, "limit": 0}, {"query": QUERY, "all_walls": False, "limit": 1001},
    {"query": QUERY, "all_walls": False, "wall_scope": "eu-m001"}, {"query": "x" * 8001, "all_walls": False},
])
def test_a_body_of_another_shape_is_refused(steward, body):
    response = steward.sparql(body)
    assert (response.status_code, code_of(response)) == (422, "validation_failed")


@pytest.mark.parametrize("answer,expected", [((422, "sparql_rejected"), (422, "query_not_allowed")),
                                             ((504, "query_timeout"), (504, "query_timeout")),
                                             ((403, "steward_session_required"), (403, "steward_session_required"))])
def test_the_endpoints_refusals_are_passed_on(steward, answer, expected):
    steward.ontop.answer = answer
    response = steward.sparql()
    assert (response.status_code, code_of(response)) == expected


def test_the_endpoint_stopped(steward):
    steward.ontop.down = True
    response = steward.sparql()
    assert (response.status_code, code_of(response)) == (503, "ontop_steward_unavailable")


def test_the_registry_stopped(steward):
    steward.registry.down = True
    response = steward.sparql()
    assert (response.status_code, code_of(response)) == (503, "registry_api_unavailable")


def test_the_audit_service_stopped(steward):
    steward.audit.fail = True
    response = steward.sparql()
    assert (response.status_code, code_of(response)) == (503, "audit_unavailable")
    assert steward.ontop.queries == []


def test_no_envelope_leaves_when_query_closed_cannot_be_written(steward):
    steward.audit.fail_types = {"query.closed"}
    response = steward.sparql()
    assert (response.status_code, code_of(response)) == (503, "audit_unavailable")


# ------------------------------------------------------------------ case 31: the restriction list


def test_case31_a_compliance_officer_lists_the_restrictions(steward):
    steward.registry.items = [restriction(), restriction(removed=True)]
    token, _ = steward.session(roles=("compliance-officer",))
    response = steward.call("GET", "/v1/steward/restrictions", token=token)
    assert response.status_code == 200, response.text
    answer = response.json()
    assert len(answer["items"]) == 1 and answer["items"][0]["entities"][0]["id"] == "ISS-GL-0042"
    assert answer["last_restriction_change_at"] == "2026-12-21T10:05:49Z"
    assert answer["audit_ref"] == steward.audit.of_type("query.opened")[0]["event_id"]
    every = steward.call("GET", "/v1/steward/restrictions?state=all", token=token).json()
    assert len(every["items"]) == 2 and steward.registry.calls == ["active", "all"]


def test_case31_barrier_a_data_steward_gets_no_restriction_list(steward):
    steward.registry.items = [restriction()]
    token, _ = steward.session(roles=("data-steward",))
    response = steward.call("GET", "/v1/steward/restrictions", token=token)
    assert (response.status_code, code_of(response)) == (403, "oversight_session_required")
    assert "ISS-GL-0042" not in response.text and steward.registry.calls == []


def test_case31_an_unknown_state_is_refused(steward):
    token, _ = steward.session(roles=("compliance-officer",))
    response = steward.call("GET", "/v1/steward/restrictions?state=removed", token=token)
    assert (response.status_code, code_of(response)) == (422, "validation_failed")
    assert steward.audit.of_type("query.closed")[0]["outcome"] == "refused"


# ------------------------------------------------------------------ health and start


def test_health_names_the_instance(steward):
    assert steward.client.get("/healthz").json()["service"] == "steward-query"


def test_without_its_envelope_key_the_instance_does_not_start(monkeypatch, tmp_path):
    _clear_env(monkeypatch)
    for name, value in ENV_OF_MODE["steward"].items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("IFP_KEYS_DIR", str(tmp_path / "keys"))
    keys = KeyVolume(str(tmp_path / "keys"))
    index = json.load(open(os.path.join(keys.folder, "public", "keys.json")))
    index["keys"] = [k for k in index["keys"] if k["kid"] != "eu.steward-query.envelope"]
    _overwrite(os.path.join(keys.folder, "public", "keys.json"), json.dumps(index).encode())
    _fresh_app_modules()
    from app.config import load_settings
    from app.steward import build_steward_runtime

    with pytest.raises(SystemExit) as stopped:
        build_steward_runtime(load_settings())
    assert "envelope key" in str(stopped.value)


def test_the_row_limit_setting(monkeypatch):
    _clear_env(monkeypatch)
    for name, value in ENV_OF_MODE["steward"].items():
        monkeypatch.setenv(name, value)
    _fresh_app_modules()
    from app.config import load_settings

    assert load_settings().steward_row_limit == 1000
    monkeypatch.setenv("STEWARD_ROW_LIMIT", "0")
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert "STEWARD_ROW_LIMIT" in str(stopped.value)


def test_release_loaded_is_written(steward):
    import asyncio

    from app.steward import record_release

    asyncio.run(record_release(steward.rt))
    assert steward.audit.of_type("release.loaded") and steward.rt.released is True


def test_no_log_line_holds_the_query(steward, capsys):
    steward.sparql({"query": QUERY, "all_walls": False})
    steward.sparql({"query": "INSERT DATA { <a:b> <c:d> 'secret-text' }", "all_walls": False})
    text = capsys.readouterr()
    assert "Aurora" not in text.out + text.err and "secret-text" not in text.out + text.err


def test_keys_of_another_identity_are_not_used(steward):
    # The instance signs with its own key: an envelope of steward-query does not verify as query-api's.
    from ifp_common.errors import IfpError

    response = steward.sparql()
    with pytest.raises(IfpError):
        verify_envelope(response.json(), steward.keys.keyset(), signer="query-api")
