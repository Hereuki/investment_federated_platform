"""steward-query on the Neo4j steward copies (branch 46): api/query-api.md section 8, contract case
28 in its Cypher form, the result rule on typed values, and the switch-over by load stamp.

The four steward instances are stand-ins as strict as the real supervisor where it matters here:
the assertion is addressed to the instance's identity (neo4j-steward-a ...), the caller is
steward-query, the session token carries the audience neo4j-steward (or neo4j-steward-allwalls),
and the all-walls instances want an all-walls session. The guards are tested in the supervisor
(services/neo4j-supervisor/steward/tests); here an instance refuses what its test says.

The policy is a recording stand-in that allows, so the policy input can be read; one case runs
against the real engine (request.kind steward_cypher, api/opa-policy.md).
"""

from __future__ import annotations

import json
import os
import uuid

import httpx
import pytest

from conftest import ENV_OF_MODE, FakeAudit, FakeSessionService, KeyVolume, _clear_env, _fresh_app_modules, _private_pem, new_id
from ifp_common import clock
from ifp_common.envelope import verify_envelope
from test_steward import (QUERY, FakeStewardInstances, FakeStewardRegistry, Steward, _overwrite, code_of, node,
                          restriction, stamp)

CYPHER = QUERY
NEO4J_ENV = {"STEWARD_NEO4J_URLS": "http://neo4j-steward-a-eu:8000,http://neo4j-steward-b-eu:8000",
             "STEWARD_ALLWALLS_NEO4J_URLS": "http://neo4j-steward-allwalls-a-eu:8000,http://neo4j-steward-allwalls-b-eu:8000"}


class RecordingPolicy:
    def __init__(self):
        self.inputs = []

    async def decide(self, opa_input: dict) -> str:
        self.inputs.append(opa_input)
        return str(uuid.uuid4())

    async def aclose(self):
        pass


def neo4j_session(helper, *, all_walls=False, **kw):
    """A steward token as session-service mints it: neo4j-steward (and neo4j-steward-allwalls)."""
    return helper.session(all_walls=all_walls, **kw)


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
    instances = FakeStewardInstances(keys)
    rt.audit = audit
    rt.session_client = ServiceClient("session-service", settings.session_url, transport=httpx.MockTransport(sessions.handler))
    rt.registry = ServiceClient("registry-api", settings.registry_url, transport=httpx.MockTransport(registry.handler))
    policy = RecordingPolicy() if fake_policy else clients.Policy(real_opa)
    rt.policy = policy
    transport = httpx.MockTransport(instances.handler)
    rt.neo4j = {copy: tuple(ServiceClient(c.audience, str(c._client.base_url), transport=transport) for c in pair)
                for copy, pair in rt.neo4j.items()}
    app = create_steward_app(rt, start_tasks=False)
    client = TestClient(app)
    helper = Steward(client, rt, keys, audit, sessions, instances, registry)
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
    # QRY-45 in its L1 form (query-api.md test plan), with the two tests that follow and
    # test_an_approved_all_walls_session_reads_the_allwalls_copy_unfiltered.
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
    # QRY-46 in its L1 form (query-api.md test plan), with the two tests that follow.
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


# ------------------------------------------------------------------ the settings


def test_the_steward_instance_settings(monkeypatch):
    """api/query-api.md 3: the URLs default to the cell's own instances; each names two (a, b).
    No engine setting since branch 54."""
    _clear_env(monkeypatch)
    for name, value in ENV_OF_MODE["steward"].items():
        monkeypatch.setenv(name, value)
    _fresh_app_modules()
    from app.config import load_settings

    assert not hasattr(load_settings(), "steward_engine")
    monkeypatch.delenv("STEWARD_NEO4J_URLS")
    monkeypatch.delenv("STEWARD_ALLWALLS_NEO4J_URLS")
    settings = load_settings()
    assert settings.steward_neo4j_urls == "http://neo4j-steward-a-eu:8000,http://neo4j-steward-b-eu:8000"
    assert settings.steward_allwalls_neo4j_urls == NEO4J_ENV["STEWARD_ALLWALLS_NEO4J_URLS"]
    monkeypatch.setenv("STEWARD_NEO4J_URLS", "http://neo4j-steward-a-eu:8000")
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert "STEWARD_NEO4J_URLS" in str(stopped.value)


def test_the_real_policy_allows_steward_cypher(monkeypatch, tmp_path, real_opa):
    client, helper = build(monkeypatch, tmp_path, real_opa, fake_policy=False)
    with client:
        response = ask(helper)
    clock.unfreeze()
    assert response.status_code == 200, response.text

