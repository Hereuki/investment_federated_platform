"""What the portal shares with every in-house service: health, errors, request id, logs,
settings, key files, the migration job (docs/contracts/api/portal.md, 2, 3, 6, 7.1, 10, 12;
README.md, section 4). Contract cases P12, P34, P35 and the start-up rules.
"""

import json
import os
import re
import sqlite3
import subprocess
import sys

import httpx
import pytest

from conftest import ENV
from core import health

HEADER = "X-IFP-Request-Id"


# ---------------------------------------------------------------- health (P12, P35)


@pytest.mark.parametrize("path", ["/healthz", "/api/healthz"])
def test_healthz_answers_200(client, path):
    response = client.get(path)
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "portal", "cell": "eu"}
    assert client.head(path).status_code == 200


@pytest.mark.parametrize("path", ["/readyz", "/api/readyz"])
def test_readyz_answers_200_when_the_database_keycloak_and_ask_service_answer(client, path):
    response = client.get(path)
    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "checks": {"portal_db": True, "keycloak": True, "ask_service": True, "local_model": False},
    }


def test_p35_local_model_is_reported_and_never_changes_the_status(client, monkeypatch):
    monkeypatch.setitem(health.READY_CHECKS, "ask", lambda: (True, True))
    response = client.get("/api/readyz")
    assert response.status_code == 200 and response.json()["checks"]["local_model"] is True
    monkeypatch.setitem(health.READY_CHECKS, "ask", lambda: (True, False))
    response = client.get("/api/readyz")
    assert response.status_code == 200 and response.json()["status"] == "ready"


@pytest.mark.parametrize("check, answer, name", [("keycloak", lambda: False, "keycloak"),
                                                 ("ask", lambda: (False, False), "ask_service"),
                                                 ("portal_db", lambda: False, "portal_db")])
def test_p12_readyz_answers_503_with_the_failing_check_named(client, monkeypatch, check, answer, name):
    monkeypatch.setitem(health.READY_CHECKS, check, answer)
    for path in ("/readyz", "/api/readyz"):
        response = client.get(path)
        assert response.status_code == 503 and response.json()["status"] == "not_ready"
        assert response.json()["checks"][name] is False


def test_the_checks_ask_the_addresses_of_the_contract_without_a_credential(monkeypatch):
    """keycloak: the JWKS address at the inside address; ask_service: {ASK_URL}/readyz, whose
    body also gives local_model. Both through platform_client."""
    from platform_client import ask, keycloak

    asked = []
    answers = {"/realms/ifp/protocol/openid-connect/certs": (200, {"keys": []}),
               "/readyz": (200, {"status": "ready", "checks": {"local_model": True}})}

    def handler(request):
        asked.append((str(request.url), request.headers.get("authorization"), request.headers.get("cookie"),
                      request.headers.get("x-ifp-assertion")))
        status, body = answers.get(request.url.path, (404, {}))
        return httpx.Response(status, json=body)

    keycloak.set_transport(httpx.MockTransport(handler))
    ask.set_transports(httpx.MockTransport(handler), None)
    try:
        assert keycloak.jwks_ready() is True
        assert ask.readyz() == (True, True)
        answers["/readyz"] = (200, {"status": "ready", "checks": {}})
        assert ask.readyz() == (True, False)
        answers["/readyz"] = (503, {"status": "not_ready", "checks": {"local_model": True}})
        assert ask.readyz() == (False, True)
        answers["/realms/ifp/protocol/openid-connect/certs"] = (404, {})
        assert keycloak.jwks_ready() is False
    finally:
        keycloak.set_transport(None)
        ask.set_transports(None, None)
    urls = {url for url, _, _, _ in asked}
    assert urls == {"http://keycloak:8080/realms/ifp/protocol/openid-connect/certs", "http://ask-service-eu:8000/readyz"}
    assert all(a is None and c is None and s is None for _, a, c, s in asked)


def test_the_checks_are_false_when_nothing_answers():
    from platform_client import ask, keycloak

    def down(request):
        raise httpx.ConnectError("down")

    keycloak.set_transport(httpx.MockTransport(down))
    ask.set_transports(httpx.MockTransport(down), None)
    try:
        assert keycloak.jwks_ready() is False and ask.readyz() == (False, False)
    finally:
        keycloak.set_transport(None)
        ask.set_transports(None, None)


def test_the_database_check_is_false_when_the_query_fails(monkeypatch, capsys):
    class Broken:
        def cursor(self):
            raise ConnectionError("cannot reach the database at secret-host")

    monkeypatch.setattr(health, "connection", Broken())
    assert health.database_ready() is False
    assert "secret-host" not in capsys.readouterr().out


def test_portal_db_down_is_503_portal_db_unavailable_except_healthz(browser, monkeypatch):
    from django.db import DatabaseError

    from accounts import sessions

    browser.sign_in()

    def broken(request):
        raise DatabaseError("connection refused at portal-db-eu")

    monkeypatch.setattr(sessions, "from_request", broken)
    for path in ("/api/v1/contexts", "/api/v1/me", "/api/v1/conversations"):
        response = browser.get(path)
        assert response.status_code == 503 and response.json()["error"]["code"] == "portal_db_unavailable"
    assert browser.get("/healthz").status_code == 200


# ---------------------------------------------------------------- errors


@pytest.mark.parametrize("path", ["/", "/nothing-here", "/api/", "/api/other", "/admin/"])
def test_an_unknown_path_answers_404_not_found_with_the_standard_error_body(client, path):
    response = client.get(path)
    assert response.status_code == 404
    assert response.json() == {
        "error": {"code": "not_found", "message": "Nothing was found at this address.", "audit_ref": None}
    }


def test_an_unknown_path_under_api_v1_is_404_for_a_signed_in_person_and_401_otherwise(browser, client):
    assert client.get("/api/v1/nothing").status_code == 401
    browser.sign_in()
    assert browser.get("/api/v1/nothing").status_code == 404


def test_p34_docs_are_404_and_the_openapi_document_needs_a_session(browser, client):
    assert client.get("/api/docs").status_code == 404
    assert client.get("/api/openapi.json").status_code == 401
    browser.sign_in()
    document = browser.get("/api/openapi.json")
    assert document.status_code == 200 and "/api/v1/turns" in document.json()["paths"]


@pytest.mark.parametrize("path", ["/healthz", "/api/healthz", "/readyz", "/api/readyz"])
def test_a_wrong_method_answers_405_with_the_standard_error_body(client, path):
    response = client.post(path)
    assert response.status_code == 405
    assert response.json()["error"]["code"] == "method_not_allowed"
    assert set(response.json()) == {"error"}


def test_an_unhandled_exception_answers_500_without_details(client, monkeypatch, capsys):
    def explode():
        raise RuntimeError("the secret fact value 4.2")

    monkeypatch.setitem(health.READY_CHECKS, "portal_db", explode)
    for path in ("/readyz", "/api/readyz"):
        response = client.get(path)
        assert response.status_code == 500
        assert response.json() == {
            "error": {"code": "internal_error", "message": "An internal error occurred.", "audit_ref": None}
        }
    out = capsys.readouterr().out
    assert "secret fact value" not in out
    events = [json.loads(line) for line in out.splitlines() if line.strip()]
    assert any(e["event"] == "internal_error" and e["detail"]["exception"] == "RuntimeError" for e in events)


@pytest.mark.parametrize("path", ["/healthz", "/api/readyz", "/api/v1/contexts"])
def test_another_host_header_is_refused_with_the_standard_error_body(client, path):
    response = client.get(path, headers={"host": "evil.example"})
    assert response.status_code == 400
    assert response.json() == {
        "error": {"code": "request_refused", "message": "The request was refused.", "audit_ref": None}
    }


@pytest.mark.parametrize("host", ["localhost:8080", "127.0.0.1:8000", "edge:8080", "portal-eu:8000"])
def test_the_hosts_the_portal_is_reached_by_are_allowed(client, host):
    assert client.get("/api/readyz", headers={"host": host}).status_code == 200


def test_every_response_says_no_store(client, browser):
    for response in (client.get("/healthz"), client.get("/api/v1/me"), client.get("/api/v1/contexts"),
                     client.get("/nothing")):
        assert response["Cache-Control"] == "no-store"


def test_no_cross_origin_header_is_sent(client):
    response = client.get("/api/v1/me", headers={"Origin": "http://evil.example"})
    assert not any(name.lower().startswith("access-control-") for name in response.headers)


# ---------------------------------------------------------------- request id and logs


def test_every_request_gets_a_new_id_and_a_browsers_value_is_ignored(client):
    given = "0f3b6c1d2e4a49b5a7c8d9e0f1a2b3c4"
    for path in ("/api/healthz", "/api/v1/anything", "/nothing-here"):
        got = client.get(path, headers={HEADER: given}).headers[HEADER]
        assert re.fullmatch(r"[0-9a-f]{32}", got) and got != given


def test_one_json_log_line_per_request_with_the_route_pattern_never_the_path(browser, capsys):
    browser.sign_in()
    capsys.readouterr()
    browser.get("/api/v1/conversations/cnv_" + "c" * 32 + "?secret=query")
    out = capsys.readouterr().out
    assert "cnv_" + "c" * 32 not in out and "secret=query" not in out
    lines = [json.loads(line) for line in out.splitlines() if line.strip()]
    requests = [line for line in lines if line["event"] == "request"]
    assert len(requests) == 1
    line = requests[0]
    assert line["service"] == "portal" and line["cell"] == "eu" and re.fullmatch(r"[0-9a-f]{32}",
                                                                                 line["ids"]["request_id"])
    assert line["detail"]["status"] == 404 and line["detail"]["method"] == "GET"
    assert line["detail"]["route"] == "api/v1/conversations/<conversation_id>"


# ---------------------------------------------------------------- settings and key files


def test_cookie_names_come_from_the_environment_and_carry_the_cell():
    from django.conf import settings

    assert settings.SESSION_COOKIE_NAME == "ifp_eu_session"
    assert settings.CSRF_COOKIE_NAME == "ifp_eu_csrf"
    assert settings.IFP.login_cookie_name == "ifp_eu_login"
    assert settings.SESSION_COOKIE_SECURE is False and settings.CSRF_COOKIE_HTTPONLY is False
    assert settings.CSRF_TRUSTED_ORIGINS == ["http://localhost:8080"]
    assert settings.DEBUG is False


def test_the_defaults_built_into_the_image():
    from django.conf import settings

    ifp = settings.IFP
    assert (ifp.session_idle_seconds, ifp.session_max_seconds, ifp.portal_question_max_chars) == (1800, 28800, 2000)
    assert (ifp.ask_timeout_seconds, ifp.relay_timeout_seconds, ifp.stream_silence_seconds) == (10, 150, 45)
    assert ifp.portal_dev_docs is False
    assert ifp.allowed_hosts() == ["localhost", "127.0.0.1", "edge", "portal-eu"]


def test_secrets_are_not_printed():
    from django.conf import settings

    assert "demo-portal-eu-secret" not in repr(settings.IFP)


def run(code_or_module, environment):
    return subprocess.run([sys.executable, *code_or_module], cwd="/app", env=environment, capture_output=True,
                          text=True)


@pytest.mark.parametrize("name", ["IFP_CELL", "IFP_REGION", "IFP_SERVICE", "PORTAL_PUBLIC_URL", "PORTAL_DB_HOST",
                                  "PORTAL_DB_NAME", "PORTAL_DB_USER", "ASK_URL", "KEYCLOAK_ISSUER",
                                  "KEYCLOAK_INTERNAL_URL", "OIDC_CLIENT_ID", "OIDC_CLIENT_SECRET", "PLATFORM_AUDIENCE",
                                  "SESSION_COOKIE_NAME", "CSRF_COOKIE_NAME", "COOKIE_SECURE"])
def test_a_missing_setting_is_named(monkeypatch, name):
    from portal import config

    monkeypatch.delenv(name)
    with pytest.raises(SystemExit) as stopped:
        config.load()
    assert name in str(stopped.value)


def test_a_missing_setting_stops_the_start_with_a_clear_message(portal_env):
    del portal_env["ASK_URL"]
    result = run(["-c", "import portal.asgi"], portal_env)
    assert result.returncode != 0
    assert "cannot start: missing required setting ASK_URL" in result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize("name", ["assertion.key", "django-secret.key", "token-enc.key"])
def test_a_missing_key_file_stops_the_start(portal_env, tmp_path, name):
    from core.export_document import write_key_files

    write_key_files(str(tmp_path))
    os.chmod(tmp_path / "own" / name, 0o600)
    os.remove(tmp_path / "own" / name)
    portal_env["IFP_KEYS_DIR"] = str(tmp_path)
    result = run(["-c", "import portal.asgi"], portal_env)
    assert result.returncode != 0
    assert f"portal cannot start: The key file {tmp_path}/own/{name} is missing." in result.stderr
    assert "Traceback" not in result.stderr


def test_a_key_file_readable_by_others_stops_the_start(portal_env, tmp_path):
    from core.export_document import write_key_files

    write_key_files(str(tmp_path))
    os.chmod(tmp_path / "own" / "token-enc.key", 0o444)
    portal_env["IFP_KEYS_DIR"] = str(tmp_path)
    result = run(["-c", "import portal.asgi"], portal_env)
    assert result.returncode != 0 and "must be mode 0400" in result.stderr


def test_the_database_password_comes_from_ifp_pw_role(portal_env):
    del portal_env["PORTAL_DB_ENGINE"]  # PostgreSQL, as in the containers; nothing connects here
    code = ("import django; django.setup(); from django.conf import settings as s; d = s.DATABASES['default']; "
            "print(d['ENGINE'], d['HOST'], d['NAME'], d['USER'], d['PASSWORD'])")
    portal_env["PORTAL_DB_NAME"] = "portal"
    result = run(["-c", code], portal_env)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().splitlines()[-1] == (
        "django.db.backends.postgresql portal-db-eu portal portal_app demo-eu-portal-app")
    del portal_env["IFP_PW_PORTAL_APP"]
    result = run(["-c", code], portal_env)
    assert result.returncode != 0 and "missing required setting IFP_PW_PORTAL_APP" in result.stderr


def test_the_image_refuses_another_service_name(portal_env):
    portal_env["IFP_SERVICE"] = "some-other-service"
    result = run(["-m", "portal"], portal_env)
    assert result.returncode != 0
    assert "IFP_SERVICE must be portal or portal-migrate" in result.stderr
    assert "Traceback" not in result.stderr


def test_the_django_secret_key_is_the_key_file():
    from django.conf import settings

    with open(os.path.join(ENV["IFP_KEYS_DIR"], "own", "django-secret.key"), encoding="ascii") as handle:
        assert settings.SECRET_KEY == handle.read().strip()


# ---------------------------------------------------------------- the migration job (DBO-06 in small)


def migrate_env(portal_env, database):
    """The environment of portal-migrate-<cell>: the common variables and the database only. No keys."""
    environment = {name: value for name, value in portal_env.items() if name not in ENV}
    environment.update({"IFP_CELL": "eu", "IFP_REGION": "EU", "IFP_SERVICE": "portal-migrate",
                        "PORTAL_DB_HOST": "portal-db-eu", "PORTAL_DB_NAME": str(database),
                        "PORTAL_DB_USER": "portal_owner", "PORTAL_DB_ENGINE": "sqlite"})
    return environment


TABLES = {"accounts_websession", "contexts_lastcontext", "conversations_conversation", "conversations_turnpointer",
          "feedback_feedback", "library_pin", "django_migrations", "django_content_type"}


def test_the_migration_job_creates_the_tables_of_the_contract_and_can_run_again(portal_env, tmp_path):
    database = tmp_path / "portal.sqlite3"
    environment = migrate_env(portal_env, database)
    first = run(["-m", "portal"], environment)
    assert first.returncode == 0, first.stderr
    events = [json.loads(line) for line in first.stdout.splitlines() if line.strip()]
    assert [e["event"] for e in events] == ["portal_migrate.started", "portal_migrate.done"]
    assert events[0]["service"] == "portal-migrate" and events[1]["detail"]["applied"] >= 6
    with sqlite3.connect(database) as db:
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert TABLES <= tables
    assert not any(name.startswith(("auth_", "django_session", "django_admin")) for name in tables)
    second = run(["-m", "portal"], environment)
    assert second.returncode == 0, second.stderr
    events = [json.loads(line) for line in second.stdout.splitlines() if line.strip()]
    assert events[-1]["event"] == "portal_migrate.done" and events[-1]["detail"]["applied"] == 0


def test_the_migration_job_needs_only_the_database_settings(portal_env, tmp_path):
    environment = migrate_env(portal_env, tmp_path / "portal.sqlite3")
    assert "ASK_URL" not in environment and "OIDC_CLIENT_SECRET" not in environment
    assert "IFP_KEYS_DIR" not in environment
    assert run(["-m", "portal"], environment).returncode == 0
    del environment["PORTAL_DB_USER"]
    result = run(["-m", "portal"], environment)
    assert result.returncode != 0 and "missing required setting PORTAL_DB_USER" in result.stderr


def test_manage_py_migrate_and_purge_sessions_work(portal_env, tmp_path):
    environment = migrate_env(portal_env, tmp_path / "portal.sqlite3")
    assert run(["manage.py", "migrate", "--noinput"], environment).returncode == 0
    portal_env["PORTAL_DB_NAME"] = str(tmp_path / "portal.sqlite3")
    result = run(["manage.py", "purge_sessions"], portal_env)
    assert result.returncode == 0 and '"sessions_purged"' in result.stdout


def test_no_migration_is_missing(portal_env, tmp_path):
    environment = migrate_env(portal_env, tmp_path / "portal.sqlite3")
    result = run(["manage.py", "makemigrations", "--check", "--dry-run"], environment)
    assert result.returncode == 0, result.stdout + result.stderr


def test_export_openapi_schema_writes_the_document(portal_env, tmp_path):
    result = run(["manage.py", "export_openapi_schema", "--output", str(tmp_path / "doc.json")], portal_env)
    assert result.returncode == 0, result.stderr
    assert json.loads((tmp_path / "doc.json").read_text())["info"]["title"] == "portal"
