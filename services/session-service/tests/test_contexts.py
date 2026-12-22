"""GET /v1/contexts (api/session-service.md, 5.2): test plan case SES-07 and contract case 2."""

from __future__ import annotations

import pytest

from conftest import SUBS, FakeOpa, error_code

PATH = "/v1/contexts"

# docs/contracts/demo-world.md, section 4, column "Working contexts", for the EU cell: context ->
# agents (first = default). Users of the US cell only have none here; their US contexts are
# the hint other_cell_contexts.
EU_CONTEXTS = {
    "rita.research": {"eu-public": ["research"], "eu-rl01": ["research"]},
    "ravi.research": {"eu-public": ["research"]},
    "rob.risk": {"eu-m001": ["risk"], "eu-m002": ["risk"], "eu-public": ["research"]},
    "clara.client": {"eu-m001": ["client"]},
    "chen.client": {"eu-m002": ["client"]},
    "tom.trader": {"eu-m001": ["trading"], "eu-public": ["research"]},
    "olga.ops": {"eu-public": ["ops"]},
    "stella.steward": {"eu-public": ["ops"]},
    "carl.compliance": {"eu-public": ["ops"]},
    "cora.compliance": {"eu-public": ["ops"]},
    "nina.none": {},
    "uma.research": {},
    "ulf.risk": {},
    "una.client": {},
    "tess.trader": {},
    "gina.global": {"eu-m001": ["risk"], "eu-public": ["research"]},
}
US_HINTS = {
    "olga.ops": ["us-public"], "stella.steward": ["us-public"], "carl.compliance": ["us-public"],
    "cora.compliance": ["us-public"], "uma.research": ["us-public", "us-rl01"],
    "ulf.risk": ["us-m001", "us-m002", "us-public"], "una.client": ["us-m001"], "tess.trader": ["us-m001", "us-public"],
    "gina.global": ["us-m001", "us-public"],
}


def contexts(call, person: str, **token):
    response = call("ask-service", "GET", PATH, bearer=call.parts.realm.token(person, **token))
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("person", sorted(EU_CONTEXTS))
def test_case2_contexts_of_each_demo_user(call, person):
    answer = contexts(call, person)
    assert {item["context_id"]: item["agents"] for item in answer["items"]} == EU_CONTEXTS[person]
    for item in answer["items"]:
        assert item["default_agent"] == item["agents"][0]
        assert item["walled"] == bool(item["walls"])
        assert item["region"] == "EU"
    assert [hint["context_id"] for hint in answer["other_cell_contexts"]] == US_HINTS.get(person, [])
    assert all(hint["cell"] == "us" and hint["region"] == "US" for hint in answer["other_cell_contexts"])
    assert answer["next_cursor"] is None


def test_case2_nina_gets_an_empty_list_not_a_refusal(call):
    answer = contexts(call, "nina.none")
    assert answer["items"] == [] and answer["other_cell_contexts"] == []
    assert answer["person"]["roles"] == [] and answer["person"]["regions"] == []


def test_the_person_and_one_item_in_full(call):
    answer = contexts(call, "rob.risk")
    assert answer["person"] == {
        "sub": SUBS["rob.risk"], "preferred_username": "rob.risk", "name": "Rob Risk", "roles": ["risk-analyst"],
        "regions": ["EU"], "steward": False, "oversight": False, "all_walls": False,
        "auth_time": answer["person"]["auth_time"],
    }
    assert isinstance(answer["person"]["auth_time"], int)
    assert answer["items"][0] == {"context_id": "eu-m001", "label": "Mandate M-EU-001 (EU)", "region": "EU",
                                  "walls": ["M-EU-001"], "walled": True, "agents": ["risk"], "default_agent": "risk"}
    assert answer["items"][2]["walls"] == [] and answer["items"][2]["walled"] is False
    assert set(answer) == {"person", "items", "other_cell_contexts", "next_cursor"}


def test_the_role_flags(call):
    person = contexts(call, "carl.compliance")["person"]
    assert (person["steward"], person["oversight"], person["all_walls"]) == (True, True, True)
    person = contexts(call, "stella.steward")["person"]
    assert (person["steward"], person["oversight"], person["all_walls"]) == (True, False, False)


def test_ses07_two_mandates_and_a_restricted_list(call, parts):
    """max.many: M-EU-001, M-EU-002, RL-EU-01, a wall of the US cell and one nobody registered.
    Exactly the named scopes of policy/ whose walls are all held; none of the other cell (the
    region US is not held); never the all-walls scope."""
    answer = contexts(call, "max.many")
    assert {item["context_id"]: item["agents"] for item in answer["items"]} == {
        "eu-m001": ["risk"], "eu-m002": ["risk"], "eu-public": ["research"], "eu-rl01": ["research"]}
    assert answer["other_cell_contexts"] == []
    assert all(item["context_id"].startswith("eu-") for item in answer["items"])
    # With the region US the US scope whose wall is held becomes a hint, nothing more.
    answer = contexts(call, "max.many", groups=["/roles/risk-analyst", "/regions/EU", "/regions/US",
                                                "/mandates/M-EU-001", "/mandates/M-US-001"])
    assert [hint["context_id"] for hint in answer["other_cell_contexts"]] == ["us-m001", "us-public"]


def test_contexts_ask_no_policy_and_write_no_event(call, parts):
    fake = FakeOpa("allow")
    parts.runtime.opa = fake.engine()
    contexts(call, "rob.risk")
    assert fake.inputs == [] and parts.audit.events == []


def test_contexts_only_for_ask_service_and_with_a_keycloak_token(call, parts):
    token = parts.realm.token("rob.risk")
    assert error_code(call("oversight-service", "GET", PATH, bearer=token)) == "caller_not_allowed"
    assert error_code(call("ask-service", "GET", PATH)) == "unauthenticated"
    assert error_code(call("ask-service", "GET", PATH, bearer=token, params={"cursor": "x"})) == "validation_failed"
