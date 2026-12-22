"""Skeleton cases of session-service (see TESTPLAN.md)."""

import os
import re
import subprocess
import sys

import pytest

from ifp_common.stub import NOT_IMPLEMENTED_MESSAGE

REQUIRED = ['IFP_CELL', 'IFP_REGION', 'IFP_SERVICE', 'PLATFORM_DB_HOST', 'DB_NAME', 'IFP_PW_SESSION_OWNER', 'IFP_PW_SESSION_APP', 'KEYCLOAK_ISSUER', 'KEYCLOAK_INTERNAL_URL', 'PLATFORM_AUDIENCE', 'OPA_URL', 'AUDIT_URL']


def test_healthz_answers_200(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "session-service", "cell": "eu"}


def test_readyz_names_the_five_checks_and_is_not_ready_alone(client):
    response = client.get("/readyz")
    assert response.status_code == 503
    assert set(response.json()["checks"]) == {"db", "keys", "identity", "policy", "audit"}


@pytest.mark.parametrize("method,path", [
    ("GET", "/"), ("GET", "/v1/anything"), ("POST", "/v1/anything"),
    ("POST", "/v1/steward-sessions"), ("POST", "/v1/system-sessions"), ("POST", "/v1/build-test-sessions"),
    ("POST", "/v1/xregion-sessions"), ("GET", "/v1/approvals"), ("POST", "/v1/approvals"),
])
def test_every_other_path_answers_501_with_the_standard_error_body(client, method, path):
    response = client.request(method, path)
    assert response.status_code == 501
    assert response.json() == {
        "error": {"code": "not_implemented", "message": NOT_IMPLEMENTED_MESSAGE, "audit_ref": None}
    }


def test_the_request_id_is_returned(client):
    made = client.get("/healthz").headers["X-IFP-Request-Id"]
    assert re.fullmatch(r"[0-9a-f]{32}", made)
    given = "0f3b6c1d2e4a49b5a7c8d9e0f1a2b3c4"
    assert client.get("/v1/anything", headers={"X-IFP-Request-Id": given}).headers["X-IFP-Request-Id"] == given


@pytest.mark.parametrize("name", REQUIRED)
def test_a_missing_setting_is_named(env, monkeypatch, capsys, name):
    from app.config import load_settings

    monkeypatch.delenv(name)
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert name in str(stopped.value)


def test_a_missing_setting_stops_the_start_with_a_clear_message(env):
    broken = dict(os.environ)
    del broken[REQUIRED[-1]]
    result = subprocess.run(
        [sys.executable, "-c", "import app.main"], cwd="/app", env=broken, capture_output=True, text=True
    )
    assert result.returncode != 0
    assert "cannot start: missing required setting " + REQUIRED[-1] in result.stderr
    assert "Traceback" not in result.stderr


def test_the_image_refuses_another_service_name(env, monkeypatch, capsys):
    from app.config import load_settings

    monkeypatch.setenv("IFP_SERVICE", "some-other-service")
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert "IFP_SERVICE" in str(stopped.value)


def test_secrets_are_not_printed(env):
    from app.config import load_settings

    settings = load_settings()
    assert env["IFP_PW_SESSION_OWNER"] not in repr(settings)
