"""Branch 45: query-api on a Neo4j slot (api/query-api.md 3, 4, 4.1 to 4.5, 5.1, 5.5, 10).
Level L1. Test ids: docs/test-plans/query-api.md, QRY-32 to QRY-50.

The supervisor of the Neo4j slot (branch 42) and the registry's membership route (branch 44) are
written in parallel: here they are strict stand-ins (FakeGraphSlot below, FakeRegistry of
conftest) that check what this service sends: the assertion addressed to the build's
graph_slot_identity, the session token with a slot audience (ontop-slot or graph-slot), the body
{template_id, build_id, parameters, timeout_seconds, deny (traversal and algorithm only)} with no
Cypher text and no platform value, and the exact body of the membership route. The compiled
templates with a Cypher form come from the compiler (branch 43): here they are fixtures in the
layout of generated-layout.md 7.5 and 7.13: a Cypher version of the slice template and one
template of each new kind. Cases that need the real slot or the real registry are L2/L3 and run
on integration/phase-h.
"""

from __future__ import annotations

import asyncio
import copy
import json
import re

import httpx
import pytest

from conftest import BUILD_ID, ReplayCache, new_id, verify_assertion
from ifp_common.envelope import verify_envelope
from ifp_common.session import SLOT_SESSION_AUDIENCES, verify_session_token

GRAPH_CAPS = {"graph_budget_seconds": 20, "algorithms_per_cell": 1, "algorithm_lock_wait_seconds": 3,
              "projection_max_nodes": 17728, "projection_max_relationships": 62520, "graph_calls_per_session": 4,
              "algorithm_calls_per_person_per_hour": 30}
RESTRICTED = "INS-GL-0042"
ENGINE = {"name": "neo4j", "version": "5.26.35", "gds": "2.13.16", "slot": "neo4j-slot-12", "seed": 42}
LOCK_SQL = "SELECT pg_try_advisory_xact_lock(hashtextextended(%s, 0))"


def code_of(response) -> str | None:
    if response.status_code < 400:
        return None
    return response.json()["error"]["code"]


def _scaled2(text: str) -> int:
    """A decimal of the record at the column's scale 2, as the import stores it."""
    from ifp_common.decimals import fixed, to_scaled

    return to_scaled(fixed(text, 2), 2)


SLICE_COLUMNS = ["exposure", "portfolio", "portfolio_name", "factor", "factor_name", "exposure_value",
                 "previous_value", "weekly_change", "_prov_source", "_prov_valid_from", "_prov_valid_to",
                 "_prov_known_at"]


def slice_rows(portfolio: str = "PRT-EU-M001") -> list[list]:
    """The slice's eight rows as the compiled Cypher returns them: ids, scaled decimals (scale 2)."""
    from conftest import SLICE_ROWS

    return [[f"FEX-{portfolio}-FAC-{code}", portfolio, "Mandate M-EU-001 portfolio", f"FAC-{code}", name,
             _scaled2(value), _scaled2(previous), _scaled2(change), "derived.factor_exposures", "2026-12-18", None,
             "2026-12-18T18:00:00Z"] for code, name, value, previous, change in SLICE_ROWS]


# ------------------------------------------------------------------ the stand-in of the Neo4j slot (branch 42)


class FakeGraphSlot:
    """POST /v1/run of a Neo4j slot supervisor (api/neo4j-supervisor.md, slot mode), as strict
    as the real one on what the query API must send. Answers `answers[template_id]` (status,
    body) or the columns and rows of `results[template_id]`; records every call (with its
    parameters and its deny list)."""

    def __init__(self, keys):
        self.keys = keys
        self.replay = ReplayCache()
        self.assignments = {"neo4j-slot-12": {"build_id": BUILD_ID}}
        self.results: dict[str, tuple[list, list]] = {"risk/factor_exposure_changes": (SLICE_COLUMNS, slice_rows())}
        self.answers: dict[str, tuple] = {}
        self.completion: dict[str, dict] = {}
        self.calls: list[dict] = []
        self.delay = 0.0
        self.confirm = True

    async def ahandler(self, request: httpx.Request) -> httpx.Response:
        """The transport's handler: a slow slot answers late without blocking the event loop."""
        if self.delay:
            await asyncio.sleep(self.delay)
        return self.handler(request)

    def handler(self, request: httpx.Request) -> httpx.Response:
        match = re.fullmatch(r"neo4j-slot-(\d{2})-eu", request.url.host)
        assert match, request.url.host
        identity = f"neo4j-slot-{match.group(1)}"
        assert request.url.path == "/v1/run" and request.method == "POST"
        caller = verify_assertion(request.headers.get("X-IFP-Assertion"), request.method, request.url.path,
                                  self.keys.keyset(), audience=identity, cell="eu", replay=self.replay)
        assert caller.identity in ("query-api", "systems-query")
        token = request.headers["Authorization"].split(" ", 1)[1]
        claims = verify_session_token(token, SLOT_SESSION_AUDIENCES, self.keys.keyset(), caller, cell="eu")
        body = json.loads(request.content)
        # checks 8 to 10 of the supervisor: no Cypher, no other key, no "_" parameter
        assert set(body) - {"deny"} == {"template_id", "build_id", "parameters", "timeout_seconds"}, body
        assert not {"query", "cypher", "statement"} & set(body)
        assert not any(name.startswith("_") for name in body["parameters"]), body["parameters"]
        assert isinstance(body["timeout_seconds"], int) and body["timeout_seconds"] >= 1
        self.calls.append(dict(body, identity=identity, aud=list(claims.aud)))
        assignment = self.assignments.get(identity)
        if assignment is None:
            return httpx.Response(503, json={"error": {"code": "slot_idle", "message": "x", "audit_ref": None}})
        if body["build_id"] != assignment["build_id"]:
            return httpx.Response(409, json={"error": {"code": "build_identity_mismatch", "message": "x",
                                                       "audit_ref": None}})
        if body["template_id"] in self.answers:
            status, answer = self.answers[body["template_id"]]
            return httpx.Response(status, json=answer)
        columns, rows = self.results.get(body["template_id"], ([], []))
        return httpx.Response(200, json={"columns": columns, "rows": rows,
                                         "completion": self.completion.get(body["template_id"]),
                                         "engine": dict(ENGINE, slot=identity), "generation": 17,
                                         "ended_confirmed": self.confirm},
                              headers={"X-IFP-Slot-Generation": "17"})


class FakePolicy:
    """The policy decision for the new kinds until integration/phase-h regenerates the bundle (the
    real opa of the image holds the old rules): records every input; decides the call caps as
    query.rego does (graph_call_cap_reached, which the client turns into 429)."""

    def __init__(self, caps: dict):
        self.caps = caps
        self.inputs: list[dict] = []
        self.skip_caps = False

    async def decide(self, opa_input: dict) -> str:
        from ifp_common.errors import IfpError

        from app import clients

        self.inputs.append(copy.deepcopy(opa_input))
        request = opa_input["request"]
        if request["kind"] in ("traversal", "algorithm") and not self.skip_caps:
            over = request["graph_calls_in_session"] >= self.caps["graph_calls_per_session"] or (
                request["kind"] == "algorithm"
                and request["algorithm_calls_by_person_last_hour"] >= self.caps["algorithm_calls_per_person_per_hour"])
            if over:
                raise IfpError(429, "graph_call_cap_reached", clients.GRAPH_CALL_CAP_MESSAGE)
        return "decision-" + new_id("x")

    async def aclose(self) -> None:
        pass


class SharedLocks:
    """PostgreSQL's advisory locks of one serving database, shared by every instance (query-api,
    systems-query, xregion-query): a transaction-scoped lock goes at rollback or close."""

    def __init__(self):
        self.holder = None
        self.statements: list[tuple] = []

    async def connect(self, creds):
        return FakeLockConnection(self, creds)


class FakeLockConnection:
    def __init__(self, locks: SharedLocks, creds: dict):
        assert creds["db"]["user"] == "r_" + creds["build_id"][2:] and creds["db"]["name"] == "serving"
        self.locks = locks

    async def execute(self, sql, params=None):
        self.locks.statements.append((sql, params))
        assert sql == LOCK_SQL
        got = self.locks.holder in (None, self)
        if got:
            self.locks.holder = self

        class Cursor:
            async def fetchone(self_inner):
                return (got,)
        return Cursor()

    async def rollback(self):
        if self.locks.holder is self:
            self.locks.holder = None

    async def close(self):
        await self.rollback()


# ------------------------------------------------------------------ the compiled templates (branch 43 fixtures)


def neo4j_templates(generated) -> None:
    """The risk contract with both forms (generated-layout.md 7.5), a stepwise traversal, a
    bounded traversal, two algorithms (communities; cosine on the FastRP vectors) and the deny
    expansion of 7.13."""
    contract = generated.contracts["risk"]
    for (name, _), template in generated.templates.items():
        if name == "risk":
            template.update(engines=["neo4j", "ontop"], deny=False, node_cap=None, size_rule=None, traversal=None,
                            algorithm=None,
                            cypher_parameters=[{"name": p["name"], "encoder": p["encoder"], "scale": None}
                                               for p in template.get("parameters", [])])
    generated.deny["risk"] = {"contract": "risk", "rounds": 2, "steps": [
        {"relation": "ifp:issuedBy", "deny": "subject",
         "sql": "SELECT src_id FROM e_issued_by WHERE dst_id = ANY($1::text[])"}]}
    common = {"contract": "risk", "identity_check": True, "aggregate": False, "engines": ["neo4j"], "deny": True,
              "platform_slots": ["_build_id", "_projection", "_wall_scope", "_region"], "version": "1.0.0",
              "cypher": "MATCH (_b:Build) RETURN 1", "size_rule": None}
    reach_result = {"columns": [{"name": "node", "type": "entity", "var": "node", "class": "instrument"},
                                {"name": "weight_sum", "type": "decimal", "scale": 1, "var": "weight_sum"}],
                    "statement": "{node} is reached at step {_step}.",
                    "subject": {"class": "ifp:Instrument", "label": "{node}", "var": "node"}}
    templates = {
        "exposure_reach": dict(common, operation="exposure_reach", kind="traversal", node_cap=5000,
                               traversal={"form": "stepwise", "seed": "start", "frontier_column": "node", "step": "x"},
                               parameters=[{"name": "start", "encoder": "entity", "class": "portfolio"},
                                           {"name": "min_weight", "encoder": "decimal", "required": False}],
                               cypher_parameters=[{"name": "start", "encoder": "entity", "scale": None},
                                                  {"name": "min_weight", "encoder": "decimal", "scale": 1}],
                               result=reach_result),
        "exposure_paths": dict(common, operation="exposure_paths", kind="traversal", node_cap=500,
                               traversal={"form": "bounded", "seed": "start", "frontier_column": "node", "step": "x"},
                               parameters=[{"name": "start", "encoder": "entity", "class": "portfolio"}],
                               cypher_parameters=[{"name": "start", "encoder": "entity", "scale": None}],
                               result=dict(reach_result, limit=500)),
        "issuer_communities": dict(common, operation="issuer_communities", kind="algorithm", cypher=None,
                                   node_cap=5000, size_rule={"max_nodes": 17728, "max_relationships": 62520},
                                   algorithm={"name": "louvain", "subgraph": "issuers", "parameters": {}},
                                   parameters=[], cypher_parameters=[],
                                   result={"columns": [{"name": "community", "type": "entity", "var": "community",
                                                        "class": "issuer"},
                                                       {"name": "member", "type": "entity", "var": "member",
                                                        "class": "issuer"},
                                                       {"name": "community_size", "type": "integer",
                                                        "var": "community_size"}],
                                           "limit": 500,
                                           "statement": "{member} belongs to the community of {community}.",
                                           "subject": {"class": "ifp:Issuer", "label": "{member}", "var": "member"}}),
        "similar_issuers": dict(common, operation="similar_issuers", kind="algorithm", cypher=None, node_cap=5000,
                                size_rule={"max_nodes": 17728, "max_relationships": 62520},
                                algorithm={"name": "cosine", "subgraph": "issuers", "parameters": {"k": 10}},
                                parameters=[{"name": "node", "encoder": "entity", "class": "issuer"}],
                                cypher_parameters=[{"name": "node", "encoder": "entity", "scale": None}],
                                result={"columns": [{"name": "similar", "type": "entity", "var": "similar",
                                                     "class": "issuer"},
                                                    {"name": "score", "type": "decimal", "scale": 3, "var": "score"}],
                                        "limit": 10, "statement": "{similar} is similar ({score}).",
                                        "subject": {"class": "ifp:Issuer", "label": "{similar}", "var": "similar"}}),
    }
    for name, template in templates.items():
        generated.templates[("risk", name)] = template
        contract["operations"].append({"name": name, "aggregate": False, "summary": name})
        properties = {p["name"]: {"type": "string", "pattern": "^[A-Za-z0-9._-]{1,64}$"} for p in template["parameters"]}
        schema = {"type": "object", "additionalProperties": False, "properties": properties,
                  "required": [p["name"] for p in template["parameters"] if p.get("required", True)]}
        generated.request_schemas[("risk", name)] = schema
        generated.tools["risk"].setdefault("tools", []).append({"name": name, "description": name,
                                                               "inputSchema": schema})


class Neo4jWorld:
    def __init__(self, instance):
        from app import algolock, graph
        from app.calls import CallCounter

        self.instance = instance
        rt = instance.rt
        neo4j_templates(rt.generated)
        rt.engines = {name: "ontop" for name in rt.generated.served}
        rt.engines["risk"] = "neo4j"
        rt.graph_caps = dict(GRAPH_CAPS)
        self.slot = FakeGraphSlot(instance.keys)
        rt.graph_slots = graph.GraphSlots("http://neo4j-slot-{nn}-eu:8000",
                                          transport=httpx.MockTransport(self.slot.ahandler))
        self.real_policy = rt.policy  # the real opa of the image (the old bundle until integration)
        self.policy = FakePolicy(rt.graph_caps)
        rt.policy = self.policy
        self.locks = SharedLocks()
        self.clock = [1000.0]
        self.slept: list[float] = []

        async def sleep(seconds):
            self.slept.append(seconds)
            self.clock[0] += seconds

        rt.algorithm_lock = algolock.AlgorithmLock(cell="eu", wait_seconds=3, connect=self.locks.connect, sleep=sleep,
                                                   clock=lambda: self.clock[0])
        rt.graph_calls = CallCounter(clock=lambda: self.clock[0])
        self.deny_reads: list[dict] = []

        async def deny_expansion(creds, document, restricted):
            self.deny_reads.append({"build_id": creds["build_id"], "document": document,
                                    "restricted": sorted(restricted)})
            expanded = set(restricted)
            if RESTRICTED in restricted:
                expanded |= {"INS-GL-0042-BOND"}
            return sorted(expanded)

        instance.build_db.deny_expansion = deny_expansion
        build = instance.registry.builds[("risk", "eu-m001", "latest")]
        build["graph_slot_no"], build["graph_slot_identity"] = 12, "neo4j-slot-12"

    def ask(self, operation="factor_exposure_changes", body=None, **kw):
        return self.instance.ask(operation, body, **kw)


@pytest.fixture
def neo(instance):
    return Neo4jWorld(instance)


def closed(neo) -> dict:
    return neo.instance.audit.of_type("query.closed")[-1]


def closed_of(instance) -> dict:
    return instance.audit.of_type("query.closed")[-1]["fields"]


# ------------------------------------------------------------------ QRY-32 the engine switch


def test_qry_32_the_topology_switches_every_agent_contract(agents_env):
    """The topology's environment after branch 52: every agent contract on neo4j (N1); a contract
    without its setting would be on ontop."""
    from conftest import _fresh_app_modules

    _fresh_app_modules()
    from app import startup
    from app.config import load_settings

    settings = load_settings()
    engines, caps = startup.read_engines(settings, startup.read_generated(settings))
    assert engines.pop("research") == "neo4j" and engines.pop("risk") == "neo4j" and caps is not None
    assert engines.pop("client") == "neo4j" and engines.pop("trading") == "neo4j"
    assert engines.pop("ops") == "neo4j" and engines == {}
    assert startup.read_engines(settings, startup.read_generated(settings),
                                environ={"QUERY_ENGINE_RESEARCH": "neo4j"})[0]["ops"] == "ontop"


def test_qry_32_every_contract_defaults_to_ontop_and_answers_as_before(instance):
    """Also QRY-33 in small: on ontop the slice answers as before, with the fields of branch 45
    (engine ontop, completion null, marks [], walls null). The Ontop world sets Risk, Client, Trading and Ops on ontop
    (conftest.instance); Research is on neo4j (branch 47), so the graph caps are read; every other
    contract is unset and on ontop."""
    assert instance.rt.engines.pop("research") == "neo4j"
    assert set(instance.rt.engines.values()) == {"ontop"} and instance.rt.graph_caps is not None
    response = instance.ask()
    assert response.status_code == 200 and instance.slot.queries          # the Ontop slot answered
    body = response.json()["body"]
    assert body["engine"] == {"name": "ontop", "version": "5.5.0", "gds": None, "slot": "ontop-slot-03", "seed": None}
    assert body["completion"] is None
    assert all(f["marks"] == [] and f["provenance"]["walls"] is None for f in body["facts"])
    assert closed_of(instance)["engine"] == "ontop" and closed_of(instance)["slot_identity"] == "ontop-slot-03"


def test_qry_32_engine_settings():
    from app import engine

    assert engine.variable("risk") == "QUERY_ENGINE_RISK"
    assert engine.variable("sys-sample-dashboard") == "QUERY_ENGINE_SYS_SAMPLE_DASHBOARD"
    engines, unused = engine.read_engines({"QUERY_ENGINE_RISK": "neo4j", "QUERY_ENGINE_OPS": "ontop",
                                           "QUERY_ENGINE_STEWARD": "neo4j", "QUERY_ENGINE_GHOST": "ontop",
                                           "QUERY_ENGINE": "ontop"}, ["risk", "ops", "client"])
    assert engines == {"risk": "neo4j", "ops": "ontop", "client": "ontop"} and unused == ["QUERY_ENGINE_GHOST"]
    engines, _ = engine.read_engines({"QUERY_ENGINE_SYS_SAMPLE_DASHBOARD": "neo4j"}, ["sys-sample-dashboard"])
    assert engines == {"sys-sample-dashboard": "neo4j"}
    with pytest.raises(engine.EngineProblem):
        engine.read_engines({"QUERY_ENGINE_RISK": "sparql"}, ["risk"])
    with pytest.raises(engine.EngineProblem) as no_cypher:
        engine.check_templates({"risk": "neo4j"}, {("risk", "a"): {"kind": "graph", "engines": ["ontop"]}})
    assert no_cypher.value.code == 2
    with pytest.raises(engine.EngineProblem) as neo4j_only:
        engine.check_templates({"risk": "ontop"}, {("risk", "a"): {"kind": "traversal", "engines": ["neo4j"]}})
    assert neo4j_only.value.code == 2
    engine.check_templates({"risk": "neo4j"}, {("risk", "a"): {"kind": "traversal", "engines": ["neo4j"]}})


def test_qry_32_the_start_refuses_a_contract_on_neo4j_without_cypher_templates(agents_env, tmp_path, monkeypatch,
                                                                               capsys):
    from conftest import KeyVolume, _fresh_app_modules

    KeyVolume(str(tmp_path / "keys"))
    monkeypatch.setenv("QUERY_ENGINE_RISK", "neo4j")
    _fresh_app_modules()
    from app import startup
    from app.config import load_settings
    from app.startup import StartProblem, build_runtime

    # Since branch 49 every Risk template has its Cypher form: one is given the engines of a
    # template without it (only ontop), the case this rule is for.
    real_read_generated = startup.read_generated

    def one_template_without_cypher(*args, **kwargs):
        generated = real_read_generated(*args, **kwargs)
        key = min(key for key in generated.templates if key[0] == "risk")
        generated.templates[key] = dict(generated.templates[key], engines=["ontop"])
        return generated

    monkeypatch.setattr(startup, "read_generated", one_template_without_cypher)
    with pytest.raises(StartProblem) as stopped:
        build_runtime(load_settings())
    assert stopped.value.code == 2 and "QUERY_ENGINE_RISK" in stopped.value.message
    assert "template_engine_missing" in capsys.readouterr().out
    monkeypatch.setenv("QUERY_ENGINE_RISK", "sparql")
    with pytest.raises(SystemExit) as wrong:
        build_runtime(load_settings())
    assert "QUERY_ENGINE_RISK" in str(wrong.value)


def test_qry_32_the_start_reads_the_graph_caps_and_the_deny_expansion(agents_env):
    from conftest import _fresh_app_modules

    _fresh_app_modules()
    from app import startup
    from app.config import load_settings

    settings = load_settings()
    generated = startup.read_generated(settings)
    neo4j_templates(generated)
    generated.policy["ifp"]["caps"].update(GRAPH_CAPS)
    # Research's traversal and algorithm templates run on Neo4j only (branch 47 switched it).
    on_neo4j = {"QUERY_ENGINE_RISK": "neo4j", "QUERY_ENGINE_RESEARCH": "neo4j"}
    engines, caps = startup.read_engines(settings, generated, environ=on_neo4j)
    assert engines["risk"] == "neo4j" and caps == GRAPH_CAPS
    del generated.policy["ifp"]["caps"]["graph_budget_seconds"]
    with pytest.raises(SystemExit) as stopped:
        startup.read_engines(settings, generated, environ=on_neo4j)
    assert "graph_budget_seconds" in str(stopped.value)
    generated.policy["ifp"]["caps"].update(GRAPH_CAPS)
    generated.deny["risk"]["steps"][0]["sql"] = "SELECT 1"                 # no parameter: refused
    with pytest.raises(SystemExit) as stopped:
        startup.read_engines(settings, generated, environ=on_neo4j)
    assert "graph/deny/risk.json" in str(stopped.value)
    del generated.deny["risk"]
    with pytest.raises(SystemExit):
        startup.read_engines(settings, generated, environ=on_neo4j)
    # on ontop the caps are not needed (the stack answers as before without them): a release
    # without Neo4j-only templates, every contract unset
    lookups_only = startup.read_generated(settings)
    lookups_only.templates = {key: template for key, template in lookups_only.templates.items()
                              if template.get("kind", "graph") == "graph"}
    assert startup.read_engines(settings, lookups_only, environ={})[1] is None
    # and the release as it is refuses to start with Research left on ontop (exit 2)
    with pytest.raises(SystemExit) as stopped:
        startup.read_engines(settings, startup.read_generated(settings), environ={})
    assert stopped.value.code == 2 and "QUERY_ENGINE_RESEARCH" in stopped.value.message


def test_qry_32_the_graph_slot_address_default_and_its_check(agents_env, monkeypatch):
    from conftest import _fresh_app_modules

    _fresh_app_modules()
    from app.config import load_settings

    assert load_settings().graph_slot_url_template == "http://neo4j-slot-{nn}-eu:8000"
    monkeypatch.setenv("GRAPH_SLOT_URL_TEMPLATE", "http://neo4j-slot-eu:8000")
    with pytest.raises(SystemExit):
        load_settings()


# ------------------------------------------------------------------ QRY-34, QRY-35: look-ups and decimals


def test_qry_34_a_look_up_on_neo4j_the_request_the_slot_receives(neo):
    response = neo.ask()
    assert response.status_code == 200, response.text
    assert neo.instance.slot.queries == []                       # nothing reached an Ontop slot (no ASK)
    assert neo.instance.build_db.reads == [BUILD_ID]             # the SQL probe on staging, as the build's reader
    call = neo.slot.calls[0]
    assert call["identity"] == "neo4j-slot-12"                   # the assertion's aud: graph_slot_identity
    assert call["template_id"] == "risk/factor_exposure_changes" and call["build_id"] == BUILD_ID
    assert call["parameters"] == {"portfolio": "PRT-EU-M001"}    # bound; no platform value
    assert "deny" not in call                                    # a look-up gets no deny
    assert call["timeout_seconds"] == neo.instance.rt.settings.query_timeout_seconds
    body = response.json()["body"]
    assert body["kind"] == "graph" and body["engine"] == ENGINE and body["completion"] is None
    assert all(f["marks"] == [] and f["provenance"]["walls"] is None for f in body["facts"])


def test_qry_34_the_slice_on_neo4j_gives_the_same_facts_as_on_ontop(instance):
    """PAR-05 in small, with the parity harness (tests/parity/parity.py): the fixture Cypher
    version of the slice template; the real policy engine (a look-up keeps the kind template)."""
    import parity  # tests/parity/parity.py, copied next to the tests by the test stage

    token, claims = instance.session()
    ontop = instance.ask(token=token, claims=claims)
    world = Neo4jWorld(instance)
    instance.rt.policy = world.real_policy
    token, claims = instance.session()
    neo4j = instance.ask(token=token, claims=claims)
    assert ontop.status_code == 200 and neo4j.status_code == 200, neo4j.text
    assert parity.compare_envelopes(ontop.json(), neo4j.json()) == []
    changes = [f["values"]["weekly_change"] for f in neo4j.json()["body"]["facts"]]
    assert changes[0] == "-0.12" and changes[-1] == "0.00"       # MOMENTUM first, TERM last


def test_qry_34_an_altered_identity_row_is_refused_before_the_slot(neo):
    neo.instance.build_db.identity[BUILD_ID] = [(BUILD_ID, "risk", "eu-m002", "EU")]
    response = neo.ask()
    assert response.status_code == 409 and code_of(response) == "build_identity_mismatch"
    assert neo.slot.calls == []


def test_qry_34_a_build_without_a_neo4j_slot_is_unavailable_never_the_other_engine(neo):
    neo.instance.registry.builds[("risk", "eu-m001", "latest")]["graph_slot_no"] = None
    response = neo.ask()
    assert response.status_code == 503 and code_of(response) == "build_unavailable"
    assert neo.instance.slot.queries == []


@pytest.mark.parametrize("operation, body", [("semantic_search", {"text": "Halcyon"}),
                                             ("series_at", {"series": "EOD-INS-GL-0001", "limit": 1})])
def test_qry_34_a_platform_operation_of_a_contract_on_neo4j_needs_no_ontop_slot(neo, operation, body):
    """A switched contract's build holds a Neo4j slot and no Ontop slot (registry-api.md 3, the two
    pools). semantic_search and series_at read the build's tables as its reader and use no slot
    (4.1), so the build resolves with the contract's engine, never the Ontop default: found by the
    integration gate (Research's series_at refused build_unavailable)."""
    build = neo.instance.registry.builds[("risk", "eu-m001", "latest")]
    build["slot_no"], build["slot_identity"] = None, None
    response = neo.ask(operation, body)
    assert response.status_code == 200, response.text
    assert neo.instance.slot.queries == [] and neo.slot.calls == []


def test_qry_34_a_platform_operation_on_neo4j_without_its_neo4j_slot_is_unavailable(neo):
    neo.instance.registry.builds[("risk", "eu-m001", "latest")]["graph_slot_no"] = None
    response = neo.ask("series_at", {"series": "EOD-INS-GL-0001", "limit": 1})
    assert response.status_code == 503 and code_of(response) == "build_unavailable"


def test_qry_34_a_re_pointed_slot_is_asked_once_more_then_refused(neo):
    neo.slot.assignments["neo4j-slot-12"]["build_id"] = "b_" + "9" * 32
    response = neo.ask()
    assert response.status_code == 409 and code_of(response) == "build_identity_mismatch"
    assert len(neo.slot.calls) == 2
    assert closed(neo)["outcome"] == "error"


@pytest.mark.parametrize("value", ["PRT EU", 'x"}) MATCH (n) DETACH DELETE n //', "", "a" * 65])
def test_qry_34_a_value_the_encoder_refuses_never_reaches_the_slot(neo, value):
    response = neo.ask(body={"portfolio": value})
    assert response.status_code == 422 and code_of(response) == "validation_failed"
    assert neo.slot.calls == []


def test_qry_35_decimals_restored_parameters_scaled(neo):
    neo.slot.results["risk/exposure_reach"] = (["node", "weight_sum", "_step"],
                                               [["INS-GL-0001", 45, 1], ["INS-GL-0002", -12, 2], ["INS-GL-0003", 0, 3],
                                                ["INS-GL-0004", 3740, 3]])
    response = neo.ask("exposure_reach", {"start": "PRT-EU-M001", "min_weight": "3.0"})
    assert response.status_code == 200, response.text
    assert neo.slot.calls[0]["parameters"]["min_weight"] == 30                # bound at scale 1
    values = [f["values"]["weight_sum"] for f in response.json()["body"]["facts"]]
    assert values == ["4.5", "-1.2", "0.0", "374.0"]
    assert response.json()["body"]["facts"][1]["statement"] == "INS-GL-0002 is reached at step 2."
    neo.slot.calls.clear()
    response = neo.ask("exposure_reach", {"start": "PRT-EU-M001", "min_weight": "922337203685477580.8"})
    assert response.status_code == 422 and neo.slot.calls == []              # beyond the int64 range
    response = neo.ask("exposure_reach", {"start": "PRT-EU-M001", "min_weight": "4.55"})
    assert response.status_code == 422 and neo.slot.calls == []              # not exact at scale 1


@pytest.mark.parametrize("bad", ["4.5", 4.5, True])
def test_qry_35_a_decimal_that_is_not_a_scaled_integer_refuses_the_answer(neo, bad):
    neo.slot.results["risk/exposure_reach"] = (["node", "weight_sum"], [["INS-GL-0001", bad]])
    response = neo.ask("exposure_reach", {"start": "PRT-EU-M001"})
    assert response.status_code == 500 and code_of(response) == "internal_error"


# ------------------------------------------------------------------ QRY-36 traversals


def test_qry_36_a_traversal_that_completes(neo):
    neo.slot.results["risk/exposure_reach"] = (["node", "weight_sum", "_step", "_prov_walls"],
                                               [["INS-GL-0001", 21, 1, ["M-EU-001"]]])
    neo.slot.completion["risk/exposure_reach"] = {"state": "complete", "reason": None, "steps_reached": 2}
    response = neo.ask("exposure_reach", {"start": "PRT-EU-M001"})
    assert response.status_code == 200, response.text
    body = response.json()["body"]
    assert body["kind"] == "traversal" and body["completion"] == {"state": "complete", "reason": None, "steps_reached": 2}
    fact = body["facts"][0]
    assert fact["marks"] == ["derived"] and fact["provenance"]["walls"] == ["M-EU-001"]
    assert neo.slot.calls[0]["timeout_seconds"] == 20 and "deny" in neo.slot.calls[0]
    verify_envelope(response.json(), neo.instance.rt.keyset, signer="query-api")


@pytest.mark.parametrize("reason,statement", [("budget", "Stopped at the budget, 3 steps reached."),
                                              ("node_cap", "Stopped at the node cap, 3 steps reached.")])
def test_qry_36_a_stopped_traversal_says_how_many_steps_were_reached(neo, reason, statement):
    neo.slot.results["risk/exposure_reach"] = (["node", "weight_sum", "_step"], [["INS-GL-0001", 21, 1],
                                                                                  ["INS-GL-0002", 22, 2]])
    neo.slot.completion["risk/exposure_reach"] = {"state": "stopped", "reason": reason, "steps_reached": 3}
    response = neo.ask("exposure_reach", {"start": "PRT-EU-M001"})
    assert response.status_code == 200
    body = response.json()["body"]
    assert body["completion"]["state"] == "stopped" and body["completion"]["reason"] == reason
    last = body["facts"][-1]
    assert len(body["facts"]) == 3 and last["statement"] == statement
    assert last["subject"] == {"class": None, "id": None, "label": None} and last["marks"] == [] and last["values"] == {}
    assert last["fact_id"] == body["envelope_id"] + ":3"
    fields = closed(neo)["fields"]
    assert fields["completion_state"] == "stopped" and fields["steps_reached"] == 3


def test_qry_36_a_bounded_traversal_over_its_budget_gives_no_partial_result(neo):
    neo.slot.answers["risk/exposure_paths"] = (409, {"error": {"code": "operation_budget_spent", "message": "x",
                                                               "audit_ref": None}})
    response = neo.ask("exposure_paths", {"start": "PRT-EU-M001"})
    assert response.status_code == 409 and code_of(response) == "operation_budget_spent"
    assert "body" not in response.json()


# ------------------------------------------------------------------ QRY-37 algorithms, QRY-38 the lock (small)


def test_qry_37_communities_under_the_cells_lock_released_after_the_confirmation(neo):
    neo.slot.results["risk/issuer_communities"] = (
        ["community", "member", "community_size", "_prov_walls"],
        [["ISS-GL-0001", "ISS-GL-0001", 2, ["M-EU-001"]], ["ISS-GL-0001", "ISS-GL-0007", 2, []]])
    response = neo.ask("issuer_communities", {})
    assert response.status_code == 200, response.text
    body = response.json()["body"]
    assert body["kind"] == "algorithm" and body["completion"] is None
    assert [f["values"]["community"] for f in body["facts"]] == ["ISS-GL-0001", "ISS-GL-0001"]
    assert [f["marks"] for f in body["facts"]] == [["derived"], ["derived"]]
    assert [f["provenance"]["walls"] for f in body["facts"]] == [["M-EU-001"], []]
    assert neo.locks.holder is None                                          # released: confirmed
    assert neo.locks.statements[0] == (LOCK_SQL, ("ifp.algorithm.eu",))
    fields = closed(neo)["fields"]
    assert fields["caps"] == {"budget_seconds": 20, "node_cap": 5000,
                              "size_rule": {"max_nodes": 17728, "max_relationships": 62520}}


def test_qry_37_413_algorithm_too_large_and_409_operation_budget_spent(neo):
    neo.slot.answers["risk/issuer_communities"] = (413, {"error": {"code": "algorithm_too_large", "message": "x",
                                                                   "audit_ref": None}})
    response = neo.ask("issuer_communities", {})
    assert response.status_code == 413 and code_of(response) == "algorithm_too_large"
    neo.slot.answers["risk/issuer_communities"] = (409, {"error": {"code": "operation_budget_spent", "message": "x",
                                                                   "audit_ref": None}})
    response = neo.ask("issuer_communities", {})
    assert response.status_code == 409 and code_of(response) == "operation_budget_spent"
    assert "body" not in response.json()
    assert neo.locks.holder is None                                          # error answers confirm the end
    assert closed(neo)["outcome"] == "refused" and closed(neo)["reason_code"] == "operation_budget_spent"


class OtherInstance:
    """Another query API instance of the cell (systems-query) holding the algorithm lock."""

    def __init__(self, locks):
        self.connection = FakeLockConnection(locks, {"build_id": "b_" + "2" * 32,
                                                     "db": {"user": "r_" + "2" * 32, "name": "serving"}})

    async def take(self):
        await self.connection.execute(LOCK_SQL, ("ifp.algorithm.eu",))

    async def release(self):
        await self.connection.rollback()


def test_qry_38_in_small_two_algorithms_at_once_one_waits_then_429(neo):
    other = OtherInstance(neo.locks)
    asyncio.run(other.take())
    response = neo.ask("issuer_communities", {})
    assert response.status_code == 429 and code_of(response) == "algorithm_busy"
    assert neo.slot.calls == []
    assert 2.9 <= sum(neo.slept) <= 3.0                                      # tried every 100 ms for 3 s
    asyncio.run(other.release())
    neo.slept.clear()
    assert neo.ask("issuer_communities", {}).status_code == 200 and neo.slept == []


def test_qry_38_without_a_confirmation_the_lock_is_held_until_the_slots_limits_passed(neo):
    neo.slot.confirm = False                                                 # a 200 without ended_confirmed
    lock = neo.instance.rt.algorithm_lock
    waits = []

    async def wait(seconds):
        waits.append(seconds)
        await asyncio.sleep(3600)                                            # stays pending for the test

    lock.sleep = wait
    response = neo.ask("issuer_communities", {})
    assert response.status_code == 503 and code_of(response) == "build_unavailable"
    assert neo.locks.holder is not None and lock.pending
    assert waits == [40.0]                                                   # 20 + 5 + 10 + 5


def test_qry_38_the_lock_unit_rules():
    from ifp_common.errors import IfpError

    from app.algolock import AlgorithmLock

    locks = SharedLocks()
    now = [0.0]

    async def sleep(seconds):
        now[0] += seconds

    async def scenario():
        lock = AlgorithmLock(cell="eu", wait_seconds=3, connect=locks.connect, sleep=sleep, clock=lambda: now[0])
        creds = {"build_id": BUILD_ID, "db": {"user": "r_" + BUILD_ID[2:], "name": "serving"}}
        held = await lock.acquire(creds)
        assert locks.holder is not None
        await held.release(confirmed=True, hold_until=99)
        assert locks.holder is None
        held = await lock.acquire(creds)
        await held.release(confirmed=False, hold_until=now[0] + 40)
        assert locks.holder is not None and lock.pending
        await asyncio.gather(*lock.pending)
        assert locks.holder is None and now[0] >= 40

        async def broken(creds):
            raise OSError("refused")

        with pytest.raises(IfpError) as refused:
            await AlgorithmLock(cell="eu", connect=broken).acquire(creds)
        assert refused.value.code == "build_unavailable"                     # never "busy"

    asyncio.run(scenario())


# ------------------------------------------------------------------ QRY-39 derived_withheld


def test_qry_39_an_embedding_answer_on_a_build_that_holds_a_restricted_entity(neo):
    neo.instance.registry.restricted = [{"id": RESTRICTED, "class": "ifp:Issuer"}]
    neo.instance.registry.membership[BUILD_ID] = True
    response = neo.ask("similar_issuers", {"node": "ISS-GL-0001"})
    assert response.status_code == 409 and code_of(response) == "derived_withheld"
    assert neo.instance.registry.membership_asked == [[BUILD_ID]] and neo.slot.calls == []
    neo.instance.registry.membership[BUILD_ID] = None                       # no record: fail closed
    assert code_of(neo.ask("similar_issuers", {"node": "ISS-GL-0001"})) == "derived_withheld"
    # after the restriction is removed the registry answers false
    neo.instance.registry.restricted = []
    neo.instance.registry.membership[BUILD_ID] = False
    neo.slot.results["risk/similar_issuers"] = (["similar", "score"], [["ISS-GL-0007", 912]])
    response = neo.ask("similar_issuers", {"node": "ISS-GL-0001"})
    assert response.status_code == 200, response.text
    fact = response.json()["body"]["facts"][0]
    assert fact["values"]["score"] == "0.912" and fact["marks"] == ["derived", "model-derived"]


def test_qry_39_a_reach_and_communities_keep_answering_while_restricted_without_the_entity(neo):
    neo.instance.registry.restricted = [{"id": RESTRICTED, "class": "ifp:Issuer"}]
    neo.instance.registry.membership[BUILD_ID] = True
    neo.slot.results["risk/exposure_reach"] = (["node", "weight_sum"], [["INS-GL-0001", 21]])
    assert neo.ask("exposure_reach", {"start": "PRT-EU-M001"}).status_code == 200
    assert neo.ask("issuer_communities", {}).status_code == 200
    assert all(call["deny"] == sorted([RESTRICTED, "INS-GL-0042-BOND"]) for call in neo.slot.calls)
    assert neo.deny_reads[0]["document"] == neo.instance.rt.generated.deny["risk"]
    assert neo.instance.registry.membership_asked == []                     # only the embedding answer asks


# ------------------------------------------------------------------ QRY-40 restriction_check


def test_qry_40_restriction_check_on_stored_envelopes_of_a_retired_build(neo):
    instance = neo.instance
    neo.slot.results["risk/similar_issuers"] = (["similar", "score"], [["ISS-GL-0007", 912], ["ISS-GL-0008", 803]])
    neo.slot.results["risk/exposure_reach"] = (["node", "weight_sum"], [["INS-GL-0001", 21]])
    token, claims = instance.session()
    embedding = instance.ask("similar_issuers", {"node": "ISS-GL-0001"}, token=token, claims=claims).json()
    derived = instance.ask("exposure_reach", {"start": "PRT-EU-M001"}, token=token, claims=claims).json()
    lookup = instance.ask(token=token, claims=claims).json()
    # a restriction is entered afterwards; the (retired) build held the entity
    instance.registry.restricted = [{"id": RESTRICTED, "class": "ifp:Issuer"}]
    instance.registry.last_change = "2099-01-01T00:00:00Z"
    instance.registry.membership[BUILD_ID] = True
    response = instance("ask-service", "POST", "/v1/_platform/restriction_check",
                        json={"envelopes": [embedding, derived, lookup]}, bearer=token)
    assert response.status_code == 200, response.text
    expected = {f["fact_id"] for f in embedding["body"]["facts"]} | {f["fact_id"] for f in derived["body"]["facts"]}
    assert set(response.json()["restricted_fact_ids"]) == expected          # the look-up's facts stay
    assert instance.registry.membership_asked[-1] == [BUILD_ID]             # one call for the stored envelopes
    # a build without a membership record: its marked facts are listed (fail closed)
    instance.registry.membership[BUILD_ID] = None
    response = instance("ask-service", "POST", "/v1/_platform/restriction_check",
                        json={"envelopes": [embedding, derived]}, bearer=token)
    assert set(response.json()["restricted_fact_ids"]) == expected
    # the build does not hold it: nothing of the marked facts is listed
    instance.registry.membership[BUILD_ID] = False
    response = instance("ask-service", "POST", "/v1/_platform/restriction_check",
                        json={"envelopes": [embedding, derived]}, bearer=token)
    assert response.json()["restricted_fact_ids"] == []


def test_qry_40_a_derived_fact_issued_after_the_restriction_stays(neo):
    instance = neo.instance
    instance.registry.restricted = [{"id": RESTRICTED, "class": "ifp:Issuer"}]
    instance.registry.last_change = "2000-01-01T00:00:00Z"                  # before the envelope
    instance.registry.membership[BUILD_ID] = True
    neo.slot.results["risk/exposure_reach"] = (["node", "weight_sum"], [["INS-GL-0001", 21]])
    token, claims = instance.session()
    derived = instance.ask("exposure_reach", {"start": "PRT-EU-M001"}, token=token, claims=claims).json()
    response = instance("ask-service", "POST", "/v1/_platform/restriction_check", json={"envelopes": [derived]},
                        bearer=token)
    assert response.status_code == 200 and response.json()["restricted_fact_ids"] == []


# ------------------------------------------------------------------ QRY-41 (small), QRY-42, QRY-43


def test_qry_41_in_small_the_deny_list_never_leaves_the_request(neo, capsys):
    neo.instance.registry.restricted = [{"id": RESTRICTED, "class": "ifp:Issuer"}]
    neo.slot.results["risk/exposure_reach"] = (["node", "weight_sum"], [["INS-GL-0001", 21]])
    assert neo.ask("exposure_reach", {"start": "PRT-EU-M001"}).status_code == 200
    neo.slot.answers["risk/issuer_communities"] = (413, {"error": {"code": "algorithm_too_large", "message": "x",
                                                                   "audit_ref": None}})
    neo.ask("issuer_communities", {})
    assert "INS-GL-0042-BOND" in neo.slot.calls[0]["deny"]
    out = capsys.readouterr().out
    trail = json.dumps(neo.instance.audit.events)
    for secret in ("INS-GL-0042-BOND", "throw-away"):
        assert secret not in out and secret not in trail


def test_qry_42_call_caps_per_session_and_per_person(neo):
    token, claims = neo.instance.session()
    for _ in range(GRAPH_CAPS["graph_calls_per_session"]):
        assert neo.ask("exposure_reach", {"start": "PRT-EU-M001"}, token=token, claims=claims).status_code == 200
    sent = len(neo.slot.calls)
    response = neo.ask("exposure_reach", {"start": "PRT-EU-M001"}, token=token, claims=claims)
    assert response.status_code == 429 and code_of(response) == "graph_call_cap_reached"
    assert len(neo.slot.calls) == sent                                       # no slot call
    counts = [(i["request"]["kind"], i["request"]["graph_calls_in_session"],
               i["request"]["algorithm_calls_by_person_last_hour"]) for i in neo.policy.inputs]
    assert counts == [("traversal", n, 0) for n in range(5)]
    # refused at step 12a too, when the policy (an older bundle) let it through
    neo.policy.skip_caps = True
    response = neo.ask("exposure_reach", {"start": "PRT-EU-M001"}, token=token, claims=claims)
    assert response.status_code == 429 and len(neo.slot.calls) == sent
    # algorithms per person and hour, across sessions
    neo.policy.skip_caps = False
    neo.instance.rt.graph_caps["algorithm_calls_per_person_per_hour"] = 2
    sub = "person:" + new_id("p")
    for _ in range(2):
        other, other_claims = neo.instance.session(sub=sub)
        assert neo.ask("issuer_communities", {}, token=other, claims=other_claims).status_code == 200
    other, other_claims = neo.instance.session(sub=sub)
    response = neo.ask("issuer_communities", {}, token=other, claims=other_claims)
    assert response.status_code == 429 and code_of(response) == "graph_call_cap_reached"
    assert neo.policy.inputs[-1]["request"]["algorithm_calls_by_person_last_hour"] == 2
    neo.clock[0] += 3600                                                     # an hour later
    other, other_claims = neo.instance.session(sub=sub)
    assert neo.ask("issuer_communities", {}, token=other, claims=other_claims).status_code == 200
    # a look-up carries no counts
    neo.ask()
    assert set(neo.policy.inputs[-1]["request"]) == {"contract", "operation", "kind", "surface", "all_walls"}


def test_qry_43_a_look_up_on_neo4j_after_a_restriction_keeps_the_output_filter(neo):
    neo.instance.registry.restricted = [{"class": "ifp:RiskFactor", "id": "FAC-MOMENTUM"}]
    response = neo.ask()
    assert response.status_code == 200
    facts = response.json()["body"]["facts"]
    assert len(facts) == 7 and all(f["values"]["factor"] != "FAC-MOMENTUM" for f in facts)
    assert "deny" not in neo.slot.calls[0]


@pytest.mark.xfail(strict=True, reason="expected to fail until integration/phase-h regenerates the policy bundle "
                                       "(query.rego of branch 45: the kinds traversal and algorithm)")
def test_the_real_policy_engine_allows_a_traversal(neo):
    neo.instance.rt.policy = neo.real_policy
    response = neo.ask("exposure_reach", {"start": "PRT-EU-M001"})
    assert response.status_code == 200


# ------------------------------------------------------------------ QRY-50 the receipt fields


def test_qry_50_the_receipt_fields_of_a_look_up_a_traversal_and_an_algorithm(neo):
    neo.instance.registry.restricted = [{"id": RESTRICTED, "class": "ifp:Issuer"}]
    neo.ask()
    look_up = closed(neo)["fields"]
    neo.slot.completion["risk/exposure_reach"] = {"state": "complete", "reason": None, "steps_reached": 4}
    neo.ask("exposure_reach", {"start": "PRT-EU-M001", "min_weight": "4.5"})
    traversal = closed(neo)["fields"]
    neo.ask("issuer_communities", {})
    algorithm = closed(neo)["fields"]
    for fields in (look_up, traversal, algorithm):
        assert (fields["engine"], fields["engine_version"], fields["gds_version"], fields["slot_identity"],
                fields["seed"]) == ("neo4j", "5.26.35", "2.13.16", "neo4j-slot-12", 42)
    assert look_up["completion_state"] is None and look_up["caps"]["budget_seconds"] == 20
    assert (traversal["completion_state"], traversal["steps_reached"]) == ("complete", 4)
    assert traversal["kind"] == "traversal" and algorithm["kind"] == "algorithm"
    assert algorithm["caps"]["size_rule"] == {"max_nodes": 17728, "max_relationships": 62520}
    text = json.dumps([look_up, traversal, algorithm])
    for secret in ("PRT-EU-M001", "4.5", RESTRICTED, "INS-GL-0042-BOND"):
        assert secret not in text


# ------------------------------------------------------------------ the session audiences, the slot's refusals, MCP


def test_a_session_with_the_new_slot_audience_only_is_accepted_by_the_slot(neo):
    token, claims = neo.instance.session(aud=["query-api", "llm-gateway", "graph-slot", "catalog-api", "audit-service"])
    response = neo.ask(token=token, claims=claims)
    assert response.status_code == 200, response.text
    assert "graph-slot" in neo.slot.calls[0]["aud"] and "ontop-slot" not in neo.slot.calls[0]["aud"]


@pytest.mark.parametrize("status,code,expected", [
    (503, "slot_idle", (503, "build_unavailable")), (503, "slot_loading", (503, "build_unavailable")),
    (503, "slot_not_ready", (503, "build_unavailable")), (503, "run_unconfirmed", (503, "build_unavailable")),
    (502, "neo4j_error", (503, "build_unavailable")), (404, "template_not_found", (503, "build_unavailable")),
    (422, "cypher_not_accepted", (503, "build_unavailable")), (413, "result_too_large", (503, "build_unavailable")),
    (504, "query_timeout", (504, "query_timeout")), (422, "validation_failed", (500, "internal_error")),
    (401, "session_expired", (401, "session_expired")),
])
def test_step_13_the_slots_refusals_become_the_codes_of_this_service(neo, status, code, expected):
    neo.slot.answers["risk/factor_exposure_changes"] = (status, {"error": {"code": code, "message": "x",
                                                                           "audit_ref": None}})
    response = neo.ask()
    assert (response.status_code, code_of(response)) == expected


def test_a_traversal_as_an_mcp_tool_runs_the_same_steps(neo):
    neo.slot.results["risk/exposure_reach"] = (["node", "weight_sum"], [["INS-GL-0001", 21]])
    response = neo.instance.call_tool("exposure_reach", {"start": "PRT-EU-M001"})
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    envelope = result.get("structuredContent") or json.loads(result["content"][0]["text"])
    assert envelope["body"]["kind"] == "traversal" and envelope["body"]["operation"]["surface"] == "mcp"
    assert neo.slot.calls[0]["template_id"] == "risk/exposure_reach"


def test_the_deny_expansion_runs_the_steps_rounds_times_on_staging():
    """clients.BuildDb.deny_expansion (generated-layout.md 7.13) with a stand-in connection."""
    from app import clients

    class Cursor:
        def __init__(self, rows):
            self.rows = rows

        async def fetchall(self):
            return self.rows

    class Connection:
        def __init__(self):
            self.calls = []

        async def execute(self, sql, params):
            self.calls.append((sql, params))
            found = {"ISS-1": ["INS-1"], "INS-1": ["HLD-1"]}
            return Cursor([[x] for i in params[0] for x in found.get(i, [])])

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    connection = Connection()
    db = clients.BuildDb()

    async def connect(creds):
        return connection

    db._connect = connect
    document = {"contract": "risk", "rounds": 3,
                "steps": [{"relation": "ifp:issuedBy", "deny": "subject",
                           "sql": "SELECT src_id FROM e_issued_by WHERE dst_id = ANY($1::text[])"}]}
    creds = {"build_id": BUILD_ID}
    assert asyncio.run(db.deny_expansion(creds, document, frozenset({"ISS-1"}))) == ["HLD-1", "INS-1", "ISS-1"]
    assert connection.calls[0][0] == "SELECT src_id FROM e_issued_by WHERE dst_id = ANY(%s::text[])"
    assert len(connection.calls) == 3                                        # the third round found nothing new
    assert asyncio.run(db.deny_expansion(creds, document, frozenset())) == []
