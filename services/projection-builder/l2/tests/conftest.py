"""Markers of the L2 and L3 steps (checks/l2.sh runs one marker per step)."""

import pytest

MARKERS = {
    "first_start": "the serving server right after its first start (DBS-01, 04, 05)",
    "l2": "builds made in this process on the real databases, builder container stopped",
    "restart_check": "after serving-db was restarted (DBS-02)",
    "l3": "the stack with the builder running, after first-builds (slice check, BLD-15)",
    "rebuild": "BLD-17 and case 22: rebuild a live scope",
    "wrongtest": "BLD-16: a publish test fails, the old build stays live",
    "resumed": "BLD-23: the builder stopped in the middle of a build",
    "reconcile": "case 25: an unknown schema and a stray credential file",
    "twowall": "BLD-05: a row behind two walls (writes a fixture row into record-db; runs last)",
}


def pytest_configure(config):
    for name, text in MARKERS.items():
        config.addinivalue_line("markers", f"{name}: {text}")
