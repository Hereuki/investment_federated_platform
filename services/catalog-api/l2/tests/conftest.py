"""Fixtures of the database tests (level L2). See ../../compose.test.yaml and ../../checks/l2.sh.

Tests without a marker are the main suite: each starts from an empty catalog. Tests marked
"phase" run in a step of checks/l2.sh, between two actions on the containers that a test
cannot do itself (stop the audit stand-in, stop the database, restart the service).
"""

import json
import os
import sys
import time

import httpx
import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cat  # noqa: E402

STATE_DIR = os.environ.get("TEST_STATE_DIR", "/state")
PHASES = ("phase", "audit_down", "audit_back", "db_prepare", "db_down", "db_back", "restart_prepare",
          "restart_check")


def pytest_configure(config):
    for name in PHASES:
        config.addinivalue_line("markers", f"{name}: see checks/l2.sh")


def _is_phase(item) -> bool:
    return item.get_closest_marker("phase") is not None


@pytest.fixture(scope="session")
def serving():
    """Both instances have written release.loaded (they retry until audit-service answers)."""
    deadline = time.monotonic() + 90
    for base in (cat.CATALOG, cat.TWIN):
        while httpx.get(base + "/readyz", timeout=10).status_code != 200:
            assert time.monotonic() < deadline, f"{base} is not ready"
            time.sleep(0.5)


@pytest.fixture(scope="session")
def first_start(serving):
    """What the catalog looked like before the first test touched it."""
    return {
        "migrations": cat.sql("SELECT version, name FROM cat.schema_migration ORDER BY version"),
        "events": cat.audit_events(),
    }


@pytest.fixture(autouse=True)
def clean(request):
    if _is_phase(request.node):
        yield
        return
    request.getfixturevalue("first_start")  # read before the first test empties anything
    cat.reset()
    yield
    cat.audit_mode("ok")


def save(name: str, value) -> None:
    with open(os.path.join(STATE_DIR, name + ".json"), "w", encoding="utf-8") as handle:
        json.dump(value, handle, default=str, sort_keys=True)


def load(name: str):
    with open(os.path.join(STATE_DIR, name + ".json"), encoding="utf-8") as handle:
        return json.load(handle)
