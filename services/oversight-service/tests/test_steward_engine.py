"""oversight-service and the steward engine switch (branch 46): cases 25 to 27, 29 and 30 of
api/oversight-service.md, section 10 (case 28, the barrier, and 31 run on the stack in a test
project). With STEWARD_ENGINE=neo4j the console's one operation is "cypher", sent to
steward-query's POST /v1/steward/cypher; the default stays "sparql".
"""

from __future__ import annotations

import pytest

from conftest import error_code

CYPHER = "MATCH (f:Fund) RETURN f.id, f.name LIMIT 10"


def console(service, operation, person="stella.steward", query=CYPHER, **kw):
    return service.call("POST", "/v1/steward/console/queries", person, json={
        "operation": operation, "parameters": {"query": query, "limit": 200}, "all_walls": False,
        "approval_id": None}, **kw)


def every_session_closed(service) -> bool:
    opened, closed = service.opened_and_closed()
    return opened == closed


def test_case25_the_console_offers_cypher_and_refuses_sparql(neo4j_service):
    answer = neo4j_service.call("GET", "/v1/steward/console/operations").json()
    assert [item["operation"] for item in answer["items"]] == ["cypher"]
    assert answer["items"][0]["summary"] == ("Read-only Cypher query over a copy of the records; the answer shows "
                                             "when the copy was loaded.")
    response = console(neo4j_service, "sparql")
    assert (response.status_code, error_code(response)) == (422, "validation_failed")
    assert neo4j_service.platform.steward_paths == []


def test_case26_cypher_is_refused_while_the_engine_is_ontop(service):
    answer = service.call("GET", "/v1/steward/console/operations").json()
    assert [item["operation"] for item in answer["items"]] == ["sparql"]
    response = console(service, "cypher")
    assert (response.status_code, error_code(response)) == (422, "validation_failed")
    assert service.platform.steward_paths == []


def test_case27_a_cypher_console_query_and_its_load_time(neo4j_service):
    response = console(neo4j_service, "cypher")
    assert response.status_code == 200, response.text
    answer = response.json()
    assert neo4j_service.platform.steward_paths == ["/v1/steward/cypher"]
    assert neo4j_service.platform.sparql_bodies[-1] == {"query": CYPHER, "all_walls": False, "limit": 200}
    assert answer["verified"] is True and "WALLMARK" not in response.text
    assert answer["copy_loaded_at"] == answer["envelope"]["time_pair"]["known_at"]


def test_sparql_answers_carry_no_load_time(service):
    response = console(service, "sparql", query="PREFIX ifp: <https://ifp.example/ontology#> SELECT ?f WHERE { ?f a ifp:Fund }")
    assert response.status_code == 200 and response.json()["copy_loaded_at"] is None


@pytest.mark.parametrize("text", ["SHOW TRANSACTIONS", "CALL dbms.listConfig()", "CREATE (n)"])
def test_case29_refused_statements_are_passed_on_and_the_session_closed(neo4j_service, text):
    neo4j_service.platform.steward_refusal_code = (422, "query_not_allowed")
    response = console(neo4j_service, "cypher", query=text)
    assert (response.status_code, error_code(response)) == (422, "query_not_allowed")
    assert every_session_closed(neo4j_service)


def test_case30_no_ready_copy(neo4j_service):
    neo4j_service.platform.steward_refusal_code = (503, "steward_copy_unavailable")
    response = console(neo4j_service, "cypher")
    assert (response.status_code, error_code(response)) == (503, "steward_copy_unavailable")
    assert every_session_closed(neo4j_service)
