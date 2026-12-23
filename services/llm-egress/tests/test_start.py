"""Start, settings and stop of llm-egress (see TESTPLAN.md, cases S1 to S8; S6 is the contract's
test 8)."""

import os
import signal
import socket
import subprocess
import sys
import time

import pytest

REQUIRED = ['IFP_CELL', 'IFP_REGION', 'IFP_SERVICE']


def start(env: dict) -> subprocess.CompletedProcess:
    """python -m app.main as the image starts it, for a broken setting (it must stop at once)."""
    return subprocess.run([sys.executable, "-m", "app.main"], cwd="/app", env=env, capture_output=True, text=True,
                          timeout=30)


@pytest.mark.parametrize("name", REQUIRED)
def test_s1_a_missing_setting_is_named(env, monkeypatch, capsys, name):
    from app.config import load_settings

    monkeypatch.delenv(name)
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert name in str(stopped.value)


def test_s2_a_missing_setting_stops_the_start_with_a_clear_message(env):
    broken = dict(os.environ)
    del broken[REQUIRED[-1]]
    result = start(broken)
    assert result.returncode == 1
    assert "cannot start: missing required setting " + REQUIRED[-1] in result.stderr
    assert "Traceback" not in result.stderr


def test_s3_the_image_refuses_another_service_name(env, monkeypatch, capsys):
    from app.config import load_settings

    monkeypatch.setenv("IFP_SERVICE", "some-other-service")
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert "IFP_SERVICE" in str(stopped.value)


def test_s4_the_settings_have_the_defaults_of_the_contract(env, monkeypatch):
    from app.config import load_settings

    monkeypatch.delenv("EGRESS_ALLOW")
    made = load_settings()
    assert made.egress_allow == "api.anthropic.com:443"
    assert (made.egress_connect_timeout_seconds, made.egress_idle_timeout_seconds, made.egress_max_connections) == (
        10, 300, 32)


@pytest.mark.parametrize("value", ["api.anthropic.com:443", "fake-anthropic:8000", "10.0.0.7:8443"])
def test_s5_one_host_and_port_is_accepted(value):
    from app.config import parse_allow

    host, port = value.rsplit(":", 1)
    assert parse_allow(value) == (host, int(port))


@pytest.mark.parametrize(
    "value",
    [
        "", " ", "api.anthropic.com", "api.anthropic.com:", ":443", "api.anthropic.com:0", "api.anthropic.com:70000",
        "api.anthropic.com:443,example.org:443", "api.anthropic.com:443 example.org:443", "*:443",
        "*.anthropic.com:443", "https://api.anthropic.com:443", "api.anthropic.com:443/v1", "API.anthropic.com:443",
        "api.anthropic.com:https", " api.anthropic.com:443",
    ],
)
def test_s6_a_wrong_egress_allow_stops_the_start_with_exit_code_2(env, value):
    broken = dict(os.environ)
    broken["EGRESS_ALLOW"] = value
    result = start(broken)
    assert result.returncode == 2, (value, result.stderr)
    assert "llm-egress cannot start: EGRESS_ALLOW" in result.stderr and "Traceback" not in result.stderr
    assert '"event": "egress.config_invalid"' in result.stdout


def test_s7_importing_the_module_starts_nothing(env):
    broken = dict(os.environ)
    broken["EGRESS_ALLOW"] = ""
    result = subprocess.run([sys.executable, "-c", "import app.main"], cwd="/app", env=broken, capture_output=True,
                            text=True, timeout=30)
    assert result.returncode == 0 and result.stdout == ""


def test_s8_it_serves_on_port_8000_and_stops_with_exit_code_0_on_sigterm(env):
    process = subprocess.Popen([sys.executable, "-m", "app.main"], cwd="/app", env=dict(os.environ),
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 20
        line = b""
        while time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", 8000), timeout=2) as conn:
                    conn.sendall(b"GET /healthz HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
                    line = conn.makefile("rb").readline()
                    break
            except OSError:
                time.sleep(0.1)
        assert b" 200 " in line
        process.send_signal(signal.SIGTERM)
        out, err = process.communicate(timeout=20)
    finally:
        if process.poll() is None:
            process.kill()
    assert process.returncode == 0, err
    assert '"service.started"' in out and '"service.stopped"' in out and "Traceback" not in err
