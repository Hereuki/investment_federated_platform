"""Fixtures of the database tests (level L2). See ../../compose.test.yaml and ../../checks/l2.sh.

Tests without a marker are the main suite: each starts from an empty registry and an empty
audit stand-in, and after each the rules of the registry's state are checked on the tables.
Tests marked "phase" run in a step of checks/l2.sh, between two actions on the containers
that a test cannot do itself (stop the audit stand-in, stop the database, kill the service).
"""

import json
import os
import time

import httpx
import pytest

import reg

STATE_DIR = os.environ.get("TEST_STATE_DIR", "/state")


def pytest_configure(config):
    for name in ("phase", "audit_prepare", "audit_down", "audit_back", "db_prepare", "db_down", "db_back",
                 "kill_prepare", "kill_check", "kill_after", "reset_only", "slow"):
        config.addinivalue_line("markers", f"{name}: see checks/l2.sh")


def _is_phase(item) -> bool:
    return item.get_closest_marker("phase") is not None


@pytest.fixture(scope="session")
def first_start(serving):
    """What the registry looked like before the first test touched it."""
    return {
        "slots": reg.sql("SELECT * FROM reg.slot WHERE pool = 'ontop' ORDER BY slot_no"),
        "graph_slots": reg.sql("SELECT * FROM reg.slot WHERE pool = 'neo4j' ORDER BY slot_no"),
        "cell_state": reg.sql("SELECT * FROM reg.cell_state"),
        "migrations": reg.sql("SELECT version, name FROM reg.schema_migration ORDER BY version"),
        "builds": reg.sql("SELECT count(*) AS n FROM reg.build")[0]["n"],
        "events": reg.audit_events(),
    }


@pytest.fixture(scope="session")
def serving():
    """Both instances have written release.loaded (they retry until audit-service answers)."""
    deadline = time.monotonic() + 90
    for base in (reg.REGISTRY, reg.TWIN):
        while httpx.get(base + "/readyz", timeout=10).status_code != 200:
            assert time.monotonic() < deadline, f"{base} is not ready"
            time.sleep(0.5)


@pytest.fixture(autouse=True)
def clean(request):
    if _is_phase(request.node):
        yield
        return
    request.getfixturevalue("serving")
    request.getfixturevalue("first_start")  # read before the first test empties the tables
    reg.audit_reset()
    reg.reset_state()
    yield
    reg.audit_mode("ok")
    assert reg.problems() == []


@pytest.fixture(scope="session")
def racers():
    pool = reg.Racers(14)
    yield pool
    pool.close()


def save(name: str, value) -> None:
    with open(os.path.join(STATE_DIR, name + ".json"), "w", encoding="utf-8") as handle:
        json.dump(value, handle, default=str, sort_keys=True)


def load(name: str):
    with open(os.path.join(STATE_DIR, name + ".json"), encoding="utf-8") as handle:
        return json.load(handle)
