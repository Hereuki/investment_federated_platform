"""Fixtures of the database tests (level L2). See ../../compose.test.yaml and ../../checks/l2.sh.

Tests without a marker are the main suite; each starts from fresh stand-ins. Tests marked
"phase" run in a step of checks/l2.sh, between two actions on the containers that a test cannot
do itself (restart the service, stop the database).
"""

import pytest

import ask


def pytest_configure(config):
    for name in ("phase", "after_start", "before_restart", "after_restart", "db_down", "after_restarts"):
        config.addinivalue_line("markers", f"{name}: see checks/l2.sh")


@pytest.fixture(scope="session", autouse=True)
def serving():
    for base in (ask.ASK, ask.TWIN):
        ask.wait_ready(base, path="/healthz")


@pytest.fixture(autouse=True)
def fresh(request):
    if request.node.get_closest_marker("phase") is None:
        ask.control("reset")
    yield
