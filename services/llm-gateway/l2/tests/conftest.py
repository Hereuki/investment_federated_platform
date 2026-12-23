"""Fixtures of the container tests (level L2). See ../../compose.test.yaml and ../../checks/l2.sh.

Tests without a marker are the main suite. Tests marked "phase" run in a step of checks/l2.sh,
between two actions on the containers that a test cannot do itself (stop the audit stand-in,
stop the session stand-in, stop opa, restart the gateway).
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import gw  # noqa: E402

PHASES = ("phase", "audit_down", "session_down", "opa_down", "restart_prepare", "restarted", "hosted", "no_key")


def pytest_configure(config):
    for name in PHASES:
        config.addinivalue_line("markers", f"{name}: see checks/l2.sh (hosted, no_key: checks/l2_hosted.sh)")


@pytest.fixture(scope="session")
def ready():
    return gw.wait_ready()
