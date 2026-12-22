"""Cases of first-builds at demo depth (see TESTPLAN.md)."""

import http.server
import json
import os
import subprocess
import sys
import threading

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

REQUIRED = ['IFP_CELL', 'IFP_REGION', 'IFP_SERVICE', 'REGISTRY_URL']


@pytest.fixture
def job_env(env, monkeypatch, tmp_path):
    own = tmp_path / "keys" / "own"
    own.mkdir(parents=True)
    key = own / "assertion.key"
    key.write_bytes(Ed25519PrivateKey.generate().private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    key.chmod(0o400)
    monkeypatch.setenv("IFP_KEYS_DIR", str(tmp_path / "keys"))
    monkeypatch.setenv("FIRST_BUILDS_STATUS_FILE", str(tmp_path / "first-builds.json"))
    monkeypatch.setenv("FIRST_BUILDS_POLL_SECONDS", "1")
    return tmp_path / "first-builds.json"


def run_job():
    return subprocess.run([sys.executable, "-m", "app"], cwd="/app", env=dict(os.environ), capture_output=True,
                          text=True, timeout=60)


class _Registry(http.server.BaseHTTPRequestHandler):
    requests: dict = {}
    bodies: list = []

    def log_message(self, *args):
        pass

    def _send(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert self.headers.get("X-IFP-Assertion")
        self.bodies.append(body)
        request_id = "req_" + format(len(self.requests) + 1, "032x")
        live = (body["projection"], body["wall_scope"]) == ("risk", "eu-m001")
        self.requests[request_id] = {"request_id": request_id, "status": "claimed",
                                     "final": "done" if live else "failed", "polls": 0}
        self._send(201, {"request_id": request_id, "status": "queued", "failure_code": None, "refusal_code": None})

    def do_GET(self):
        request = self.requests[self.path.rsplit("/", 1)[-1]]
        request["polls"] += 1
        status = request["final"] if request["polls"] > 1 else "claimed"
        self._send(200, {"request_id": request["request_id"], "status": status, "refusal_code": None,
                         "failure_code": "internal_error" if status == "failed" else None})


def test_the_standing_builds_are_queued_and_followed_until_live_or_failed(job_env, monkeypatch):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Registry)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("REGISTRY_URL", f"http://127.0.0.1:{server.server_address[1]}")
    try:
        result = run_job()
    finally:
        server.shutdown()
    assert result.returncode == 0, result.stderr
    status = json.loads(job_env.read_text(encoding="utf-8"))
    assert list(status) == ["version", "cell", "started_at", "finished_at", "complete", "timed_out", "builds", "summary"]
    assert status["complete"] is True and status["timed_out"] is False
    assert len(status["builds"]) == 8
    risk = [b for b in status["builds"] if b["wall_scope"] == "eu-m001" and b["agent"] == "risk"][0]
    assert risk == {"agent": "risk", "projection": "risk", "scope": "m001", "wall_scope": "eu-m001",
                    "state": "live", "failure_code": None}
    assert status["summary"] == {"total": 8, "live": 1, "failed": 7, "pending": 0}
    first = _Registry.bodies[0]
    assert first["kind"] == "standing" and first["requested_by"] == "service:first-builds"
    assert first["only_if_no_live_build"] is True and first["rebuild_if_older_than_seconds"] == 302400


def test_the_job_exits_0_when_the_registry_never_answers(job_env, monkeypatch):
    monkeypatch.setenv("REGISTRY_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("FIRST_BUILDS_TIMEOUT_SECONDS", "2")
    result = run_job()
    assert result.returncode == 0
    status = json.loads(job_env.read_text(encoding="utf-8"))
    assert status["complete"] is True and status["timed_out"] is True
    assert status["summary"] == {"total": 8, "live": 0, "failed": 0, "pending": 8}


def test_the_job_still_exits_0_when_the_status_file_cannot_be_written(job_env, monkeypatch):
    monkeypatch.setenv("REGISTRY_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("FIRST_BUILDS_TIMEOUT_SECONDS", "1")
    monkeypatch.setenv("FIRST_BUILDS_STATUS_FILE", "/nonexistent/first-builds.json")
    assert run_job().returncode == 0


@pytest.mark.parametrize("name", REQUIRED)
def test_a_missing_setting_is_named(env, monkeypatch, name):
    from app.config import load_settings

    monkeypatch.delenv(name)
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert name in str(stopped.value)
