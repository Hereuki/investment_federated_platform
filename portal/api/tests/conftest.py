"""Shared set-up: the environment the portal container gets from Compose.

The values are those of docs/contracts/topology.yaml (portal-<cell>, cell eu), with one
change: the unit tests use SQLite (PORTAL_DB_ENGINE=sqlite), so they need no database server.

Django reads its settings once per process. So the environment is set here, before Django
starts, and the tests about wrong settings run a new process each.
"""

import os

import pytest

ENV = {
    "IFP_CELL": "eu",
    "IFP_REGION": "EU",
    "IFP_SERVICE": "portal",
    "PORTAL_PUBLIC_URL": "http://localhost:8080",
    "PORTAL_DB_HOST": "portal-db-eu",
    "PORTAL_DB_NAME": ":memory:",
    "PORTAL_DB_USER": "portal_app",
    "PORTAL_DB_ENGINE": "sqlite",
    "IFP_PW_PORTAL_APP": "demo-eu-portal-app",
    "ASK_URL": "http://ask-service-eu:8000",
    "KEYCLOAK_ISSUER": "http://localhost:8082/realms/ifp",
    "KEYCLOAK_INTERNAL_URL": "http://keycloak:8080",
    "OIDC_CLIENT_ID": "ifp-portal-eu",
    "OIDC_CLIENT_SECRET": "demo-portal-eu-secret",
    "PLATFORM_AUDIENCE": "ifp-platform-eu",
    "SESSION_COOKIE_NAME": "ifp_eu_session",
    "CSRF_COOKIE_NAME": "ifp_eu_csrf",
    "COOKIE_SECURE": "false",
}

# Variables Python and pytest need themselves; everything else is removed.
_KEEP = ("PATH", "HOME", "LANG", "LC_ALL", "PYTHON", "PIP_", "GPG_KEY", "PYTEST_")

for _name in list(os.environ):
    if not _name.startswith(_KEEP):
        del os.environ[_name]
os.environ.update(ENV)
os.environ["DJANGO_SETTINGS_MODULE"] = "portal.settings"

import django  # noqa: E402

django.setup()


@pytest.fixture
def client():
    """Django's test client. A failing view gives a 500 response, as it does in the container."""
    from django.test import Client

    # The Host header a browser sends through the front door.
    return Client(raise_request_exception=False, headers={"host": "localhost:8080"})


@pytest.fixture
def portal_env():
    """A copy of the portal's environment, for tests that start a new process."""
    environment = {name: value for name, value in os.environ.items() if name.startswith(_KEEP)}
    environment.update(ENV)
    environment["DJANGO_SETTINGS_MODULE"] = "portal.settings"
    return environment


@pytest.fixture(autouse=True)
def others_ready(monkeypatch):
    """Keycloak and ask-service are not there in a unit test. Their two readiness checks answer
    "ready, local model not reported" unless a test replaces them (what the skeleton's stub of
    ask-service answers)."""
    from portal import health

    monkeypatch.setitem(health.READY_CHECKS, "keycloak", lambda: True)
    monkeypatch.setitem(health.READY_CHECKS, "ask", lambda: (True, False))
