"""The start of the service (api/registry-api.md, section 7; contract test 1; REG-17)."""

import json
import os

import httpx
import pytest

import reg

fresh = pytest.mark.skipif(os.environ.get("L2_FRESH") != "1",
                           reason="needs a project that was just started on empty volumes (checks/l2.sh)")


@fresh
def test_contract_01_first_start_gives_the_idle_slots_one_cell_state_row_and_release_loaded(first_start):
    # REGISTRY_SLOT_COUNT Ontop slots (9 in the fixture's state, reg.SLOTS) and the Neo4j pool
    assert [(slot["slot_no"], slot["state"], slot["build_id"], slot["generation"]) for slot in first_start["slots"]] \
        == [(number, "idle", None, 0) for number in range(1, reg.SLOTS + 1)]
    assert [(slot["slot_no"], slot["state"]) for slot in first_start["graph_slots"]] \
        == [(number, "idle") for number in range(1, reg.GRAPH_SLOTS + 1)]
    assert first_start["cell_state"] == [{"one_row": True, "last_restriction_change_at": None}]
    assert first_start["builds"] == 0
    loaded = [event for event in first_start["events"] if event["event_type"] == "release.loaded"]
    assert loaded and all(event["service"] == "registry-api" and event["outcome"] == "ok" for event in loaded)
    with open("/app/generated/release.json", encoding="utf-8") as handle:
        release = json.load(handle)
    for event in loaded:
        assert event["fields"] == {name: release[name] for name in (
            "release", "ontology_version", "compiler_version", "parts", "contract_versions")}
        assert event["ids"] == {"actor": "service:registry-api"}


@fresh
def test_reg_17_three_instances_started_against_one_database_apply_the_migration_once(first_start):
    """REG-17 (and DBP-08 on the real start path): the project starts four registry
    containers at the same moment against one empty database. The migration is recorded
    once, the slots were made once, and each instance that holds a release fingerprint
    wrote its own release.loaded."""
    assert first_start["migrations"] == [{"version": "0001", "name": "0001_registry.sql"},
                                         {"version": "0002", "name": "0002_neo4j_pool_and_membership.sql"}]
    assert len(first_start["slots"]) == reg.SLOTS
    loaded = [event for event in first_start["events"] if event["event_type"] == "release.loaded"]
    # registry-api-eu, its twin and the graph instance (branch 44); the bare image holds no release.json
    assert len(loaded) == 3
    for base in (reg.REGISTRY, reg.TWIN, reg.GRAPH):
        ready = httpx.get(base + "/readyz", timeout=10)
        assert ready.status_code == 200
        assert ready.json() == {"status": "ready", "checks": {"platform_db": True, "release_recorded": True}}


def test_reg_17_a_start_writes_release_loaded_before_a_route_is_served():
    """Both instances answer /v1/ routes, so both have their release.loaded (section 6)."""
    for base in (reg.REGISTRY, reg.TWIN):
        answer = reg.call("ask-service", "GET", "/v1/live-builds", params={"wall_scope": "eu-m001"}, base=base)
        assert answer.status_code == 200 and answer.json() == {"items": [], "next_cursor": None}


def test_the_image_as_the_platform_builds_it_today_starts_and_serves_no_route():
    """The third container is the image as the Dockerfile makes it from the repository, with
    generated/release.json taken away (l2/Dockerfile, target bare). It is healthy (so the stack
    starts), not ready, and answers 503 on every /v1/ route."""
    assert httpx.get(reg.BARE + "/healthz", timeout=10).json() == {"status": "ok", "service": "registry-api",
                                                                 "cell": "eu"}
    ready = httpx.get(reg.BARE + "/readyz", timeout=10)
    assert ready.status_code == 503
    assert ready.json()["checks"] == {"platform_db": True, "release_recorded": False}
    for identity, method, path, params, body in (
        ("ask-service", "GET", "/v1/live-builds", {"wall_scope": "eu-m001"}, None),
        ("query-api", "GET", "/v1/restrictions", None, None),
        ("projection-builder", "POST", "/v1/build-requests/claim", None, {}),
        ("first-builds", "POST", "/v1/build-requests", None, reg.standing_body("risk", "eu-m001")),
    ):
        answer = reg.call(identity, method, path, params=params, json=body, base=reg.BARE)
        assert (answer.status_code, reg.code(answer)) == (503, "registry_api_unavailable")
    assert reg.sql("SELECT count(*) AS n FROM reg.build_request")[0]["n"] == 0


def test_health_needs_no_credential_and_shows_nothing():
    for base in (reg.REGISTRY, reg.TWIN, reg.BARE):
        answer = httpx.get(base + "/healthz", timeout=10)
        assert answer.status_code == 200 and set(answer.json()) == {"status", "service", "cell"}
    for path in ("/", "/docs", "/openapi.json", "/v1", "/v1/", "/metrics"):
        assert httpx.get(reg.REGISTRY + path, timeout=10).status_code in (401, 404)
