"""The portal's L2 tests: the runner plays the browser (browser.py) against the real portal image,
the real Keycloak and a strict stand-in of ask-service, and reads portal-db as portal_owner.

Phases (pytest -m): the main suite is "not phase"; "before_db_restart" and "after_db_restart" are
run by checks/l2.sh around a restart of portal-db-eu (DBO-02).
"""

import json
import os
import urllib.request

import psycopg
import pytest

from browser import Browser

FAKE = os.environ["FAKE_ASK_URL"]


def pytest_configure(config):
    config.addinivalue_line("markers", "phase: a step of checks/l2.sh, not part of the main suite")
    config.addinivalue_line("markers", "before_db_restart: DBO-02, before portal-db-eu is restarted")
    config.addinivalue_line("markers", "after_db_restart: DBO-02, after portal-db-eu was restarted")


def fake(path: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(FAKE + path, data=data, method="GET" if data is None else "POST",
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read())


def received(path_prefix: str = "/v1/") -> list[dict]:
    return [r for r in fake("/_test/requests")["requests"] if r["path"].startswith(path_prefix)]


def db(role: str = "portal_owner", password: str | None = None, dbname: str = "portal", host: str | None = None):
    password = password if password is not None else os.environ["IFP_PW_" + role.upper()]
    return psycopg.connect(host=host or os.environ["PORTAL_DB_HOST"], port=5432, dbname=dbname, user=role,
                           password=password, connect_timeout=5, autocommit=True)


def query(sql: str, params=None, role: str = "portal_owner"):
    with db(role) as connection:
        cursor = connection.execute(sql, params or ())
        return cursor.fetchall() if cursor.description is not None else []


@pytest.fixture
def ask():
    fake("/_test/reset", {})
    return fake


@pytest.fixture
def browser():
    return Browser()


def turn_body(**changes) -> dict:
    body = {"question": "QMARK-L2-5150 What are the largest factor exposures of mandate M-EU-001?",
            "context_id": "eu-m001", "conversation_id": None, "agent": "automatic", "time": {"mode": "latest"},
            "shown_model_routes": ["local"], "build_if_missing": False, "cross_region": None}
    body.update(changes)
    return body
