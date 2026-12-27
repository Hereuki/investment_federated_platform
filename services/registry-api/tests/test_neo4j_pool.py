"""Drawing 07 without a database (level L1): the one pool of Neo4j slots (branch 54; the Ontop
pool and REGISTRY_ENGINE_<PROJECTION> are gone), the membership record and the
restricted-membership route (api/registry-api.md 3, 5.3, 5.8, 5.10, 5.13, 5.16, 5.17).

Case ids: docs/test-plans/registry-api.md, REG-19, REG-22, REG-23, REG-26 to REG-33. The L1 cases
are REG-28, REG-29 and REG-30; the route-level halves of the L2 cases are named "..._l1_...". The
SQL runs against a real PostgreSQL in l2/tests/test_neo4j_pool.py and l2/tests/test_one_pool.py.
"""

import asyncio
import hashlib
import os
import re

import pytest

from ifp_common.errors import IfpError

from app import repo, views
from app.config import load_settings

from conftest import IDENTITIES, error_code
from test_api import BUILD, T0, build_row, request_row, returns

HERE = os.path.dirname(os.path.abspath(__file__))
MIGRATIONS = os.path.join(os.path.dirname(HERE), "migrations")
MIGRATION = os.path.join(MIGRATIONS, "0002_neo4j_pool_and_membership.sql")
ONE_POOL = os.path.join(MIGRATIONS, "0003_one_pool.sql")
OTHER_BUILD = "b_" + "1" * 32
IDS = ["HLD-1", "ISS-GL-0042", "PRT-EU-M001"]
QUERY_APIS = ("query-api", "systems-query", "xregion-query")


@pytest.fixture
def rows(monkeypatch):
    made = {}

    def put(**functions):
        for name, value in functions.items():
            made[name] = returns(value)
            monkeypatch.setattr(repo, name, made[name])
        return made

    return put


def membership_body(ids=IDS, **changes):
    body = {"entity_ids": list(ids), "count": len(ids), "sha256": repo.membership_sha256(list(ids))}
    body.update(changes)
    return body


# ------------------------------------------------------------------ the one pool (REG-19)


def test_reg_19_l1_the_start_seeds_one_pool_and_refuses_a_database_with_more_slots(monkeypatch):
    from app import startup

    calls = []

    class Connection:
        def __init__(self, highest):
            self.highest = highest

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, statement, params=None):
            calls.append((statement, params))
            if statement == startup.HIGHEST_SLOT:
                return type("R", (), {"fetchone": lambda self_: (self.highest,)})()
            return None

    monkeypatch.setattr(startup.psycopg, "connect", lambda **kw: Connection(10))
    startup.seed(load_settings())
    assert [p for s, p in calls if s == startup.SEED_SLOTS][0][1] == 10
    assert "pool" not in startup.SEED_SLOTS and "ON CONFLICT (slot_no)" in startup.SEED_SLOTS
    monkeypatch.setattr(startup.psycopg, "connect", lambda **kw: Connection(12))
    with pytest.raises(startup.StartProblem) as stopped:
        startup.seed(load_settings())
    assert "REGISTRY_SLOT_COUNT" in stopped.value.message


def test_reg_19_l1_the_slots_are_listed_as_neo4j_slots_without_a_pool(call, rows):
    rows(slots=[{"slot_no": 1, "state": "idle", "build_id": None, "generation": 0,
                 "updated_at": T0, "build_walls": None},
                {"slot_no": 3, "state": "assigned", "build_id": BUILD, "generation": 17,
                 "updated_at": T0, "build_walls": ["M-EU-001"]}])
    response = call.request("projection-builder", "GET", "/v1/slots")
    assert response.status_code == 200
    items = response.json()["items"]
    assert [i["slot_identity"] for i in items] == ["neo4j-slot-01", "neo4j-slot-03"]
    assert all("pool" not in item for item in items)
    wrong = call.request("projection-builder", "GET", "/v1/slots", params={"pool": "neo4j"})
    assert error_code(wrong) == "validation_failed"


def test_reg_19_l1_a_slot_outside_the_wall_scope_shows_no_build(call, rows):
    rows(slots=[{"slot_no": 1, "state": "assigned", "build_id": BUILD, "generation": 3,
                 "updated_at": T0, "build_walls": ["M-EU-002"]}])
    response = call.request("oversight-service", "GET", "/v1/slots", params={"wall_scope": "eu-m001"})
    assert response.status_code == 200 and response.json()["items"][0]["build_id"] is None


@pytest.mark.parametrize("body", [{}, None])
def test_reg_19_l1_a_slot_is_reserved_without_a_pool(call, rows, body):
    rows(reserve_slot={"slot_no": 1, "generation": 4})
    response = call.request("projection-builder", "POST", f"/v1/builds/{BUILD}/reserve-slot", json=body)
    assert response.status_code == 200
    assert response.json() == {"slot_no": 1, "slot_identity": "neo4j-slot-01", "generation": 4}
    args = repo.reserve_slot.calls[0][0]
    assert args[1] == BUILD and len(args) == 3 and repo.reserve_slot.calls[0][1] == {}


@pytest.mark.parametrize("body", [{"pool": "neo4j"}, {"pool": "ontop"}, {"x": 1}])
def test_reg_19_l1_a_body_that_names_a_pool_is_refused(call, rows, body):
    rows(reserve_slot={"slot_no": 1, "generation": 4})
    response = call.request("projection-builder", "POST", f"/v1/builds/{BUILD}/reserve-slot", json=body)
    assert error_code(response) == "validation_failed" and repo.reserve_slot.calls == []


def test_reg_19_l1_the_repository_gives_a_testing_build_no_second_slot():
    class Cursor:
        async def fetchone(self):
            return build_row(status="testing", slot_no=2)

    class Conn:
        async def execute(self, statement, params=()):
            return Cursor()

    with pytest.raises(IfpError) as refused:
        asyncio.run(repo.reserve_slot(Conn(), BUILD, T0))
    assert refused.value.code == "build_state_conflict"


def test_reg_22_l1_a_slot_is_released_without_a_pool(call, rows):
    rows(release_slot={"slot_no": 2, "generation": 9})
    response = call.request("projection-builder", "POST", "/v1/slots/2/release", json={})
    assert response.status_code == 200 and response.json() == {"slot_no": 2, "generation": 9}
    assert repo.release_slot.calls[0][0][1] == 2
    wrong = call.request("projection-builder", "POST", "/v1/slots/3/release", params={"pool": "neo4j"}, json={})
    assert error_code(wrong) == "validation_failed"


def test_reg_19_l1_the_claim_names_no_engine(call, rows):
    claimed = {"request": request_row(status="claimed", build_id=BUILD), "build_id": BUILD, "walls": ["M-EU-001"],
               "region": "EU", "state": {"free_slots": 2, "requested_today": 0}, "resumed": False}
    rows(claim=claimed)
    response = call.request("projection-builder", "POST", "/v1/build-requests/claim", json={})
    assert response.status_code == 200
    assert "engine" not in response.json() and response.json()["state"] == {"free_slots": 2, "requested_today": 0}
    assert len(repo.claim.calls[0][0]) == 3


def test_reg_19_l1_a_requested_build_counts_the_idle_slots_of_the_one_pool(call, rows):
    rows(queue_request=IfpError(503, "no_free_slot", "No slot is free."))
    body = {"projection": "risk", "wall_scope": "eu-m001", "kind": "requested", "time_mode": "fixed",
            "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z",
            "requested_by": "person:0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"}
    response = call.request("query-api", "POST", "/v1/build-requests", json=body)
    assert error_code(response) == "no_free_slot"
    assert "engines" not in repo.queue_request.calls[0][1]


def test_reg_23_l1_publish_without_the_membership_record_is_membership_missing(call, rows):
    rows(lock_build_for_publish=IfpError(409, "membership_missing", "The build has no membership record."))
    response = call.request("projection-builder", "POST", f"/v1/builds/{BUILD}/publish",
                            json={"manifest": {}, "manifest_sha256": "0" * 64})
    assert error_code(response) == "membership_missing"
    assert set(repo.lock_build_for_publish.calls[0][1]) == {"rollback"}


def test_reg_23_l1_the_repository_wants_the_record_of_every_build():
    class Cursor:
        def __init__(self, row):
            self.row = row

        async def fetchone(self):
            return self.row

    class Conn:
        async def execute(self, statement, params=()):
            if statement.startswith("SELECT b.build_id"):
                return Cursor(build_row(status="testing", slot_no=4))
            if "FROM reg.slot" in statement:
                return Cursor({"state": "assigned", "generation": 7})
            return Cursor(None)  # no membership record

    with pytest.raises(IfpError) as refused:
        asyncio.run(repo.lock_build_for_publish(Conn(), BUILD, rollback=False))
    assert refused.value.code == "membership_missing"


def test_reg_19_l1_a_build_shows_its_neo4j_slot_and_no_graph_fields():
    view = views.build_view(build_row(slot_no=2))
    assert view["slot_no"] == 2 and view["slot_identity"] == "neo4j-slot-02"
    assert "graph_slot_no" not in view and "graph_slot_identity" not in view


def test_reg_19_l1_a_failed_build_names_its_slot(call, rows):
    rows(fail=build_row(status="failed", failure_code="publish_test_failed", slot_no=1))
    response = call.request("projection-builder", "POST", f"/v1/builds/{BUILD}/fail",
                            json={"failure_code": "publish_test_failed", "step": "test"})
    assert response.status_code == 200
    assert response.json()["slot_no"] == 1 and "graph_slot_no" not in response.json()


# ------------------------------------------------------------------ the membership record (REG-26)


def test_reg_26_l1_the_builder_writes_the_record(call, rows):
    rows(write_membership={"build_id": BUILD, "count": 3, "sha256": repo.membership_sha256(IDS)})
    response = call.request("projection-builder", "PUT", f"/v1/builds/{BUILD}/membership", json=membership_body())
    assert response.status_code == 200 and response.json()["count"] == 3
    assert repo.write_membership.calls[0][0][1:5] == (BUILD, IDS, 3, repo.membership_sha256(IDS))


@pytest.mark.parametrize("body", [
    membership_body(entity_ids=["has space"], count=1),
    membership_body(sha256="xyz"),
    membership_body(count=-1),
    {"entity_ids": IDS, "count": 3},
    dict(membership_body(), walls=[]),
    {"entity_ids": [f"ISS-{n:05d}" for n in range(50001)], "count": 50001, "sha256": "0" * 64},
])
def test_reg_26_l1_a_body_that_is_not_a_record_is_validation_failed(call, rows, body):
    rows(write_membership={})
    response = call.request("projection-builder", "PUT", f"/v1/builds/{BUILD}/membership", json=body)
    assert error_code(response) == "validation_failed" and repo.write_membership.calls == []


def _membership_conn(build, recorded=None):
    executed = []

    class Cursor:
        def __init__(self, row):
            self.row = row

        async def fetchone(self):
            return self.row

    class Conn:
        async def execute(self, statement, params=()):
            executed.append(statement)
            if statement.startswith("SELECT b.build_id"):
                return Cursor(build)
            if "FROM reg.build_member_set" in statement:
                return Cursor(recorded)
            return Cursor(None)

    return Conn(), executed


def test_reg_26_l1_the_rules_of_the_record():
    sha = repo.membership_sha256(IDS)
    conn, executed = _membership_conn(build_row(status="testing"))
    assert asyncio.run(repo.write_membership(conn, BUILD, IDS, 3, sha, T0)) == {"build_id": BUILD, "count": 3,
                                                                               "sha256": sha}
    assert any(s.startswith("INSERT INTO reg.build_membership") for s in executed)
    assert any(s.startswith("INSERT INTO reg.build_member_set") for s in executed)
    conn, executed = _membership_conn(build_row(status="live"), {"count": 3, "sha256": sha})
    assert asyncio.run(repo.write_membership(conn, BUILD, IDS, 3, sha, T0))["count"] == 3  # again: nothing written
    assert not any(s.startswith("INSERT") for s in executed)
    other = ["ISS-GL-0001"]
    conn, _ = _membership_conn(build_row(status="testing"), {"count": 3, "sha256": sha})
    with pytest.raises(IfpError) as refused:
        asyncio.run(repo.write_membership(conn, BUILD, other, 1, repo.membership_sha256(other), T0))
    assert refused.value.code == "membership_already_recorded"
    for ids, count, digest in ((list(reversed(IDS)), 3, repo.membership_sha256(list(reversed(IDS)))),
                               (IDS + IDS[-1:], 4, repo.membership_sha256(IDS + IDS[-1:])), (IDS, 2, sha),
                               (IDS, 3, "0" * 64)):
        conn, _ = _membership_conn(build_row(status="testing"))
        with pytest.raises(IfpError) as refused:
            asyncio.run(repo.write_membership(conn, BUILD, ids, count, digest, T0))
        assert (refused.value.status, refused.value.code) == (422, "membership_mismatch")
    conn, _ = _membership_conn(build_row(status="live"))
    with pytest.raises(IfpError) as refused:
        asyncio.run(repo.write_membership(conn, BUILD, IDS, 3, sha, T0))
    assert refused.value.code == "build_state_conflict"


def test_reg_26_l1_the_hash_is_of_the_ids_joined_by_line_feeds():
    assert repo.membership_sha256(["A", "B"]) == hashlib.sha256(b"A\nB").hexdigest()
    assert repo.membership_sha256([]) == hashlib.sha256(b"").hexdigest()


# ------------------------------------------------------------------ restricted membership (REG-27 to REG-30)


@pytest.mark.parametrize("identity", QUERY_APIS)
def test_reg_29_the_answer_is_one_boolean_per_build_and_nothing_else(call, rows, identity):
    rows(restricted_membership={BUILD: True, OTHER_BUILD: None})
    response = call.request(identity, "POST", "/v1/builds/restricted-membership",
                            json={"build_ids": [BUILD, OTHER_BUILD]})
    assert response.status_code == 200
    assert response.json() == {"items": [{"build_id": BUILD, "holds_restricted_entity": True},
                                         {"build_id": OTHER_BUILD, "holds_restricted_entity": None}]}
    assert re.search(r"ISS-|walls|projection|wall_scope|count|_at\"", response.text) is None


def test_reg_29_no_wall_scope_is_taken(call, rows):
    rows(restricted_membership={BUILD: False})
    with_scope = call.request("query-api", "POST", "/v1/builds/restricted-membership",
                              json={"build_ids": [BUILD], "wall_scope": "eu-m001"})
    assert error_code(with_scope) == "validation_failed"


@pytest.mark.parametrize("identity", [i for i in IDENTITIES if i not in QUERY_APIS])
def test_reg_28_every_other_caller_of_the_membership_question_is_refused(call, rows, parts, identity):
    rows(restricted_membership={BUILD: False})
    response = call.request(identity, "POST", "/v1/builds/restricted-membership", json={"build_ids": [BUILD]})
    assert (response.status_code, error_code(response)) == (403, "caller_not_allowed")
    assert parts[2].transactions == []


@pytest.mark.parametrize("identity", QUERY_APIS + ("steward-query", "ask-service"))
def test_reg_28_a_query_api_instance_cannot_write_a_membership_record(call, rows, identity):
    rows(write_membership={})
    response = call.request(identity, "PUT", f"/v1/builds/{BUILD}/membership", json=membership_body())
    assert (response.status_code, error_code(response)) == (403, "caller_not_allowed")


@pytest.mark.parametrize("body", [{"build_ids": []}, {"build_ids": ["b_x"]},
                                  {"build_ids": ["b_" + format(n, "032x") for n in range(51)]}, {}])
def test_reg_27_l1_a_wrong_question_is_refused(call, rows, body):
    rows(restricted_membership={})
    response = call.request("query-api", "POST", "/v1/builds/restricted-membership", json=body)
    assert error_code(response) == "validation_failed"


def test_reg_27_l1_the_question_is_a_read_only_transaction(call, rows, parts):
    rows(restricted_membership={BUILD: False})
    call.request("query-api", "POST", "/v1/builds/restricted-membership", json={"build_ids": [BUILD]})
    assert parts[2].transactions == [{"read_only": True, "outcome": "committed"}]


def test_reg_27_l1_a_build_without_a_record_is_null_in_the_repository():
    class Cursor:
        async def fetchall(self):
            return [{"build_id": BUILD, "holds": False}, {"build_id": OTHER_BUILD, "holds": True}]

    class Conn:
        async def execute(self, statement, params=()):
            return Cursor()

    third = "b_" + "2" * 32
    answer = asyncio.run(repo.restricted_membership(Conn(), [BUILD, OTHER_BUILD, third]))
    assert answer == {BUILD: False, OTHER_BUILD: True, third: None}


def test_reg_30_the_builder_still_never_reads_restrictions(call, rows):
    rows(restrictions=[], last_restriction_change=None)
    response = call.request("projection-builder", "GET", "/v1/restrictions")
    assert (response.status_code, error_code(response)) == (403, "caller_not_allowed")


# ------------------------------------------------------------------ the migrations, as text


def _migration(path: str = MIGRATION) -> str:
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def test_reg_31_l1_the_record_cannot_be_deleted_or_changed_by_the_service():
    grants = [line for line in _migration().splitlines() if line.startswith("GRANT")]
    assert grants == ["GRANT SELECT, INSERT ON reg.build_membership, reg.build_member_set TO registry_app;"]
    assert "CREATE TRIGGER build_membership_guard BEFORE INSERT ON reg.build_membership" in _migration()
    assert "build_membership" not in _migration(ONE_POOL)  # branch 54 leaves the record as it is


def test_reg_33_l1_the_migration_of_branch_54_leaves_one_pool():
    text = _migration(ONE_POOL)
    assert "UPDATE reg.build SET slot_no = graph_slot_no" in text
    assert "DELETE FROM reg.slot WHERE pool = 'ontop'" in text
    assert "ALTER TABLE reg.build DROP COLUMN graph_slot_no;" in text
    assert "ALTER TABLE reg.slot DROP COLUMN pool;" in text
    assert "ALTER TABLE reg.slot ADD PRIMARY KEY (slot_no);" in text
    assert "CREATE UNIQUE INDEX slot_one_per_build ON reg.slot (build_id)" in text
    assert "CREATE UNIQUE INDEX build_one_per_slot ON reg.build (slot_no)" in text
    assert "a slot keeps its number" in text and "its pool" not in text.split("CREATE OR REPLACE FUNCTION")[1]
    assert not [line for line in text.splitlines() if line.startswith(("GRANT", "REVOKE"))]
    assert "graph_slot_no" not in repo.BUILD_COLUMNS and not hasattr(repo, "POOLS")
