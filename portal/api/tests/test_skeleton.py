"""Skeleton cases of the portal (see TESTPLAN.md)."""

import json
import re
import sqlite3
import subprocess
import sys

import pytest

from conftest import ENV
from portal import health
from portal.api import NOT_IMPLEMENTED_MESSAGE

HEADER = "X-IFP-Request-Id"
NOT_IMPLEMENTED = {"error": {"code": "not_implemented", "message": NOT_IMPLEMENTED_MESSAGE, "audit_ref": None}}


# ---------------------------------------------------------------- health


@pytest.mark.parametrize("path", ["/healthz", "/api/healthz"])
def test_healthz_answers_200(client, path):
    response = client.get(path)
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "portal", "cell": "eu"}


@pytest.mark.parametrize("path", ["/readyz", "/api/readyz"])
def test_readyz_answers_200_when_the_database_keycloak_and_ask_service_answer(client, others_ready, path):
    response = client.get(path)
    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "checks": {"portal_db": True, "keycloak": True, "ask_service": True, "local_model": False},
    }


def test_local_model_is_reported_and_never_changes_the_status(client, monkeypatch, others_ready):
    monkeypatch.setitem(health.READY_CHECKS, "ask", lambda: (True, True))
    response = client.get("/api/readyz")
    assert response.status_code == 200 and response.json()["checks"]["local_model"] is True
    monkeypatch.setitem(health.READY_CHECKS, "ask", lambda: (True, False))
    assert client.get("/api/readyz").status_code == 200


@pytest.mark.parametrize("check, answer", [("keycloak", lambda: False), ("ask", lambda: (False, False))])
def test_readyz_answers_503_when_keycloak_or_ask_service_does_not_answer(client, monkeypatch, others_ready, check, answer):
    monkeypatch.setitem(health.READY_CHECKS, check, answer)
    response = client.get("/readyz")
    assert response.status_code == 503 and response.json()["status"] == "not_ready"
    assert response.json()["checks"]["portal_db"] is True


def test_the_checks_ask_the_addresses_of_the_contract(monkeypatch):
    """keycloak: the JWKS address at the inside address; ask_service: {ASK_URL}/readyz, whose
    body also gives local_model. The two servers are small ones on 127.0.0.1."""
    import http.server
    import threading
    from types import SimpleNamespace

    answers = {
        "/realms/ifp/protocol/openid-connect/certs": (200, {"keys": []}),
        "/readyz": (200, {"status": "ready", "checks": {"local_model": True}}),
    }
    asked = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            asked.append((self.path, self.headers.get("Authorization"), self.headers.get("Cookie")))
            status, body = answers.get(self.path, (404, {}))
            raw = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        from django.conf import settings

        monkeypatch.setattr(settings, "IFP", SimpleNamespace(
            keycloak_issuer="http://localhost:8082/realms/ifp", keycloak_internal_url=base, ask_url=base))
        assert health.jwks_url() == base + "/realms/ifp/protocol/openid-connect/certs"
        assert health.keycloak_ready() is True
        assert health.ask_service_checks() == (True, True)
        answers["/readyz"] = (200, {"status": "ready", "checks": {}})  # a stub that does not report it
        assert health.ask_service_checks() == (True, False)
        answers["/readyz"] = (503, {"status": "not_ready", "checks": {"local_model": True}})
        assert health.ask_service_checks() == (False, True)
        answers["/realms/ifp/protocol/openid-connect/certs"] = (404, {})
        assert health.keycloak_ready() is False
        monkeypatch.setattr(settings, "IFP", SimpleNamespace(
            keycloak_issuer="http://localhost:8082/realms/ifp", keycloak_internal_url="http://127.0.0.1:9",
            ask_url="http://127.0.0.1:9"))
        assert health.keycloak_ready() is False and health.ask_service_checks() == (False, False)
    finally:
        server.shutdown()
        server.server_close()
    assert asked and all(authorization is None and cookie is None for _, authorization, cookie in asked)


@pytest.mark.parametrize("path", ["/readyz", "/api/readyz"])
def test_readyz_answers_503_with_its_own_body_when_the_database_does_not_answer(client, monkeypatch, others_ready, path):
    monkeypatch.setitem(health.READY_CHECKS, "portal_db", lambda: False)
    response = client.get(path)
    assert response.status_code == 503
    assert response.json() == {
        "status": "not_ready",
        "checks": {"portal_db": False, "keycloak": True, "ask_service": True, "local_model": False},
    }


def test_the_database_check_is_false_when_the_query_fails(monkeypatch, capsys):
    class Broken:
        def cursor(self):
            raise ConnectionError("cannot reach the database at secret-host")

        def close(self):
            pass

    monkeypatch.setattr(health, "connection", Broken())
    assert health.database_ready() is False
    assert "secret-host" not in capsys.readouterr().out


# ---------------------------------------------------------------- 501 and other errors


@pytest.mark.parametrize("method", ["get", "post", "put", "patch", "delete"])
@pytest.mark.parametrize("path", ["/api/v1/conversations", "/api/v1/conversations/x/turns", "/api/v1/", "/api/v1"])
def test_everything_under_api_v1_answers_501_with_the_standard_error_body(client, method, path):
    response = getattr(client, method)(path)
    assert response.status_code == 501
    assert response.json() == NOT_IMPLEMENTED


@pytest.mark.parametrize("path", ["/", "/nothing-here", "/api/", "/api/other", "/admin/", "/api/docs", "/api/openapi.json"])
def test_an_unknown_path_answers_404_not_found_with_the_standard_error_body(client, path):
    response = client.get(path)
    assert response.status_code == 404
    assert response.json() == {
        "error": {"code": "not_found", "message": "Nothing was found at this address.", "audit_ref": None}
    }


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


# ---------------------------------------------------------------- request id and logs


def test_a_request_without_an_id_gets_one(client):
    assert re.fullmatch(r"[0-9a-f]{32}", client.get("/healthz").headers[HEADER])


def test_an_incoming_id_is_returned_unchanged_also_on_errors(client):
    given = "0f3b6c1d2e4a49b5a7c8d9e0f1a2b3c4"
    for path in ("/api/healthz", "/api/v1/anything", "/nothing-here"):
        assert client.get(path, headers={HEADER: given}).headers[HEADER] == given


def test_a_malformed_incoming_id_is_replaced(client):
    response = client.get("/healthz", headers={HEADER: "not-an-id"})
    assert re.fullmatch(r"[0-9a-f]{32}", response.headers[HEADER])


def test_one_json_log_line_per_request_without_the_path(client, capsys):
    given = "0f3b6c1d2e4a49b5a7c8d9e0f1a2b3c4"
    client.get("/api/v1/conversations/secret-looking-id", headers={HEADER: given})
    out = capsys.readouterr().out
    assert "secret-looking-id" not in out
    lines = [json.loads(line) for line in out.splitlines() if line.strip()]
    requests = [line for line in lines if line["event"] == "http.request"]
    assert len(requests) == 1
    assert requests[0]["service"] == "portal"
    assert requests[0]["cell"] == "eu"
    assert requests[0]["ids"] == {"request_id": given}
    assert requests[0]["detail"]["status"] == 501
    assert requests[0]["detail"]["method"] == "GET"


# ---------------------------------------------------------------- settings


def test_cookie_names_come_from_the_environment_and_carry_the_cell():
    from django.conf import settings

    assert settings.SESSION_COOKIE_NAME == "ifp_eu_session"
    assert settings.CSRF_COOKIE_NAME == "ifp_eu_csrf"
    assert settings.SESSION_COOKIE_SECURE is False
    assert settings.SESSION_COOKIE_HTTPONLY is True
    assert settings.SESSION_COOKIE_SAMESITE == "Lax"
    assert settings.DEBUG is False


def test_secrets_are_not_printed():
    from django.conf import settings

    assert "demo-portal-eu-secret" not in repr(settings.IFP)


def run(code_or_module, environment):
    return subprocess.run(
        [sys.executable, *code_or_module], cwd="/app", env=environment, capture_output=True, text=True
    )


@pytest.mark.parametrize(
    "name",
    [
        "IFP_CELL",
        "IFP_REGION",
        "IFP_SERVICE",
        "PORTAL_PUBLIC_URL",
        "PORTAL_DB_HOST",
        "PORTAL_DB_NAME",
        "PORTAL_DB_USER",
        "ASK_URL",
        "KEYCLOAK_ISSUER",
        "KEYCLOAK_INTERNAL_URL",
        "OIDC_CLIENT_ID",
        "OIDC_CLIENT_SECRET",
        "PLATFORM_AUDIENCE",
        "SESSION_COOKIE_NAME",
        "CSRF_COOKIE_NAME",
        "COOKIE_SECURE",
    ],
)
def test_a_missing_setting_is_named(monkeypatch, capsys, name):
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


def test_the_database_password_comes_from_ifp_pw_role(portal_env):
    del portal_env["PORTAL_DB_ENGINE"]  # PostgreSQL, as in the containers; nothing connects here
    code = "import django; django.setup(); from django.conf import settings as s; d = s.DATABASES['default']; print(d['ENGINE'], d['HOST'], d['NAME'], d['USER'], d['PASSWORD'])"
    portal_env["PORTAL_DB_NAME"] = "portal"
    result = run(["-c", code], portal_env)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().splitlines()[-1] == (
        "django.db.backends.postgresql portal-db-eu portal portal_app demo-eu-portal-app"
    )

    del portal_env["IFP_PW_PORTAL_APP"]
    result = run(["-c", code], portal_env)
    assert result.returncode != 0
    assert "missing required setting IFP_PW_PORTAL_APP" in result.stderr


def test_the_image_refuses_another_service_name(portal_env):
    portal_env["IFP_SERVICE"] = "some-other-service"
    result = run(["-m", "portal"], portal_env)
    assert result.returncode != 0
    assert "IFP_SERVICE must be portal or portal-migrate" in result.stderr
    assert "Traceback" not in result.stderr


def test_the_django_secret_key_is_read_from_the_key_file(tmp_path, capsys):
    from portal.config import django_secret_key

    (tmp_path / "own").mkdir()
    (tmp_path / "own" / "django-secret.key").write_text("k" * 64 + "\n", encoding="ascii")
    assert django_secret_key(str(tmp_path)) == "k" * 64


def test_without_the_key_file_a_random_key_is_made_and_a_warning_is_logged(tmp_path, capsys):
    from portal.config import django_secret_key

    first = django_secret_key(str(tmp_path))
    second = django_secret_key(str(tmp_path))
    assert len(first) >= 50 and first != second
    assert "portal.django_secret_not_read" in capsys.readouterr().out


# ---------------------------------------------------------------- the migration job


def migrate_env(portal_env, database):
    """The environment of portal-migrate-<cell>: the common variables and the database only."""
    environment = {name: value for name, value in portal_env.items() if name not in ENV}
    environment.update(
        {
            "IFP_CELL": "eu",
            "IFP_REGION": "EU",
            "IFP_SERVICE": "portal-migrate",
            "PORTAL_DB_HOST": "portal-db-eu",
            "PORTAL_DB_NAME": str(database),
            "PORTAL_DB_USER": "portal_owner",
            "PORTAL_DB_ENGINE": "sqlite",
        }
    )
    return environment


def test_the_migration_job_creates_the_tables_and_can_run_again(portal_env, tmp_path):
    database = tmp_path / "portal.sqlite3"
    environment = migrate_env(portal_env, database)

    first = run(["-m", "portal"], environment)
    assert first.returncode == 0, first.stderr
    events = [json.loads(line) for line in first.stdout.splitlines() if line.strip()]
    assert [e["event"] for e in events] == ["portal_migrate.started", "portal_migrate.done"]
    assert events[0]["service"] == "portal-migrate"
    assert events[1]["detail"]["applied"] >= 1

    with sqlite3.connect(database) as db:
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"django_migrations", "django_content_type"} <= tables
    assert not any(name.startswith("auth_") for name in tables)  # no Django users

    second = run(["-m", "portal"], environment)
    assert second.returncode == 0, second.stderr
    events = [json.loads(line) for line in second.stdout.splitlines() if line.strip()]
    assert events[-1]["event"] == "portal_migrate.done"
    assert events[-1]["detail"]["applied"] == 0


def test_the_migration_job_needs_only_the_database_settings(portal_env, tmp_path):
    environment = migrate_env(portal_env, tmp_path / "portal.sqlite3")
    assert "ASK_URL" not in environment and "OIDC_CLIENT_SECRET" not in environment
    assert run(["-m", "portal"], environment).returncode == 0

    del environment["PORTAL_DB_USER"]
    result = run(["-m", "portal"], environment)
    assert result.returncode != 0
    assert "missing required setting PORTAL_DB_USER" in result.stderr


def test_manage_py_migrate_works_too(portal_env, tmp_path):
    environment = migrate_env(portal_env, tmp_path / "portal.sqlite3")
    result = run(["manage.py", "migrate", "--noinput"], environment)
    assert result.returncode == 0, result.stderr


def test_no_migration_is_missing(portal_env, tmp_path):
    # Fails when a model was changed without writing its migration.
    environment = migrate_env(portal_env, tmp_path / "portal.sqlite3")
    result = run(["manage.py", "makemigrations", "--check", "--dry-run"], environment)
    assert result.returncode == 0, result.stdout + result.stderr
