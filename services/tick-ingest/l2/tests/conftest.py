"""Fixtures of the L2 tests. See ../../compose.test.yaml and ../../checks/l2.sh.

Every test carries the marker of the step of checks/l2.sh it belongs to; between two steps the
script stops, starts or kills a container:

    main                         after tick-ingest-eu became healthy on the prepared databases
    audit_down, audit_back       around audit-service refusing every event (case 14, TIN-09)
    live_down, live_back         around live-db-eu stopped and started again (case 16)
    crash_publish, crash_check   around tick-ingest-eu killed after the record commit (case 15, TIN-07)
    broker_check                 after kafka-eu restarted (TIN-14)
    restart_check                after tick-ingest-eu and live-db-eu restarted (case 20, DBL-02)
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

STEPS = ("main", "audit_down", "audit_back", "live_down", "live_back", "crash_publish", "crash_check",
         "broker_check", "restart_check")


def pytest_configure(config):
    for name in STEPS:
        config.addinivalue_line("markers", f"{name}: a step of checks/l2.sh")


def pytest_collection_modifyitems(items):
    for item in items:
        if not any(item.get_closest_marker(name) for name in STEPS):
            raise pytest.UsageError(f"{item.nodeid} has no step marker")
