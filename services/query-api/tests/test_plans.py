"""Branch 56b: the platform operation query_plan (docs/contracts/query-plans.md; api/query-api.md
6.6). Level L1. Test ids: docs/test-plans/query-api.md, QRY-51 to QRY-56.

QRY-51 a plan of the session's contract: the policy is asked with kind "plan" and the build; the
       slot gets POST /v1/plan with the plan as data, the deny list and no Cypher; the envelope's
       facts carry the mark "plan", operation.plan names the canonical plan, statements are the
       platform's.
QRY-52 a plan the checks refuse is 422 plan_invalid with the reason, before any slot call; the
       refusal is audited (query.opened, then query.closed refused).
QRY-53 query.opened holds the plan as received; query.closed holds the plan's and the text's hashes
       and the compiled text the slot ran.
QRY-54 the supervisor compiling another text than this service is refused (500), never answered.
QRY-55 the restriction filter of step 14 removes a fact of a restricted entity from a plan's answer.
QRY-56 the real policy bundle: kind "plan" allowed for a contract that lists query_plan, refused
       for one that does not.
"""

from __future__ import annotations

import json
import re

import httpx
import pytest

from conftest import BUILD_ID, verify_assertion
from ifp_common import query_plan
from ifp_common.envelope import verify_envelope
from ifp_common.session import verify_session_token
from test_neo4j import ENGINE, Neo4jWorld, code_of

PLAN = {"start": {"class": "Portfolio", "where": [{"property": "currency", "op": "eq", "value": "EUR"}]},
        "follow": [{"relation": "benchmarkedAgainst", "class": "Benchmark"}], "return": "start",
        "properties": ["Benchmark.name"], "limit": 5}
ROWS = [["PRT-EU-M001", "Mandate M-EU-001 portfolio", "Stand-in Europe Index", "reference.portfolios", "2026-12-18",
         None, "2026-12-18T18:00:00Z"],
        ["PRT-EU-M002", "Mandate M-EU-002 portfolio", "Stand-in Europe Index", "reference.portfolios", "2026-12-18",
         None, "2026-12-18T18:00:00Z"]]
COLUMNS = ["subject", "subject_label", "c1", "_prov_source", "_prov_valid_from", "_prov_valid_to", "_prov_known_at"]


class PlanSlot:
    """POST /v1/plan of a slot supervisor, as strict as the real one on what is sent: the plan as
    data, the build, the deny list, the timeout; never Cypher. It compiles the plan with the same
    library and vocabulary, as the real supervisor does, and answers the rows given."""

    def __init__(self, keys, generated, rows=None):
        self.keys, self.generated = keys, generated
        self.rows = ROWS if rows is None else rows
        self.calls: list[dict] = []
        self.other_text = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        match = re.fullmatch(r"neo4j-slot-(\d{2})-eu", request.url.host)
        identity = f"neo4j-slot-{match.group(1)}"
        assert request.url.path == "/v1/plan" and request.method == "POST"
        caller = verify_assertion(request.headers.get("X-IFP-Assertion"), request.method, request.url.path,
                                  self.keys.keyset(), audience=identity, cell="eu")
        token = request.headers["Authorization"].split(" ", 1)[1]
        claims = verify_session_token(token, "graph-slot", self.keys.keyset(), caller, cell="eu")
        body = json.loads(request.content)
        assert set(body) == {"plan", "build_id", "deny", "timeout_seconds"}, body
        assert not {"query", "cypher", "statement", "template_id"} & set(body)
        self.calls.append(body)
        vocab = self.generated.plans[claims.contract]
        compiled, _ = query_plan.compile_plan(query_plan.check(body["plan"], vocab), vocab)
        cypher = compiled["cypher"] + ("\n// other" if self.other_text else "")
        return httpx.Response(200, json={
            "columns": COLUMNS, "rows": self.rows, "completion": None, "engine": dict(ENGINE, slot=identity),
            "generation": 17, "ended_confirmed": True,
            "plan": {"sha256": compiled["plan_sha256"], "cypher": cypher,
                     "cypher_sha256": query_plan.text_sha256(cypher)}},
            headers={"X-IFP-Slot-Generation": "17"})


@pytest.fixture
def world(instance):
    from app import graph

    neo = Neo4jWorld(instance)
    slot = PlanSlot(instance.keys, instance.rt.generated)
    instance.rt.graph_slots = graph.GraphSlots("http://neo4j-slot-{nn}-eu:8000",
                                               transport=httpx.MockTransport(slot.handler))
    neo.plan_slot = slot
    return neo


def test_qry_51_a_plan_runs_as_data_and_its_facts_are_marked(world):
    response = world.ask("query_plan", PLAN)
    assert response.status_code == 200, response.text
    envelope = response.json()
    body = envelope["body"]
    verify_envelope(envelope, world.instance.rt.keyset, signer="query-api")
    assert body["operation"]["name"] == "query_plan" and body["operation"]["template_version"] == "plan-1"
    vocab = world.instance.rt.generated.plans["risk"]
    canonical = query_plan.check(PLAN, vocab)
    assert body["operation"]["plan"] == {"sha256": query_plan.canonical_sha256(canonical), "canonical": canonical}
    assert [f["marks"] for f in body["facts"]] == [["plan"], ["plan"]]
    assert body["facts"][0]["statement"] == "Mandate M-EU-001 portfolio (Portfolio); Benchmark.name Stand-in Europe Index."
    assert body["facts"][0]["subject"]["id"] == "PRT-EU-M001"
    (call,) = world.plan_slot.calls
    assert call["plan"] == PLAN and call["build_id"] == BUILD_ID and isinstance(call["deny"], list)
    plan_inputs = [i for i in world.policy.inputs if i["request"]["operation"] == "query_plan"]
    assert plan_inputs and plan_inputs[-1]["request"]["kind"] == "plan" and plan_inputs[-1]["build"] is not None


def test_qry_52_a_refused_plan_never_reaches_the_slot(world):
    response = world.ask("query_plan", {"start": {"class": "Issuer"}, "properties": ["password"]})
    assert (response.status_code, code_of(response)) == (422, "plan_invalid")
    assert response.json()["error"]["detail"] == {"reason": "unknown_property"}
    assert world.plan_slot.calls == []
    assert world.instance.audit.types()[-2:] == ["query.opened", "query.closed"]
    # a shape the schema refuses (an unknown key) is 422 validation_failed, as for every operation
    response = world.ask("query_plan", {"start": {"class": "Issuer"}, "cypher": "MATCH (n) DETACH DELETE n"})
    assert (response.status_code, code_of(response)) == (422, "validation_failed")
    assert world.plan_slot.calls == []


def test_qry_53_the_audit_trail_holds_the_plan_and_the_text(world):
    response = world.ask("query_plan", PLAN)
    assert response.status_code == 200, response.text
    opened = world.instance.audit.of_type("query.opened")[-1]
    assert opened["ids"]["operation"] == "risk/query_plan"
    closed = world.instance.audit.of_type("query.closed")[-1]
    vocab = world.instance.rt.generated.plans["risk"]
    compiled, _ = query_plan.compile_plan(query_plan.check(PLAN, vocab), vocab)
    assert closed["fields"]["plan_sha256"] == compiled["plan_sha256"]
    assert closed["fields"]["cypher_sha256"] == compiled["cypher_sha256"]
    kinds = [p["kind"] for p in closed["payloads"]]
    assert kinds == ["envelope", "parameters"]
    assert closed["payloads"][1]["json"] == {"compiled_cypher": compiled["cypher"]}


def test_qry_54_another_compiled_text_is_refused(world):
    world.plan_slot.other_text = True
    response = world.ask("query_plan", PLAN)
    assert (response.status_code, code_of(response)) == (500, "internal_error")


def test_qry_55_a_restricted_entity_leaves_a_plans_answer(world):
    world.instance.registry.restricted = [{"id": "PRT-EU-M002", "class": "ifp:Portfolio"}]
    response = world.ask("query_plan", PLAN)
    assert response.status_code == 200, response.text
    assert [f["subject"]["id"] for f in response.json()["body"]["facts"]] == ["PRT-EU-M001"]


async def _decide(world, contract_lists_it: bool):
    from ifp_common.errors import IfpError

    rt = world.instance.rt
    token, claims = world.instance.session()
    opa_input = {
        "cell": "eu", "region": "EU", "instance": "query-api", "caller": claims["holder"],
        "session": {k: claims.get(k) for k in ("sid", "kind", "sub_type", "roles", "agent", "projection", "contract",
                                                "holder", "wall_scope", "walls", "all_walls", "region", "purpose",
                                                "tp", "flags")},
        "request": {"contract": "risk", "operation": "query_plan", "kind": "plan", "surface": "rest",
                    "all_walls": False},
        "build": {"build_id": BUILD_ID, "projection": "risk", "wall_scope": claims["wall_scope"], "region": "EU",
                  "status": "live", "time_mode": "latest", "as_of": "2026-12-18", "known_at": "2026-12-18T18:00:00Z"},
    }
    if not contract_lists_it:
        opa_input["request"]["operation"] = "issuer_peers"
    try:
        await world.real_policy.decide(opa_input)
        return True
    except IfpError:
        return False


def test_qry_56_the_real_policy_holds_kind_plan(world):
    import asyncio

    async def both():
        return await _decide(world, True), await _decide(world, False)

    assert asyncio.run(both()) == (True, False)
