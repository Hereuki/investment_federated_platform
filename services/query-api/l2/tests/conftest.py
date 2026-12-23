"""Markers of the L2 and L3 steps (checks/l2.sh runs one marker per step)."""

import pytest

MARKERS = {
    "l3": "the stack after first-builds: the slice check, the record, the audit trail, walls, restrictions",
    "contract": "QRY-27 (REST part): generated requests against the OpenAPI document of every agent contract",
    "fakereg": "QRY-12: a registry that points the session at a build of another wall scope",
    "prepare": "opens a session and keeps it in /scratch for the steps that stop a callee",
    "identity_altered": "case 13: the build_identity row of the live build was altered (l2.sh does it)",
    "session_down": "session-service stopped",
    "opa_down": "opa stopped",
    "registry_down": "registry-api stopped",
    "audit_down": "audit-service stopped",
    "slot_down": "the slot of the live build stopped",
    "release": "QRY-31: release.loaded of query-api in the audit trail",
    "platform": "branch 26: MCP with the official client, the platform operations on real builds and services",
    "fakereg_platform": "QRY-13: semantic_search and series_at with a registry that points at another scope's build",
    "sql": "QRY-29, case 34: query-api-sql-eu (QUERY_ENGINE=translated_sql) gives the facts of query-api-eu",
    "builds": "QRY-22 (branch 27): request_build followed to a live temporary build, the caps",
}


def pytest_configure(config):
    for name, text in MARKERS.items():
        config.addinivalue_line("markers", f"{name}: {text}")
