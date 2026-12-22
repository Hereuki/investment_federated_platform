"""Fixtures of the database tests (level L2). See ../../compose.test.yaml and ../../checks/l2.sh.

Every test carries the marker of the step of checks/l2.sh it belongs to:

    main        after the platform's own ingest-batch-eu ran once on record-db-eu
    again       after a second run of the container (ING-12)
    scenario    fixture files, run in this process against the scratch server
    twin_prepare, twin_check      around two containers started at once (ING-17)
    regen       the regenerated migrations of ING-18, on record-db-eu
    restart_prepare, restart_check  around a restart of record-db-eu (DBR-02)
"""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

STATE_DIR = os.environ.get("TEST_STATE_DIR", "/state")
STEPS = ("main", "again", "scenario", "twin_prepare", "twin_check", "regen", "restart_prepare", "restart_check")


def pytest_configure(config):
    for name in STEPS:
        config.addinivalue_line("markers", f"{name}: a step of checks/l2.sh")


def pytest_collection_modifyitems(items):
    for item in items:
        if not any(item.get_closest_marker(name) for name in STEPS):
            raise pytest.UsageError(f"{item.nodeid} has no step marker")


def save(name: str, value) -> None:
    with open(os.path.join(STATE_DIR, name + ".json"), "w", encoding="utf-8") as handle:
        json.dump(value, handle, default=str, sort_keys=True)


def load(name: str):
    with open(os.path.join(STATE_DIR, name + ".json"), encoding="utf-8") as handle:
        return json.load(handle)
