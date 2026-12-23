"""Shared set-up: the environment the portal container gets from Compose, and the fakes.

The values are those of docs/contracts/topology.yaml (portal-<cell>, cell eu), with two changes:
the unit tests use a SQLite file (PORTAL_DB_ENGINE=sqlite) instead of portal-db, and the key
files are throw-away ones made here. Keycloak and ask-service are fakes (tests/fakes.py) behind
httpx transports: the portal's own code (platform_client) makes the calls as in the container.

Django reads its settings once per process. So the environment is set here, before Django
starts, and the tests about wrong settings run a new process each.
"""

import os
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, "/app")

from core.export_document import write_key_files  # noqa: E402

KEYS_DIR = tempfile.mkdtemp(prefix="portal-test-keys-")
write_key_files(KEYS_DIR)
DB_FILE = os.path.join(tempfile.mkdtemp(prefix="portal-test-db-"), "portal.sqlite3")

ENV = {
    "IFP_CELL": "eu",
    "IFP_REGION": "EU",
    "IFP_SERVICE": "portal",
    "IFP_KEYS_DIR": KEYS_DIR,
    "PORTAL_PUBLIC_URL": "http://localhost:8080",
    "PORTAL_DB_HOST": "portal-db-eu",
    "PORTAL_DB_NAME": DB_FILE,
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

from django.core.management import call_command  # noqa: E402

call_command("migrate", interactive=False, verbosity=0)

import fakes  # noqa: E402


@pytest.fixture(autouse=True)
def clean_state():
    """Every test starts with empty portal tables and the clock running."""
    from ifp_common import clock

    from accounts.models import WebSession
    from contexts.models import LastContext
    from conversations.models import Conversation, TurnPointer
    from feedback.models import Feedback
    from library.models import Pin

    clock.unfreeze()
    for model in (TurnPointer, Conversation, LastContext, Feedback, Pin, WebSession):
        model.objects.all().delete()
    yield
    clock.unfreeze()


@pytest.fixture
def keycloak():
    """A fake Keycloak behind the portal's Keycloak client (platform_client.keycloak)."""
    from platform_client import keycloak as client

    fake = fakes.FakeKeycloak()
    client.set_transport(fake.transport())
    yield fake
    client.set_transport(None)


@pytest.fixture
def ask(keycloak):
    """A fake ask-service behind the portal's ask client (platform_client.ask). As strict as the
    real one: it checks the portal's assertion and the exchanged token on every call and refuses
    unknown fields."""
    from platform_client import ask as client

    fake = fakes.FakeAsk(keycloak)
    client.set_transports(fake.sync_transport(), fake.async_transport())
    yield fake
    client.set_transports(None, None)


@pytest.fixture
def client():
    """Django's test client, with Django's CSRF check switched on as in the container. A failing
    view gives a 500 response, as it does in the container."""
    from django.test import Client

    return Client(enforce_csrf_checks=True, raise_request_exception=False, headers={"host": "localhost:8080"})


@pytest.fixture
def browser(client, keycloak):
    """A browser that signs in (rob.risk unless told otherwise): fakes.Browser."""
    return fakes.Browser(client, keycloak)


@pytest.fixture
def portal_env():
    """A copy of the portal's environment, for tests that start a new process."""
    environment = {name: value for name, value in os.environ.items() if name.startswith(_KEEP)}
    environment.update(ENV)
    environment["DJANGO_SETTINGS_MODULE"] = "portal.settings"
    return environment


@pytest.fixture(autouse=True)
def others_ready(monkeypatch):
    """Keycloak and ask-service are fakes in a unit test. Their two readiness checks answer
    "ready, local model not reported" unless a test replaces them."""
    from core import health

    monkeypatch.setitem(health.READY_CHECKS, "keycloak", lambda: True)
    monkeypatch.setitem(health.READY_CHECKS, "ask", lambda: (True, False))


@pytest.fixture
def ifp_settings(monkeypatch):
    """Change one of the portal's settings for one test: ifp_settings(stream_silence_seconds=0.3)."""
    from django.conf import settings

    def change(**values):
        monkeypatch.setattr(settings, "IFP", settings.IFP.model_copy(update=values))

    return change
