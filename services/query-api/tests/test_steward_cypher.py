"""steward-query with STEWARD_ENGINE=neo4j (branch 46): api/query-api.md section 8.2, contract case
28 in its Cypher form, the result rule on typed values, and the switch-over by load stamp.

The four steward instances are stand-ins as strict as the real supervisor where it matters here:
the assertion is addressed to the instance's identity (neo4j-steward-a ...), the caller is
steward-query, the session token carries the audience neo4j-steward (or neo4j-steward-allwalls),
and the all-walls instances want an all-walls session. The guards are tested in the supervisor
(services/neo4j-supervisor/steward/tests); here an instance refuses what its test says.

The policy is a recording stand-in that allows: the rego learns request.kind steward_cypher at
integration/phase-h (api/opa-policy.md), so the one case against the real engine is marked
expected to fail until then.
"""

from __future__ import annotations

import json
import os
import uuid

import httpx
import pytest

from conftest import ENV_OF_MODE, FakeAudit, FakeSessionService, KeyVolume, _clear_env, _fresh_app_modules, _private_pem, new_id
from ifp_common import clock
from ifp_common.assertion import ReplayCache, verify_assertion
from ifp_common.envelope import verify_envelope
from ifp_common.session import verify_session_token
from test_steward import FakeOntopSteward, FakeStewardRegistry, Steward, _overwrite, code_of, error, restriction

CYPHER = "MATCH (i:Issuer) RETURN i, i.name AS name ORDER BY i.id LIMIT 10"
HOSTS = {"neo4j-steward-a-eu": "neo4j-steward-a", "neo4j-steward-b-eu": "neo4j-steward-b",
         "neo4j-steward-allwalls-a-eu": "neo4j-steward-allwalls-a",
         "neo4j-steward-allwalls-b-eu": "neo4j-steward-allwalls-b"}
NEO4J_ENV = {"STEWARD_ENGINE": "neo4j",
             "STEWARD_NEO4J_URLS": "http://neo4j-steward-a-eu:8000,http://neo4j-steward-b-eu:8000",
             "STEWARD_ALLWALLS_NEO4J_URLS": "http://neo4j-steward-allwalls-a-eu:8000,http://neo4j-steward-allwalls-b-eu:8000"}


def node(label, id_, **props):
    return {"id": id_, "labels": [label], "properties": props}


def stamp(role="steward_ro", loaded_at="2026-12-25T12:00:00Z"):
    return {"role": role, "loaded_at": loaded_at, "batch": "bat_" + "1" * 32, "recorded_up_to": "2026-12-25T11:59:00Z"}


PUBLIC = [[node("Issuer", "ISS-GL-0001", name="Aurora"), "Aurora"],
          [node("Issuer", "ISS-GL-0042", name="Halcyon Robotics"), "Halcyon Robotics"]]
WALLED = PUBLIC + [[node("Portfolio", "PRT-EU-M002", name="WALLMARK-MEU002-portfolio"), "WALLMARK-MEU002-portfolio"]]


class FakeStewardInstances:
    """GET /v1/status and POST /v1/cypher of the four steward instances (neo4j-supervisor.md 6.2, 6.3)."""

    def __init__(self, keys: KeyVolume):
        self.keys = keys
        self.replay = ReplayCache()
        self.status = {
            "neo4j-steward-a": {"state": "ready", "load_stamp": stamp()},
            "neo4j-steward-b": {"state": "idle", "load_stamp": None},
            "neo4j-steward-allwalls-a": {"state": "ready", "load_stamp": stamp("steward_allwalls")},
            "neo4j-steward-allwalls-b": {"state": "idle", "load_stamp": None},
        }
        self.rows: dict[str, list] = {}
        self.queries: list[tuple[str, dict]] = []
        self.refusal: dict[str, tuple[int, str]] = {}
        self.truncated = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        identity = HOSTS[request.url.host]
        caller = verify_assertion(request.headers.get("X-IFP-Assertion"), request.method, request.url.path,
                                  self.keys.keyset(), audience=identity, cell="eu", replay=self.replay)
        assert caller.identity == "steward-query"
        if request.url.path == "/v1/status":
            assert "Authorization" not in request.headers, "the status route takes the assertion only"
            return httpx.Response(200, json=self.status[identity])
        assert request.url.path == "/v1/cypher"
        token = request.headers["Authorization"].split(" ", 1)[1]
        audience = "neo4j-steward-allwalls" if "allwalls" in identity else "neo4j-steward"
        claims = verify_session_token(token, audience, self.keys.keyset(), caller, cell="eu")
        body = json.loads(request.content)
        assert set(body) == {"query", "timeout_seconds", "row_limit"}, "never a build, a scope or parameters"
        if claims.kind != "steward":
            return error(403, "steward_session_required")
        if "allwalls" in identity and not claims.all_walls:
            return error(403, "all_walls_not_approved")
        if identity in self.refusal:
            return error(*self.refusal[identity])
        self.queries.append((identity, body))
        rows = self.rows.get(identity, WALLED if "allwalls" in identity else PUBLIC)
        return httpx.Response(200, json={"columns": ["i", "name"], "rows": rows[:body["row_limit"]],
                                         "truncated": self.truncated or len(rows) > body["row_limit"],
                                         "load_stamp": self.status[identity]["load_stamp"]})


class RecordingPolicy:
    def __init__(self):
        self.inputs = []

    async def decide(self, opa_input: dict) -> str:
        self.inputs.append(opa_input)
        return str(uuid.uuid4())

    async def aclose(self):
        pass


def neo4j_session(helper, *, all_walls=False, **kw):
    """A steward token as session-service mints it from branch 46: neo4j-steward beside ontop-steward."""
    token, claims = helper.session(all_walls=all_walls, **kw)
    aud = list(claims["aud"]) + ["neo4j-steward"] + (["neo4j-steward-allwalls"] if all_walls else [])
    return helper.tokens.sign(dict(claims, aud=aud)), claims


def build(monkeypatch, tmp_path, real_opa, *, fake_policy: bool):
    from fastapi.testclient import TestClient

    import ifp_common.logging as ifp_logging
    from ifp_common.http import ServiceClient

    _clear_env(monkeypatch)
    for name, value in {**ENV_OF_MODE["steward"], **NEO4J_ENV}.items():
        monkeypatch.setenv(name, value)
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
    audit, sessions, registry = FakeAudit(), FakeSessionService(), FakeStewardRegistry(keys)
    instances, ontop = FakeStewardInstances(keys), FakeOntopSteward(keys)
    rt.audit = audit
    rt.session_client = ServiceClient("session-service", settings.session_url, transport=httpx.MockTransport(sessions.handler))
    rt.registry = ServiceClient("registry-api", settings.registry_url, transport=httpx.MockTransport(registry.handler))
    policy = RecordingPolicy() if fake_policy else clients.Policy(real_opa)
    rt.policy = policy
    transport = httpx.MockTransport(instances.handler)
    rt.neo4j = {copy: tuple(ServiceClient(c.audience, str(c._client.base_url), transport=transport) for c in pair)
                for copy, pair in rt.neo4j.items()}
    ontop_transport = httpx.MockTransport(ontop.handler)
    rt.ontop = ServiceClient("ontop-steward", settings.steward_ontop_url, transport=ontop_transport)
    rt.ontop_allwalls = ServiceClient("ontop-steward-allwalls", settings.steward_allwalls_ontop_url, transport=ontop_transport)
    app = create_steward_app(rt, start_tasks=False)
    client = TestClient(app)
    helper = Steward(client, rt, keys, audit, sessions, ontop, registry)
    helper.instances, helper.policy = instances, policy
    return client, helper


@pytest.fixture
def cypher(monkeypatch, tmp_path, real_opa):
    client, helper = build(monkeypatch, tmp_path, real_opa, fake_policy=True)
    with client:
        yield helper
    clock.unfreeze()


def ask(steward, body=None, token=None, **kw):
    if token is None:
        token, _ = neo4j_session(steward)
    return steward.call("POST", "/v1/steward/cypher", json=body or {"query": CYPHER, "all_walls": False}, token=token, **kw)


# ------------------------------------------------------------------ case 28 with Cypher


def test_case28_cypher_a_data_steward_query_on_the_copy_behind_no_wall(cypher):
    response = ask(cypher)
    assert response.status_code == 200, response.text
    body = verify_envelope(response.json(), cypher.keys.keyset(), signer="steward-query")
    assert body["operation"] == {"contract": "steward", "name": "cypher", "template_version": "free-form", "surface": "rest"}
    assert body["time_pair"] == {"mode": "latest", "as_of": "2026-12-25", "known_at": "2026-12-25T12:00:00Z"}, \
        "known_at equals the serving instance's load_stamp.loaded_at"
    assert body["build"] is None and body["kind"] == "graph"
    values = [fact["values"] for fact in body["facts"]]
    assert values[0] == {"i": 'ISS-GL-0001 {name: Aurora}', "name": "Aurora"}
    assert cypher.instances.queries[0][0] == "neo4j-steward-a"
    assert cypher.instances.queries[0][1] == {"query": CYPHER, "timeout_seconds": 20, "row_limit": 201}
    assert cypher.policy.inputs[0]["request"]["kind"] == "steward_cypher"
    opened = cypher.audit.of_type("query.opened")[0]
    assert opened["ids"]["operation"] == "steward/cypher" and opened["fields"]["kind"] == "steward_cypher"
    assert opened["payloads"][0]["json"]["query"] == CYPHER, "the text goes to audit-service"
    assert CYPHER not in json.dumps([opened["fields"], cypher.audit.of_type("query.closed")[0]["fields"]])


def test_the_result_rule_removes_rows_naming_a_restricted_entity(cypher):
    cypher.registry.items = [restriction()]                                    # ISS-GL-0042, INS-GL-0042
    cypher.instances.rows["neo4j-steward-a"] = [
        [node("Issuer", "ISS-GL-0001", name="Aurora"), "Aurora"],
        [node("Issuer", "ISS-GL-0042", name="Halcyon"), "a node's id"],
        [{"type": "ISSUED_BY", "start": "INS-GL-0042", "end": "ISS-GL-0001", "properties": {}}, "a relationship end"],
        [{"nodes": ["ISS-GL-0001", "ISS-GL-0042"], "relationships": ["SUPPLIES_TO"]}, "a path member"],
        ["ISS-GL-0042", "a plain string"],
        [["ISS-GL-0007", ["ISS-GL-0042"]], "a list at any depth"],
        [{"k": {"deep": "INS-GL-0042"}}, "a map value"],
        [node("Issuer", "ISS-GL-0003", parent="ISS-GL-0042"), "a node property"],
        [{"type": "R", "start": "A", "end": "B", "properties": {"about": "INS-GL-0042"}}, "a relationship property"],
        ["https://ifp.example/id/issuer/ISS-GL-0042", "an address"],
        [node("Issuer", "ISS-GL-0003", name="Cobalt"), "ISS-GL-0042-suffix"],              # not equal: kept
    ]
    response = ask(cypher)
    assert response.status_code == 200, response.text
    names = [fact["values"]["name"] for fact in response.json()["body"]["facts"]]
    assert names == ["Aurora", "ISS-GL-0042-suffix"]
    assert cypher.registry.calls == ["active"]
    assert "removed" not in response.text


def test_the_known_limit_an_id_hidden_by_a_string_function_passes(cypher):
    cypher.registry.items = [restriction()]
    cypher.instances.rows["neo4j-steward-a"] = [["iss-gl-0042", "toLower(i.id)"]]   # stated in the test plan
    assert len(ask(cypher).json()["body"]["facts"]) == 1


@pytest.mark.xfail(reason="expected to fail until the owner decides where the deny expansion runs for steward "
                          "copies (api/query-api.md 8.2, open point): the restriction list is applied unexpanded",
                   strict=True)
def test_the_restriction_list_expanded_to_dependants(cypher):
    cypher.registry.items = [restriction()]
    cypher.instances.rows["neo4j-steward-a"] = [[node("Holding", "HLD-OF-INS-GL-0042"), "a dependant of the issuer"]]
    assert ask(cypher).json()["body"]["facts"] == []


def test_flattening(cypher):
    from app.steward import flatten

    assert flatten({"id": "F-1", "labels": ["Fund"], "properties": {"z": 1, "a": "x"}}) == "F-1 {a: x, z: 1}"
    assert flatten({"type": "HOLDS", "start": "P-1", "end": "I-1", "properties": {"q": 5}}) == "HOLDS P-1->I-1 {q: 5}"
    assert flatten({"nodes": ["A", "B", "C"], "relationships": ["R", "R"]}) == "A, B, C"
    assert flatten([1, "a", None]) == '["1", "a", null]'
    assert flatten(True) == "true" and flatten(None) is None and flatten(12) == "12"


def test_an_approved_all_walls_session_reads_the_allwalls_copy_unfiltered(cypher):
    cypher.registry.items = [restriction()]
    token, _ = neo4j_session(cypher, all_walls=True, basis="approval", approval_id=new_id("apr"))
    response = ask(cypher, {"query": CYPHER, "all_walls": True}, token=token)
    assert response.status_code == 200, response.text
    assert "WALLMARK-MEU002-portfolio" in response.text and "ISS-GL-0042" in response.text
    assert cypher.instances.queries[-1][0] == "neo4j-steward-allwalls-a"
    assert cypher.registry.calls == []


def test_all_walls_without_the_claim(cypher):
    response = ask(cypher, {"query": CYPHER, "all_walls": True})
    assert (response.status_code, code_of(response)) == (403, "all_walls_not_approved")
    assert cypher.instances.queries == []


@pytest.mark.parametrize("text", ["CREATE (n)", "MERGE (n {id: 'x'})", "MATCH (n) SET n.x = 1", "MATCH (n) DELETE n",
                                  "CALL db.labels()", "SHOW TRANSACTIONS", "USE system MATCH (n) RETURN n"])
def test_case28_cypher_a_refused_text_is_query_not_allowed(cypher, text):
    cypher.instances.refusal["neo4j-steward-a"] = (422, "cypher_rejected")
    response = ask(cypher, {"query": text, "all_walls": False})
    assert (response.status_code, code_of(response)) == (422, "query_not_allowed")
    assert cypher.audit.of_type("query.closed")[0]["outcome"] == "refused"


def test_case28_cypher_an_agent_as_caller(cypher):
    token, _ = neo4j_session(cypher)
    response = ask(cypher, token=token, identity="query-api")
    assert response.status_code == 403


@pytest.mark.parametrize("answer", [(504, "query_timeout"), (413, "result_too_large"), (403, "steward_session_required"),
                                    (502, "neo4j_error")])
def test_the_supervisors_codes_are_passed_on(cypher, answer):
    cypher.instances.refusal["neo4j-steward-a"] = answer
    response = ask(cypher)
    assert (response.status_code, code_of(response)) == answer


def test_the_limit_cuts_after_the_result_rule(cypher):
    cypher.instances.rows["neo4j-steward-a"] = [[node("Issuer", f"ISS-{n:04d}"), str(n)] for n in range(30)]
    response = ask(cypher, {"query": CYPHER, "all_walls": False, "limit": 5})
    body = response.json()["body"]
    assert len(body["facts"]) == 5 and body["truncated"] is True
    assert cypher.instances.queries[0][1]["row_limit"] == 6, "limit + 1"


# ------------------------------------------------------------------ switch-over by load stamp


def test_queries_go_to_the_ready_instance_with_the_newer_stamp(cypher):
    status = cypher.instances.status
    status["neo4j-steward-b"] = {"state": "ready", "load_stamp": stamp(loaded_at="2026-12-25T13:00:00Z")}
    response = ask(cypher)
    assert cypher.instances.queries[-1][0] == "neo4j-steward-b"
    assert response.json()["body"]["time_pair"]["known_at"] == "2026-12-25T13:00:00Z"
    status["neo4j-steward-b"] = dict(status["neo4j-steward-b"], state="draining")   # b drains for its next load
    ask(cypher)
    assert cypher.instances.queries[-1][0] == "neo4j-steward-a"


def test_an_instance_that_starts_to_drain_meanwhile_hands_over(cypher):
    cypher.instances.status["neo4j-steward-b"] = {"state": "ready", "load_stamp": stamp(loaded_at="2026-12-25T13:00:00Z")}
    cypher.instances.refusal["neo4j-steward-b"] = (503, "slot_not_ready")
    response = ask(cypher)
    assert response.status_code == 200
    assert [q[0] for q in cypher.instances.queries] == ["neo4j-steward-a"]


def test_no_ready_copy(cypher):
    for name in ("neo4j-steward-a", "neo4j-steward-b"):
        cypher.instances.status[name] = {"state": "loading", "load_stamp": None}
    response = ask(cypher)
    assert (response.status_code, code_of(response)) == (503, "steward_copy_unavailable")


# ------------------------------------------------------------------ the switch itself


def test_with_neo4j_the_sparql_path_is_gone(cypher):
    response = cypher.sparql()
    assert (response.status_code, code_of(response)) == (404, "not_found")
    assert cypher.ontop.queries == []


def test_with_ontop_the_cypher_path_is_gone(steward):
    token, _ = steward.session()
    response = steward.call("POST", "/v1/steward/cypher", json={"query": CYPHER, "all_walls": False}, token=token)
    assert (response.status_code, code_of(response)) == (404, "not_found")


def test_the_engine_setting(monkeypatch):
    """Branch 53: the topology's steward-query sets STEWARD_ENGINE=neo4j, which is also the default
    from 53 (api/query-api.md 3); the URLs default to the cell's own instances."""
    _clear_env(monkeypatch)
    for name, value in ENV_OF_MODE["steward"].items():
        monkeypatch.setenv(name, value)
    _fresh_app_modules()
    from app.config import load_settings

    assert load_settings().steward_engine == "neo4j"
    monkeypatch.delenv("STEWARD_NEO4J_URLS")
    monkeypatch.delenv("STEWARD_ALLWALLS_NEO4J_URLS")
    settings = load_settings()
    assert settings.steward_neo4j_urls == "http://neo4j-steward-a-eu:8000,http://neo4j-steward-b-eu:8000"
    assert settings.steward_allwalls_neo4j_urls == NEO4J_ENV["STEWARD_ALLWALLS_NEO4J_URLS"]
    monkeypatch.setenv("STEWARD_NEO4J_URLS", "http://neo4j-steward-a-eu:8000")
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert "STEWARD_NEO4J_URLS" in str(stopped.value)
    monkeypatch.delenv("STEWARD_NEO4J_URLS")
    monkeypatch.setenv("STEWARD_ENGINE", "translated_sql")
    with pytest.raises(SystemExit):
        load_settings()
    monkeypatch.delenv("STEWARD_ENGINE")
    assert load_settings().steward_engine == "neo4j", "the default from branch 53"


@pytest.mark.xfail(reason="expected to fail until integration/phase-h: the rego gains request.kind steward_cypher "
                          "(api/opa-policy.md; policy/ is branch 45's)", strict=False)
def test_the_real_policy_allows_steward_cypher(monkeypatch, tmp_path, real_opa):
    client, helper = build(monkeypatch, tmp_path, real_opa, fake_policy=False)
    with client:
        response = ask(helper)
    clock.unfreeze()
    assert response.status_code == 200, response.text


from test_steward import steward  # noqa: E402,F401  (the Ontop fixture)
