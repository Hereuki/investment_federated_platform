"""Fixtures of the database tests (level L2). See ../../compose.test.yaml and ../../checks/l2.sh.

Tests without a marker are the main suite; each starts from an empty audit stand-in in mode
"ok" and a realm that answers. Tests marked "phase" run in a step of checks/l2.sh, between two
actions on the containers that a test cannot do itself (restart the service, stop opa, stop
the database).
"""

import time

import httpx
import pytest

import ses


def pytest_configure(config):
    for name in ("phase", "restarted", "opa_down", "db_down", "db_back"):
        config.addinivalue_line("markers", f"{name}: see checks/l2.sh")


def _is_phase(item) -> bool:
    return item.get_closest_marker("phase") is not None


@pytest.fixture(scope="session")
def serving():
    """Both instances are ready: database, keys, Keycloak's keys, opa, the audit service."""
    for base in (ses.SESSION, ses.TWIN):
        ses.wait_ready(base)


@pytest.fixture(scope="session")
def first_start(serving):
    """What the trail and the database looked like before the first test touched them."""
    deadline = time.monotonic() + 60
    while len(ses.audit_events("release.loaded")) < 2 and time.monotonic() < deadline:
        time.sleep(0.5)
    return {
        "migrations": ses.sql("SELECT version, name FROM ses.schema_migration ORDER BY version"),
        "release_events": ses.audit_events("release.loaded"),
    }


@pytest.fixture(autouse=True)
def clean(request):
    if _is_phase(request.node):
        yield
        return
    request.getfixturevalue("first_start")
    ses.audit_reset()
    ses.keycloak_up(True)
    yield
    ses.audit_mode("ok")
    ses.keycloak_up(True)


def get(base: str, path: str) -> httpx.Response:
    return httpx.get(base + path, timeout=10)
