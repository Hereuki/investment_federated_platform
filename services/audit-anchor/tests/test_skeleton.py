"""Skeleton cases of audit-anchor (see TESTPLAN.md)."""

import os
import re
import subprocess
import sys

import pytest

NOT_IMPLEMENTED_MESSAGE = "This service is a skeleton stub. This path is not built yet."

REQUIRED = ['IFP_CELL', 'IFP_REGION', 'IFP_SERVICE', 'ANCHOR_FILE']


def test_healthz_answers_200(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "audit-anchor", "cell": "eu"}


def test_readyz_answers_200(client):
    response = client.get("/readyz")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": {}}


@pytest.mark.parametrize("method,path", [("GET", "/"), ("GET", "/v1/anything"), ("POST", "/v1/anything")])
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
        [sys.executable, "-m", "app"], cwd="/app", env=broken, capture_output=True, text=True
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


def test_the_refusal_text_is_the_one_of_every_stub():
    from ifp_common import stub

    assert NOT_IMPLEMENTED_MESSAGE == stub.NOT_IMPLEMENTED_MESSAGE


def test_a_request_with_a_body_is_answered_and_the_body_is_not_kept(client):
    response = client.request("POST", "/v1/anchors", body=b'{"seq": 1, "hash": "00"}',
                              headers={"Content-Type": "application/json"})
    assert response.status_code == 501
    assert "seq" not in response.text


def test_a_wrong_region_or_log_level_is_named(env, monkeypatch):
    from app.config import load_settings

    monkeypatch.setenv("IFP_REGION", "US")
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert "IFP_REGION" in str(stopped.value)
    monkeypatch.setenv("IFP_REGION", "EU")
    monkeypatch.setenv("IFP_LOG_LEVEL", "loud")
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert "IFP_LOG_LEVEL" in str(stopped.value)


def test_the_service_loads_no_web_framework(env):
    """The reason this stub differs from the others: its memory limit is 32 MiB."""
    code = "import sys, app.main; print(sorted(m for m in ('pydantic', 'fastapi', 'uvicorn', 'starlette', 'http.server') if m in sys.modules))"
    result = subprocess.run([sys.executable, "-c", code], cwd="/app", env=dict(os.environ), capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "[]"


def test_it_stops_with_exit_code_0_when_asked_to(env):
    import signal
    import time

    process = subprocess.Popen([sys.executable, "-m", "app"], cwd="/app", env=dict(os.environ),
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        # The start line is logged after the signal handlers are in place.
        deadline = time.monotonic() + 20
        line = ""
        while "service.started" not in line and time.monotonic() < deadline and process.poll() is None:
            line = process.stdout.readline()
        assert "service.started" in line, process.stderr.read()
        process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=5) == 0
    finally:
        if process.poll() is None:
            process.kill()


def test_bytes_that_are_not_http_get_400_and_an_unknown_method_405(client):
    import socket

    def raw(data: bytes) -> bytes:
        with socket.create_connection(("127.0.0.1", client.port), timeout=5) as connection:
            connection.sendall(data)
            answer = b""
            while chunk := connection.recv(4096):
                answer += chunk
            return answer

    assert raw(b"hello there\r\n\r\n").startswith(b"HTTP/1.1 400 ")
    assert raw(b"BREW /pot HTTP/1.1\r\nHost: x\r\n\r\n").startswith(b"HTTP/1.1 405 ")
    assert b'"validation_failed"' in raw(b"GET nopath HTTP/1.1\r\n\r\n")


def test_head_gets_the_status_and_no_body(client):
    response = client.request("HEAD", "/healthz")
    assert response.status_code == 501 and response.text == ""


def test_a_client_that_goes_away_does_not_stop_the_service(client):
    import socket

    socket.create_connection(("127.0.0.1", client.port), timeout=5).close()
    assert client.get("/healthz").status_code == 200
