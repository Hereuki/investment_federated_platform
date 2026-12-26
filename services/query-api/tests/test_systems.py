"""systems-query-<cell> (QUERY_API_MODE=systems): QRY-25, QRY-26 and case 27 of api/query-api.md
section 14 in small (L1), and the barriers api/api-door.md D6 and D7 rely on.

The instance is built as app.main builds it (app.startup.build_runtime, app.systems), with the
stand-ins of conftest.py and the REAL policy engine. Two things differ from the agents
fixtures, both here:

- the key folder holds the own keys of systems-query (assertion.key, envelope.key);
- registry-api and the Ontop slot stand-ins check the assertion as before, and additionally that
  the caller is systems-query (`as_systems_query`); their own check of the caller then sees it
  pass.

The session token is a system session as session-service issues it (api/session-service.md,
5.5): kind system, sub system:sample-dashboard, holder sys-sample-dashboard, scope eu-public.
The build is the standing ops build of eu-public on slot 5.
"""

from __future__ import annotations

import base64
import json
import os
import time
import uuid

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import conftest
from conftest import (ENV_OF_MODE, ID, FakeAudit, FakeBuildDb, FakeRegistry, FakeSessionService, FakeSlot,
                      KeyVolume, _clear_env, _fresh_app_modules, _private_pem, _write, a_build, literal, new_id,
                      write_creds)

SYSTEM = "sys-sample-dashboard"
CONTRACT = "sys-sample-dashboard"
BUILD = "b_" + "5" * 32
SOURCE = "reference.funds"
DATE = "http://www.w3.org/2001/XMLSchema#date"
DATETIME = "http://www.w3.org/2001/XMLSchema#dateTime"

until = lambda branch: pytest.mark.xfail(strict=True, reason=f"expected to fail until {branch}")  # noqa: E731


# ------------------------------------------------------------------ the instance and its stand-ins


class SystemsKeyVolume(KeyVolume):
    """The key folder of systems-query-eu: own/ holds systems-query's assertion and envelope keys."""

    def __init__(self, folder: str, cell: str = "eu"):
        super().__init__(folder, cell)
        for name, key in (("assertion.key", self.assertion_keys["systems-query"]),
                          ("envelope.key", self.envelope_keys["systems-query"])):
            path = os.path.join(folder, "own", name)
            os.chmod(path, 0o600)
            os.remove(path)
            _write(path, _private_pem(key), 0o400)

    def assertion(self, identity: str, method: str, path: str, *, audience: str = "systems-query", **kw) -> str:
        return super().assertion(identity, method, path, audience=audience, **kw)


def system_claims(**changes) -> dict:
    now = int(time.time())
    sid = new_id("ses")
    claims = {
        "iss": "session-service", "cell": "eu", "region": "EU",
        "aud": ["systems-query", "ontop-slot", "catalog-api", "audit-service"],
        "sid": sid, "jti": sid, "kind": "system", "sub": "system:sample-dashboard", "sub_type": "system",
        "roles": [], "agent": None, "projection": "ops", "contract": CONTRACT, "holder": SYSTEM,
        "wall_scope": "eu-public", "walls": [], "all_walls": False, "purpose": "system_integration",
        "run": None, "cnv": None, "trn": None, "qh": None, "tp": {"mode": "latest"},
        "flags": {"steward": False, "oversight": False, "aggregate_only": False, "all_walls_basis": None,
                  "approval_id": None, "all_walls_exp": None},
        "pdi": str(uuid.uuid4()), "iat": now, "nbf": now, "exp": now + 600,
    }
    claims.update(changes)
    return claims


def fund_row(fund: str, name: str, jurisdiction: str = "JUR-LU") -> dict:
    return {
        "fund": {"type": "uri", "value": f"{ID}fund/{fund}"},
        "fund_name": literal(name),
        "jurisdiction": {"type": "uri", "value": f"{ID}jurisdiction/{jurisdiction}"},
        "jurisdiction_name": literal("Luxembourg"),
        "_prov_source": literal(SOURCE),
        "_prov_valid_from": literal("2026-01-01", DATE),
        "_prov_known_at": literal("2026-12-18T18:00:00+00:00", DATETIME),
    }


def regulation_row(fund: str = "FND-EU-0001") -> dict:
    return {
        "fund": {"type": "uri", "value": f"{ID}fund/{fund}"},
        "fund_name": literal("Atlas Europe Equity Fund"),
        "regulation": {"type": "uri", "value": f"{ID}regulation/REG-EU-02"},
        "regulation_name": literal("Stand-in EU retail fund rule"),
        "_prov_source": literal(SOURCE),
        "_prov_valid_from": literal("2026-01-01", DATE),
        "_prov_known_at": literal("2026-12-18T18:00:00+00:00", DATETIME),
    }


class Systems:
    """systems-query-eu with its stand-ins. Every request carries a fresh assertion."""

    def __init__(self, client, rt, keys, audit, sessions, registry, slot, build_db):
        self.client, self.rt, self.keys, self.audit = client, rt, keys, audit
        self.sessions, self.registry, self.slot, self.build_db = sessions, registry, slot, build_db

    def token(self, key: Ed25519PrivateKey | None = None, **changes) -> tuple[str, dict]:
        from ifp_common import _jws

        claims = system_claims(**changes)
        return _jws.encode("ifp-session+jwt", "eu.session-service.session", claims,
                           key or self.keys.session_key), claims

    def __call__(self, identity: str | None, method: str, path: str, *, json=None, bearer: str | None = None,
                 headers: dict | None = None, assertion: str | None = None):
        all_headers = dict(headers or {})
        if assertion is not None:
            all_headers["X-IFP-Assertion"] = assertion
        elif identity is not None:
            all_headers["X-IFP-Assertion"] = self.keys.assertion(identity, method, path.split("?")[0])
        if bearer is not None:
            all_headers["Authorization"] = "Bearer " + bearer
        return self.client.request(method, path, json=json, headers=all_headers)

    def ask(self, operation: str = "funds_by_domicile", body: dict | None = None, *, contract: str = CONTRACT,
            token: str | None = None, identity: str = SYSTEM):
        if token is None:
            token, _ = self.token()
        if body is None:
            body = {"jurisdiction": "JUR-LU"} if operation == "funds_by_domicile" else {"fund": "FND-EU-0001"}
        return self(identity, "POST", f"/v1/{contract}/{operation}", json=body, bearer=token)


@pytest.fixture
def as_systems_query(monkeypatch):
    """The registry and slot stand-ins verify every assertion as before and, on top, require the
    caller systems-query; their own caller check then sees it pass."""
    from ifp_common.assertion import Caller

    real = conftest.verify_assertion
    seen: list[str] = []

    def verify(token, method, path, keyset, **kw):
        caller = real(token, method, path, keyset, **kw)
        assert caller.identity == "systems-query", caller.identity
        seen.append(kw.get("audience"))
        return Caller(identity="query-api", jti=caller.jti, cell=caller.cell)

    monkeypatch.setattr(conftest, "verify_assertion", verify)
    return seen


@pytest.fixture
def systems(monkeypatch, tmp_path, real_opa, as_systems_query):
    """systems-query-eu as app.main builds it, with the stand-ins and the real opa."""
    from fastapi.testclient import TestClient

    import ifp_common.logging as ifp_logging
    from ifp_common import clock
    from ifp_common.http import ServiceClient

    _clear_env(monkeypatch)
    for name, value in ENV_OF_MODE["systems"].items():
        monkeypatch.setenv(name, value)
    # The Ontop path (FakeSlot): since branch 52 the topology puts the sample system's contract on
    # Neo4j; this world keeps testing the Ontop engine, which stays until branch 54.
    monkeypatch.setenv("QUERY_ENGINE_SYS_SAMPLE_DASHBOARD", "ontop")
    monkeypatch.setenv("IFP_KEYS_DIR", str(tmp_path / "keys"))
    monkeypatch.setenv("BUILD_CREDS_DIR", str(tmp_path / "build-creds"))
    monkeypatch.setattr(ifp_logging, "_threshold", None)
    keys = SystemsKeyVolume(str(tmp_path / "keys"))
    os.makedirs(tmp_path / "build-creds", exist_ok=True)
    write_creds(str(tmp_path / "build-creds"), BUILD)
    _fresh_app_modules()
    from app import clients
    from app.config import load_settings
    from app.startup import build_runtime
    from app.systems import create_systems_app

    settings = load_settings()
    rt = build_runtime(settings)
    audit, sessions = FakeAudit(), FakeSessionService()
    registry, slot, build_db = FakeRegistry(keys), FakeSlot(keys), FakeBuildDb()
    registry.builds = {("ops", "eu-public", "latest"): a_build(BUILD, scope="eu-public", projection="ops", slot_no=5)}
    slot.assignments = {"ontop-slot-05": {"build_id": BUILD, "projection": "ops", "wall_scope": "eu-public",
                                          "region": "EU"}}
    slot.bindings = [fund_row("FND-EU-0001", "Atlas Europe Equity Fund"),
                     fund_row("FND-EU-0002", "Borealis Euro Bond Fund")]
    build_db.identity = {BUILD: [(BUILD, "ops", "eu-public", "EU")]}
    build_db.stamps = {SOURCE: {"owner": "reference-data", "quality_score": "1.000", "freshness_ok": True,
                                "synthetic": True}}
    build_db.withheld = 0
    rt.audit = audit
    rt.session_client = ServiceClient("session-service", settings.session_url,
                                      transport=httpx.MockTransport(sessions.handler))
    rt.registry = clients.Registry(settings.registry_url, client=ServiceClient(
        "registry-api", settings.registry_url, transport=httpx.MockTransport(registry.handler)))
    rt.policy = clients.Policy(real_opa)
    rt.slots = clients.Slots(settings.slot_url_template, transport=httpx.MockTransport(slot.handler))
    rt.build_db = build_db
    app = create_systems_app(rt, start_tasks=False)
    with TestClient(app) as client:
        yield Systems(client, rt, keys, audit, sessions, registry, slot, build_db)
    clock.unfreeze()


def test_qry_32_the_topology_puts_the_sample_systems_contract_on_neo4j(monkeypatch, tmp_path):
    """Branch 52: systems-query's environment switches sys-sample-dashboard
    (QUERY_ENGINE_SYS_SAMPLE_DASHBOARD, the name branch 41 fixed for a hyphenated id)."""
    _clear_env(monkeypatch)
    for name, value in ENV_OF_MODE["systems"].items():
        monkeypatch.setenv(name, value)
    _fresh_app_modules()
    from app import startup
    from app.config import load_settings

    settings = load_settings()
    engines, caps = startup.read_engines(settings, startup.read_generated(settings))
    assert engines == {"sys-sample-dashboard": "neo4j"} and caps is not None


def code_of(response) -> str | None:
    if response.status_code < 400:
        return None
    body = response.json()
    assert set(body) == {"error"} and set(body["error"]) == {"code", "message", "audit_ref"}, body
    return body["error"]["code"]


# ------------------------------------------------------------------ QRY-25, case 27: the two operations


@pytest.mark.parametrize("operation,count", [("funds_by_domicile", 2), ("fund_regulation", 1)])
def test_qry25_case27_the_sample_system_calls_its_operations(systems, as_systems_query, operation, count):
    from ifp_common.envelope import verify_envelope

    if operation == "fund_regulation":
        systems.slot.bindings = [regulation_row()]
    token, claims = systems.token()
    response = systems.ask(operation, token=token)
    assert response.status_code == 200, response.text
    envelope = response.json()
    body = verify_envelope(envelope, systems.keys.keyset(), signer="systems-query", session_id=claims["sid"])
    assert envelope["sig"]["kid"] == "eu.systems-query.envelope"
    assert (body["signer"], body["cell"], body["kind"], body["run_id"]) == ("systems-query", "eu", "graph", None)
    assert body["operation"]["contract"] == CONTRACT and body["operation"]["name"] == operation
    assert body["operation"]["surface"] == "rest"
    assert (body["build"]["build_id"], body["build"]["projection"], body["build"]["wall_scope"]) == \
        (BUILD, "ops", "eu-public")
    assert len(body["facts"]) == count and all(fact["subject"]["class"] == "ifp:Fund" for fact in body["facts"])
    # The build was looked up with the token's projection and scope, and asked by systems-query.
    assert systems.registry.calls[-1]["body"] == {"projection": "ops", "wall_scope": "eu-public",
                                                  "time_pair": {"mode": "latest"}}
    assert "registry-api" in as_systems_query and "ontop-slot-05" in as_systems_query
    # Audited with the system's name: query.opened with the session token (actor
    # system:sample-dashboard at audit-service), the caller and instance in the fields.
    opened, closed = systems.audit.of_type("query.opened")[-1], systems.audit.of_type("query.closed")[-1]
    assert opened["with_session"] is True and opened["event_id"] == body["audit_ref"]
    assert opened["fields"]["caller"] == SYSTEM and opened["fields"]["instance"] == "systems-query"
    assert opened["ids"]["operation"] == f"{CONTRACT}/{operation}"
    assert closed["pair_of"] == opened["event_id"] and closed["outcome"] == "ok"
    assert closed["fields"]["envelope_id"] == body["envelope_id"]


def test_qry25_the_envelope_key_through_the_systems_path_verifies_the_envelope(systems):
    from cryptography.exceptions import InvalidSignature

    from ifp_common.envelope import canonical_json

    key = systems("sys-sample-dashboard", "GET", "/v1/keys/envelope")
    assert key.status_code == 200
    document = key.json()
    assert set(document) == {"kid", "alg", "public_key_pem"}
    assert (document["kid"], document["alg"]) == ("eu.systems-query.envelope", "EdDSA")
    public = serialization.load_pem_public_key(document["public_key_pem"].encode())
    envelope = systems.ask().json()
    signature = base64.urlsafe_b64decode(envelope["sig"]["value"] + "=" * (-len(envelope["sig"]["value"]) % 4))
    public.verify(signature, canonical_json(envelope["body"]))
    envelope["body"]["facts"][0]["statement"] += "!"
    with pytest.raises(InvalidSignature):
        public.verify(signature, canonical_json(envelope["body"]))


def test_the_envelope_key_needs_a_systems_assertion_and_nothing_else(systems):
    assert code_of(systems(None, "GET", "/v1/keys/envelope")) == "assertion_missing"
    for identity in ("agent-ops-public", "ask-service", "wall-tests", "query-api"):
        assert code_of(systems(identity, "GET", "/v1/keys/envelope")) == "caller_not_allowed", identity
    assert code_of(systems(SYSTEM, "POST", "/v1/keys/envelope", json={})) == "session_missing"


def test_readiness_names_the_checks_of_the_systems_mode(systems):
    checks = systems.client.get("/readyz").json()["checks"]
    assert set(checks) == {"keys", "generated", "session_service", "policy", "audit", "registry", "build_creds"}
    assert checks["keys"] is True and checks["generated"] is True and checks["build_creds"] is True
    assert systems.client.get("/healthz").json() == {"status": "ok", "service": "systems-query", "cell": "eu"}


def test_its_own_openapi_document_and_no_other(systems):
    token, _ = systems.token()
    response = systems(SYSTEM, "GET", f"/openapi/{CONTRACT}.json", bearer=token)
    assert response.status_code == 200
    assert response.content == open(f"/app/generated/openapi/{CONTRACT}.openapi.json", "rb").read()
    for name in ("ops", "risk", "research"):
        assert code_of(systems(SYSTEM, "GET", f"/openapi/{name}.json", bearer=token)) == "not_found", name


# ------------------------------------------------------------------ QRY-26: refused


def test_qry26_the_systems_token_without_its_assertion(systems):
    token, _ = systems.token()
    response = systems(None, "POST", f"/v1/{CONTRACT}/funds_by_domicile", json={"jurisdiction": "JUR-LU"},
                       bearer=token)
    assert (response.status_code, code_of(response)) == (401, "assertion_missing")
    # An assertion in the system's name but signed with another key: not the system's.
    from ifp_common.assertion import AssertionSigner

    forged = AssertionSigner(SYSTEM, "eu", Ed25519PrivateKey.generate()).make(
        "systems-query", "POST", f"/v1/{CONTRACT}/funds_by_domicile")
    response = systems(None, "POST", f"/v1/{CONTRACT}/funds_by_domicile", json={"jurisdiction": "JUR-LU"},
                       bearer=token, assertion=forged)
    assert (response.status_code, code_of(response)) == (401, "assertion_invalid")
    # Another identity presenting the system's token.
    for identity in ("agent-ops-public", "wall-tests", "ask-service"):
        response = systems.ask(token=token, identity=identity)
        assert (response.status_code, code_of(response)) == (403, "caller_not_allowed"), identity
    assert not systems.audit.of_type("query.opened") and not systems.slot.queries
    assert systems.audit.of_type("call.refused")


def test_qry26_a_token_with_a_walled_scope(systems):
    # session-service never issues one (SES-15); one made with the real session key anyway is
    # refused by the token rules: a system session has the no-wall scope.
    for scope, walls in (("eu-m001", ["M-EU-001"]), ("eu-rl01", ["RL-EU-01"]), ("eu-all", [])):
        token, _ = systems.token(wall_scope=scope, walls=walls, all_walls=scope == "eu-all")
        response = systems.ask(token=token)
        assert (response.status_code, code_of(response)) == (401, "session_invalid"), scope
    assert not systems.registry.calls and not systems.slot.queries


def test_case27_an_agent_token_or_another_holder(systems):
    # An agent's token, even for the no-wall scope, names an agent container as holder: the
    # system presenting it is refused (check 6), and the agent itself may not call this instance.
    token, _ = systems.token(kind="agent", sub="person:" + str(uuid.uuid4()), sub_type="person",
                             roles=["ops-analyst"], agent="ops", contract="ops", holder="agent-ops-public",
                             purpose="operations_reporting",
                             aud=["query-api", "llm-gateway", "ontop-slot", "catalog-api", "audit-service"])
    response = systems.ask(token=token)
    assert response.status_code == 403 and code_of(response) in ("session_holder_mismatch", "session_wrong_audience")
    response = systems.ask(token=token, identity="agent-ops-public")
    assert (response.status_code, code_of(response)) == (403, "caller_not_allowed")
    # A system session for another holder.
    token, _ = systems.token(holder="sys-other-system")
    assert code_of(systems.ask(token=token)) == "session_holder_mismatch"
    # A token not issued for systems-query.
    token, _ = systems.token(aud=["query-api", "ontop-slot"])
    assert code_of(systems.ask(token=token)) == "session_wrong_audience"
    # A token signed with another key.
    token, _ = systems.token(key=Ed25519PrivateKey.generate())
    assert code_of(systems.ask(token=token)) == "session_invalid"
    assert not systems.slot.queries


@pytest.mark.parametrize("path", [
    "/v1/ops/fund_holdings",                     # the Ops agent's contract
    f"/v1/{CONTRACT}/fund_holdings",              # a third operation of ops, not in the system's contract
    f"/v1/{CONTRACT}/fund_profile",
    "/v1/risk/fund_holding_weight",               # api-door.md D6
    "/v1/risk/factor_exposure_changes",
    "/v1/steward/sparql",                         # D6: no steward path here
    f"/v1/{CONTRACT}/semantic_search",            # no network to embedding, not in the contract
    f"/v1/{CONTRACT}/latest_value",               # no network to live-db, not in the contract
    f"/v1/{CONTRACT}/catalog_lookup",
    "/v1/_platform/restriction_check",            # agents instance only
    f"/v1/{CONTRACT}/funds_by_domicile/other-region",   # agents instance only
])
def test_case27_d6_nothing_but_the_systems_own_operations(systems, path):
    token, _ = systems.token()
    response = systems(SYSTEM, "POST", path, json={"jurisdiction": "JUR-LU"}, bearer=token)
    assert (response.status_code, code_of(response)) == (404, "not_found"), path
    assert not systems.audit.of_type("query.opened") and not systems.slot.queries


@pytest.mark.parametrize("path", ["/v1/turns", "/v1/sessions", "/v1/contexts", "/mcp", "/admin", "/readyz/x",
                                  "/v1/keys", "/session/v1/system-sessions"])
def test_paths_that_do_not_exist_here(systems, path):
    response = systems(SYSTEM, "POST", path, json={})
    assert response.status_code in (404, 405), path


def test_a_closed_or_unknown_session(systems):
    token, claims = systems.token()
    systems.sessions.closed.add(claims["sid"])
    assert code_of(systems.ask(token=token)) == "session_closed"
    systems.sessions.down = True
    token, _ = systems.token()
    assert systems.ask(token=token).status_code == 503


def test_the_policy_is_asked_as_systems_query(systems, monkeypatch):
    seen = []
    decide = systems.rt.policy.decide

    async def spy(document):
        seen.append(document)
        return await decide(document)

    monkeypatch.setattr(systems.rt.policy, "decide", spy)
    assert systems.ask().status_code == 200
    [document] = seen
    assert document["instance"] == "systems-query" and document["caller"] == SYSTEM
    assert document["session"]["kind"] == "system" and document["session"]["wall_scope"] == "eu-public"
    assert document["request"] == {"contract": CONTRACT, "operation": "funds_by_domicile", "kind": "template",
                                   "surface": "rest", "all_walls": False}


def test_a_parameter_the_encoder_refuses_never_reaches_the_slot(systems):
    for body in ({"jurisdiction": "JUR-LU> ?x ?y ?z . }"}, {"jurisdiction": "JUR-LU", "extra": 1}, {}):
        response = systems.ask(body=body)
        assert (response.status_code, code_of(response)) == (422, "validation_failed"), body
    assert not systems.slot.queries


# ------------------------------------------------------------------ start


def test_the_systems_application_refuses_another_mode(systems):
    import dataclasses

    from app.systems import create_systems_app

    other = dataclasses.replace(systems.rt, settings=systems.rt.settings.model_copy(update={"query_api_mode": "agents"}))
    with pytest.raises(ValueError):
        create_systems_app(other, start_tasks=False)


def test_the_systems_instance_serves_only_the_system_contracts(systems):
    assert systems.rt.generated.served == frozenset({CONTRACT})


def test_app_main_builds_the_systems_instance(monkeypatch, tmp_path):
    import importlib

    import ifp_common.logging as ifp_logging

    _clear_env(monkeypatch)
    for name, value in ENV_OF_MODE["systems"].items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("IFP_KEYS_DIR", str(tmp_path / "keys"))
    monkeypatch.setattr(ifp_logging, "_threshold", None)
    SystemsKeyVolume(str(tmp_path / "keys"))
    _fresh_app_modules()
    main = importlib.import_module("app.main")
    paths = {getattr(route, "path", None) for route in main.app.router.routes}
    assert "/v1/keys/envelope" in paths and "/v1/{contract}/{operation}" in paths
    assert "/v1/_platform/restriction_check" not in paths


def test_without_its_envelope_key_it_does_not_start(monkeypatch, tmp_path):
    import subprocess
    import sys

    _clear_env(monkeypatch)
    for name, value in ENV_OF_MODE["systems"].items():
        monkeypatch.setenv(name, value)
    keys = KeyVolume(str(tmp_path / "keys"))  # own/ of query-api: the wrong instance's keys
    monkeypatch.setenv("IFP_KEYS_DIR", keys.folder)
    os.chmod(os.path.join(keys.folder, "own", "envelope.key"), 0o600)
    os.remove(os.path.join(keys.folder, "own", "envelope.key"))
    result = subprocess.run([sys.executable, "-c", "import app.main"], cwd="/app", env=dict(os.environ),
                            capture_output=True, text=True)
    assert result.returncode != 0 and "cannot start" in result.stderr and "Traceback" not in result.stderr


# ------------------------------------------------------------------ later branches


def test_d3_the_mcp_metadata_document_of_the_systems_contract(systems):
    response = systems(SYSTEM, "GET", f"/.well-known/oauth-protected-resource/mcp/{CONTRACT}")
    assert response.status_code == 200
    assert response.json()["resource"] == f"http://systems-query-eu:8000/mcp/{CONTRACT}"
    # an agent identity is not a caller of the systems instance
    assert systems("agent-risk-m001", "GET",
                   f"/.well-known/oauth-protected-resource/mcp/{CONTRACT}").status_code == 403


def test_the_mcp_tool_list_of_the_systems_contract(systems):
    from conftest import MCP_PROTOCOL

    token, _ = systems.token()
    meta = {"io.modelcontextprotocol/protocolVersion": MCP_PROTOCOL,
            "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "1"},
            "io.modelcontextprotocol/clientCapabilities": {}}
    response = systems(SYSTEM, "POST", f"/mcp/{CONTRACT}",
                       json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {"_meta": meta}},
                       bearer=token, headers={"Mcp-Method": "tools/list", "MCP-Protocol-Version": MCP_PROTOCOL,
                                              "Accept": "application/json, text/event-stream"})
    assert response.status_code == 200, response.text
    assert {tool["name"] for tool in response.json()["result"]["tools"]} == {"funds_by_domicile", "fund_regulation"}


def test_the_parameters_are_the_payload_of_query_opened(systems):
    systems.ask()
    payload = systems.audit.of_type("query.opened")[-1]["payloads"][0]
    assert payload["kind"] == "parameters" and json.loads(json.dumps(payload["json"])) == {"jurisdiction": "JUR-LU"}
