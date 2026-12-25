"""The wall filter against the real tables (REG-09 with the real SQL; contract test 12).

The registry takes no session token: the trusted caller copies the wall scope of the session
it holds into the `wall_scope` parameter (section 4 of the contract). So "a session of
another wall scope", "of the other cell" and "a hand-built union of scopes" reach the
registry as values of that parameter, and that is what is tried here.
"""

import pytest

import reg

PAIRS = (("research", "eu-public"), ("risk", "eu-m001"), ("risk", "eu-m002"), ("research", "eu-rl01"))
# scope of the session -> scopes whose builds it may see (every wall of the build is in the scope)
SEES = {
    "eu-public": {"eu-public"},
    "eu-m001": {"eu-public", "eu-m001"},
    "eu-m002": {"eu-public", "eu-m002"},
    "eu-rl01": {"eu-public", "eu-rl01"},
    "eu-all": {"eu-public", "eu-m001", "eu-m002", "eu-rl01"},
}


@pytest.fixture
def builds():
    """One live build per scope: wall_scope -> build."""
    return {scope: reg.make_live(projection, scope)["build"] for projection, scope in PAIRS}


@pytest.mark.parametrize("scope", sorted(SEES))
def test_reg_09_a_session_lists_the_builds_inside_its_walls_and_no_other(builds, scope):
    """REG-09: with scope {M-EU-001}, builds for no wall and for M-EU-001 are listed; builds
    for M-EU-002 and RL-EU-01 are absent - not masked, not counted, not hinted at."""
    answer = reg.call("oversight-service", "GET", "/v1/builds", params={"wall_scope": scope})
    assert answer.status_code == 200
    assert {item["wall_scope"] for item in answer.json()["items"]} == SEES[scope]
    assert len(answer.json()["items"]) == len(SEES[scope]) and answer.json()["next_cursor"] is None
    for of_scope, build in builds.items():
        one = reg.call("oversight-service", "GET", f"/v1/builds/{build['build_id']}", params={"wall_scope": scope})
        if of_scope in SEES[scope]:
            assert one.status_code == 200 and one.json()["build_id"] == build["build_id"]
            assert one.json()["manifest"]["wall_scope"] == of_scope
        else:
            assert (one.status_code, reg.code(one)) == (404, "not_found")
            assert build["build_id"] not in answer.text and of_scope not in answer.text
    slots = reg.call("oversight-service", "GET", "/v1/slots", params={"wall_scope": scope}).json()["items"]
    assert len(slots) == reg.SLOTS + reg.GRAPH_SLOTS  # the Ontop pool (until branch 54) and the Neo4j pool (branch 44)
    shown = {slot["build_id"] for slot in slots if slot["build_id"] is not None}
    assert shown == {build["build_id"] for of_scope, build in builds.items() if of_scope in SEES[scope]}
    assert sum(1 for slot in slots if slot["state"] == "assigned") == 4  # the slot is shown, its build is not


def test_contract_12_with_eu_public_the_builds_of_eu_m001_are_not_listed(builds):
    listed = reg.call("oversight-service", "GET", "/v1/builds", params={"wall_scope": "eu-public"}).json()["items"]
    assert [item["wall_scope"] for item in listed] == ["eu-public"]
    one = reg.call("oversight-service", "GET", f"/v1/builds/{builds['eu-m001']['build_id']}",
                   params={"wall_scope": "eu-public"})
    assert (one.status_code, reg.code(one)) == (404, "not_found")


def test_the_filter_is_applied_before_the_page_is_cut(builds):
    """A page of a narrow scope is full of what the scope may see: the builds outside it do
    not take places in the page, so their number cannot be read from the paging."""
    pages, cursor = [], None
    while True:
        params = {"wall_scope": "eu-m001", "limit": "1"}
        if cursor:
            params["cursor"] = cursor
        page = reg.call("oversight-service", "GET", "/v1/builds", params=params).json()
        assert len(page["items"]) == 1
        pages.append(page["items"][0]["wall_scope"])
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert sorted(pages) == ["eu-m001", "eu-public"]


@pytest.mark.parametrize("scope", sorted(SEES))
def test_live_builds_are_those_of_exactly_the_scope_of_the_session(builds, scope):
    """5.1: an agent answers from the build of its own scope, never from a wider or narrower one."""
    shown = reg.call("ask-service", "GET", "/v1/live-builds", params={"wall_scope": scope}).json()["items"]
    assert [item["wall_scope"] for item in shown] == ([scope] if scope in builds else [])
    for projection in ("research", "risk", "client"):
        answer = reg.resolve(projection, scope)
        if (projection, scope) in PAIRS:
            assert answer.json()["build"]["build_id"] == builds[scope]["build_id"]
            assert answer.json()["build"]["wall_scope"] == scope
        else:
            assert (answer.status_code, reg.code(answer)) == (404, "no_live_build")


@pytest.mark.parametrize("scope", [
    "us-m001", "us-public", "us-all",                    # the other cell
    "eu-m003", "eu", "m001",                             # not registered
    "eu-m001,eu-m002", "eu-m001 eu-m002", "eu-m001|eu-m002", "eu-m001;eu-m002", "eu-m001&wall_scope=eu-m002",
    '["eu-m001","eu-m002"]', "{eu-m001,eu-m002}", "eu-m00%", "eu-m00_", "eu-%", "*", "%",   # unions and patterns
    "M-EU-001", "M-EU-001,M-EU-002",                     # walls are not scopes
    "eu-all'--", "eu-m001' OR '1'='1", "eu-all\x00", "EU-ALL", " eu-all", "eu-all ",
])
def test_a_scope_of_the_other_cell_a_union_and_a_pattern_see_nothing(builds, scope):
    before = reg.dump()
    for identity, method, path, params, body in (
        ("oversight-service", "GET", "/v1/builds", {"wall_scope": scope}, None),
        ("oversight-service", "GET", f"/v1/builds/{builds['eu-public']['build_id']}", {"wall_scope": scope}, None),
        ("oversight-service", "GET", "/v1/slots", {"wall_scope": scope}, None),
        ("ask-service", "GET", "/v1/live-builds", {"wall_scope": scope}, None),
        ("ask-service", "GET", "/v1/build-requests", {"projection": "risk", "wall_scope": scope}, None),
        ("ask-service", "GET", f"/v1/build-requests/{builds['eu-public']['request_id']}", {"wall_scope": scope}, None),
        ("query-api", "POST", "/v1/builds/resolve", None,
         {"projection": "risk", "wall_scope": scope, "time_pair": {"mode": "latest"}}),
    ):
        answer = reg.call(identity, method, path, params=params, json=body)
        assert (answer.status_code, reg.code(answer)) == (404, "not_found"), (path, scope)
        assert "b_" not in answer.text
    queued = reg.call("query-api", "POST", "/v1/build-requests", json=reg.requested_body("risk", scope))
    assert (queued.status_code, reg.code(queued)) == (422, "validation_failed")
    assert reg.dump() == before


def test_two_scopes_in_one_call_get_neither(builds):
    two = [("wall_scope", "eu-m001"), ("wall_scope", "eu-m002")]
    for identity, path in (("oversight-service", "/v1/builds"), ("oversight-service", "/v1/slots"),
                           ("ask-service", "/v1/live-builds")):
        answer = reg.call(identity, "GET", path, params=two)
        assert (answer.status_code, reg.code(answer)) == (422, "validation_failed")
        assert "b_" not in answer.text
    body = {"projection": "risk", "wall_scope": ["eu-m001", "eu-m002"], "time_pair": {"mode": "latest"}}
    answer = reg.call("query-api", "POST", "/v1/builds/resolve", json=body)
    assert (answer.status_code, reg.code(answer)) == (422, "validation_failed")


def test_a_build_request_of_another_scope_does_not_exist_for_a_session():
    request = reg.queue_requested("risk", "eu-m002").json()
    # a caller that acts for a session gets no request without saying the session's wall scope
    for identity in ("ask-service", "query-api"):
        for base in (reg.REGISTRY, reg.TWIN):
            answer = reg.call(identity, "GET", f"/v1/build-requests/{request['request_id']}", base=base)
            assert (answer.status_code, reg.code(answer)) == (422, "validation_failed"), identity
            assert "eu-m002" not in answer.text and reg.PERSON_A not in answer.text
        other = reg.call(identity, "GET", f"/v1/build-requests/{request['request_id']}",
                         params={"wall_scope": "eu-m001"})
        assert (other.status_code, reg.code(other)) == (404, "not_found")
        unknown = reg.call(identity, "GET", "/v1/build-requests/req_" + "0" * 32, params={"wall_scope": "eu-m001"})
        assert other.json() == unknown.json()  # "of another wall" looks like "does not exist"
    # the builder and first-builds act for no session (5.7)
    for identity in ("projection-builder", "first-builds"):
        assert reg.call(identity, "GET", f"/v1/build-requests/{request['request_id']}").status_code == 200
    for scope, status in (("eu-m002", 200), ("eu-all", 200), ("eu-m001", 404), ("eu-public", 404), ("eu-rl01", 404)):
        answer = reg.call("ask-service", "GET", f"/v1/build-requests/{request['request_id']}",
                          params={"wall_scope": scope})
        assert answer.status_code == status, scope
    listed = reg.call("ask-service", "GET", "/v1/build-requests", params={"projection": "risk",
                                                                           "wall_scope": "eu-m001"}).json()["items"]
    assert listed == []
    listed = reg.call("ask-service", "GET", "/v1/build-requests", params={"projection": "risk",
                                                                           "wall_scope": "eu-m002"}).json()["items"]
    assert [item["request_id"] for item in listed] == [request["request_id"]]


def test_no_build_is_made_for_the_all_walls_scope_or_for_an_unknown_projection():
    for body in (reg.standing_body("risk", "eu-all"), reg.standing_body("risk", "us-m001"),
                 reg.standing_body("payroll", "eu-m001")):
        answer = reg.call("first-builds", "POST", "/v1/build-requests", json=body)
        assert (answer.status_code, reg.code(answer)) == (422, "validation_failed")
    assert reg.sql("SELECT count(*) AS n FROM reg.build_request")[0]["n"] == 0


def test_a_request_queued_for_a_scope_this_image_does_not_know_is_refused_at_the_claim():
    """A row written under other policy data (another image): the claim refuses it and goes on."""
    reg.sql("INSERT INTO reg.build_request (request_id, projection, wall_scope, time_mode, kind, requested_by, "
            "reason, requested_at, status) VALUES (%s, 'risk', 'eu-m009', 'latest', 'standing', "
            "'service:first-builds', 'first_start', now() - interval '1 minute', 'queued'), "
            "(%s, 'risk', 'eu-all', 'latest', 'standing', 'service:first-builds', 'first_start', "
            "now() - interval '50 seconds', 'queued')", ("req_" + "1" * 32, "req_" + "2" * 32))
    good = reg.queue_standing("risk", "eu-m001").json()
    claimed = reg.claim().json()
    assert claimed["request"]["request_id"] == good["request_id"] and claimed["walls"] == ["M-EU-001"]
    rows = reg.sql("SELECT request_id, status, refusal_code, build_id FROM reg.build_request "
                   "WHERE wall_scope IN ('eu-m009', 'eu-all') ORDER BY request_id")
    assert [(row["status"], row["refusal_code"], row["build_id"]) for row in rows] == \
        [("refused", "unknown_scope", None)] * 2
    assert reg.sql("SELECT count(*) AS n FROM reg.build")[0]["n"] == 1
