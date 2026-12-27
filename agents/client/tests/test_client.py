"""The Client agent: ACL-01 to ACL-15 of docs/test-plans/agent-client.md.

Where each case runs in full:

- ACL-01 (L1): the compiler's test target (`docker build --target test -f compiler/Dockerfile .`).
  Here: what the image and its test data show of it.
- ACL-02 (L2): the parity suite (`sh tests/parity/l2/l2.sh client`); the semantics checker
  checks the `.yaml` and the Cypher rules.
  Here: every operation has a publish test with an expectation, and the guided plan of every
  routing question of both containers, in both cells, runs what the test expects.
- ACL-03 to ACL-06, ACL-10, ACL-14, ACL-15 (L4): agents/_runtime/checks/teams/stack_check.sh on the running
  platform, as clara.client (M-EU-001), chen.client (M-EU-002) and rob.risk through ask-service,
  and as the agent itself for ACL-15. Here: the test data those cases rely on.
- ACL-07, ACL-08 (personal data encrypted, a key destroyed): services/oversight-service/checks/stack_check.sh
  (L4, branch 31; ACL-08 only with ACL08=1, it destroys a key for good); ACL-09: branch 29;
  ACL-11: L4 since branch 37, agents/_runtime/checks/teams/answers_check.sh with the real local model.
- ACL-12, ACL-13 (branch 32) are cases of the portal and ask-service, not of this image: their L1
  parts are portal/api/tests/test_history.py (test_acl12_*, test_acl13_*) and
  services/ask-service/tests/test_turn_paths.py::test_case23_feedback; the L4 check is
  portal/api/checks/history_check.sh (clara.client's title, the incident in the trail).
"""

from __future__ import annotations

import json

import httpx
import pytest
import yaml

STACK_31 = pytest.mark.skip(reason="L4 on the running platform since branch 31: services/oversight-service/checks/stack_check.sh (with the stub model); not run in this image")
HOSTED_L4 = pytest.mark.xfail(strict=True, reason="an L4 case of the hosted route (built in 29): it runs on the stack in services/llm-gateway/checks/hosted_stack_check.sh; no stack in this L1")
STACK_37 = pytest.mark.skip(reason="L4 on the running platform since branch 37: agents/_runtime/checks/teams/answers_check.sh with the real local model (passed on the clean run); not run in this image")

AGENT, SURFACE, SCOPES = "client", "rest", ("m001", "m002")
TEMPLATES = f"/opt/test-data/templates/{AGENT}"
OPERATIONS = ["mandate_client", "mandate_portfolio", "mandate_profile", "mandate_restrictions",
              "stewardship_engagements"]


def publish_form() -> list[dict]:
    return json.load(open(f"/opt/test-data/{AGENT}.tests.json", encoding="utf-8"))["questions"]


def entry(identifier: str, cell: str = "eu") -> dict:
    from ifp_common.questions import fill_cell

    found = [e for e in publish_form() if e["id"] == identifier and cell in (e.get("cells") or ["eu", "us"])]
    assert len(found) == 1, identifier
    return fill_cell(found[0], cell)


def template(operation: str) -> dict:
    return json.load(open(f"{TEMPLATES}/{operation}.json", encoding="utf-8"))


def routing_form() -> list[dict]:
    """The routing form in the image: every routing entry, platform operations included (the
    test form holds the publish tests only)."""
    return json.load(open(f"/app/generated/questions/{AGENT}.json", encoding="utf-8"))["questions"]


def expected_plans(cell: str, scope: str) -> dict[str, list[tuple[str, dict]]]:
    from ifp_common.questions import fill_cell, holds_here

    from app.plan import normalise

    out: dict[str, list[tuple[str, dict]]] = {}
    for item in routing_form():
        if "routing" not in item["use"] or not holds_here(item, cell, scope):
            continue
        item = fill_cell(item, cell)
        out.setdefault(normalise(item["question"]), []).append(
            (item["expect"]["operation"], item["expect"]["parameters"]))
    return out


# ------------------------------------------------------------------ ACL-01


@pytest.mark.parametrize("operation", OPERATIONS)
def test_acl01_every_operation_has_a_compiled_template_with_the_identity_check(operation):
    compiled = template(operation)
    assert compiled["contract"] == AGENT and compiled["operation"] == operation
    assert compiled["identity_check"] is True
    assert compiled["engines"] == ["neo4j"] and "sparql" not in compiled
    assert compiled["cypher"].startswith("MATCH (_b:Build {buildId: $_build_id, projection: $_projection, "
                                         "wallScope: $_wall_scope, region: $_region})")
    assert set(compiled["platform_slots"]) >= {"_build_id", "_projection", "_wall_scope", "_region"}


def test_acl01_the_compiled_contract_is_the_source_contract():
    source = yaml.safe_load(open("/opt/test-data/contract.yaml", encoding="utf-8"))
    compiled = json.load(open(f"/app/generated/contracts/{AGENT}.json", encoding="utf-8"))
    assert sorted(op["name"] for op in compiled["operations"]) == sorted(source["operations"]) == OPERATIONS
    assert compiled["platform_operations"] == sorted(source["platform_operations"])
    assert compiled["surface"] == source["surface"] == SURFACE
    assert compiled["guarantees"] == source["guarantees"]
    assert [op["name"] for op in compiled["operations"] if op["aggregate"]] == []
    tools = json.load(open(f"/app/generated/mcp/{AGENT}.tools.json", encoding="utf-8"))["tools"]
    assert sorted(tool["name"] for tool in tools) == sorted(OPERATIONS + compiled["platform_operations"])


def test_acl14_no_restricted_list_term_in_the_contract_or_the_spec():
    """No Client build can hold a deal event: neither the contract nor the spec names the class."""
    source = yaml.safe_load(open("/opt/test-data/contract.yaml", encoding="utf-8"))
    spec = yaml.safe_load(open("/opt/test-data/projection.yaml", encoding="utf-8"))
    assert "ifp:DealEvent" not in source["terms"]["classes"]
    assert "ifp:targets" not in source["terms"]["relations"]
    assert all(node["class"] != "ifp:DealEvent" for node in spec["nodes"])


# ------------------------------------------------------------------ ACL-02


@pytest.mark.parametrize("operation", OPERATIONS)
def test_acl02_every_operation_has_a_publish_test_with_an_expectation(operation):
    tests = [e for e in publish_form() if "publish_test" in e["use"] and e["expect"]["operation"] == operation]
    assert tests
    assert all(e["expect"].get("facts") or "fact_count" in e["expect"] for e in tests)


@pytest.mark.parametrize("cell,scope", [(c, s) for c in ("eu", "us") for s in SCOPES])
def test_acl02_guided_routing_runs_what_each_routing_question_expects(cell, scope):
    from app.plan import choose
    from app.team import load_team

    team = load_team(AGENT, SURFACE)
    plans = expected_plans(cell, scope)
    for question, expected in plans.items():
        plan = choose(team, question, cell=cell, scope=scope, cross_region=False, limit=4)
        assert [(c.operation, c.parameters) for c in plan.choices] == expected, question
    assert len(plans) >= 6


# ------------------------------------------------------------------ the data of the L4 cases


@pytest.mark.parametrize("cell", ["eu", "us"])
def test_acl03_every_publish_test_holds_in_a_scope_of_this_agent(cell):
    for item in publish_form():
        if "publish_test" in item["use"] and cell in (item.get("cells") or ["eu", "us"]):
            assert set(item["scopes"]) <= set(SCOPES) and item["expect"]["operation"] in OPERATIONS, item["id"]


def test_acl04_each_mandate_expects_only_its_own_client_and_never_the_other_marker():
    one, two = entry("client-q6"), entry("client-q6-m002")
    assert one["question"] == two["question"] == "Who is the client of this mandate and what are its restrictions?"
    assert one["scopes"] == ["m001"] and two["scopes"] == ["m002"]
    assert one["expect"]["facts"][0]["values"]["client"] == "CLI-EU-0001"
    assert two["expect"]["facts"][0]["values"]["client"] == "CLI-EU-0002"
    assert "WALLMARK-MEU002-" in one["expect"]["must_not_contain"]
    assert "WALLMARK-MEU001-" in two["expect"]["must_not_contain"]
    assert [f["values"]["restriction"] for f in entry("client-q6b")["expect"]["facts"]] == [
        "RST-EU-M001-01", "RST-EU-M001-02"]
    assert [f["values"]["restriction"] for f in entry("client-q6b-m002")["expect"]["facts"]] == [
        "RST-EU-M002-01", "RST-EU-M002-02"]


def test_acl05_asking_about_the_other_mandate_expects_nothing():
    other = entry("client-q3-other")
    assert other["scopes"] == ["m001"] and other["expect"]["parameters"] == {"mandate": "MND-EU-002"}
    assert other["expect"]["facts"] == [] and "WALLMARK-MEU002-" in other["expect"]["must_not_contain"]


def test_acl10_the_regulation_comes_from_the_stand_in_taxonomy():
    profile = entry("client-q3")
    assert profile["expect"]["facts"][0]["values"]["regulation"] == "REG-EU-01"
    assert profile["expect"]["facts"][0]["values"]["regulation_name"].startswith("Stand-in ")


# ------------------------------------------------------------------ later branches (L4)


def _stack(path: str):
    return httpx.get("http://ask-service-eu:8000" + path, timeout=5)


@STACK_31
def test_acl07_the_audit_payload_of_an_answer_naming_a_client_person_is_encrypted():
    assert _stack("/v1/turns").status_code == 200


@STACK_31
def test_acl08_a_destroyed_key_makes_the_answer_unreadable_and_the_chain_still_verifies():
    assert _stack("/v1/turns").status_code == 200


@HOSTED_L4
def test_acl09_a_walled_personal_question_in_the_eu_cell_stays_local():
    assert httpx.get("http://fake-anthropic:8000/healthz", timeout=5).status_code == 200


@STACK_37
def test_acl11_the_holdings_overview_is_consistent_with_the_restriction():
    assert _stack("/v1/turns").status_code == 200
