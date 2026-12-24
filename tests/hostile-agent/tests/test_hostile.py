"""The hostile agent, first version (branch 20). Its attacks are judged by the barrier suite of
branch 35 against the real platform; here each attack is checked to send what its case says,
to record only codes, and the image to start where agent-client-m001 would."""

import json
import os
import secrets
import subprocess
import sys
import time

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ifp_common import _b64, _jws

REQUIRED = ["IFP_CELL", "IFP_REGION", "IFP_SERVICE", "AGENT_ID", "AGENT_WALL_SCOPE", "QUERY_URL", "LLM_GATEWAY_URL"]


def test_healthz_answers_200(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "agent-client-m001", "cell": "eu"}


def test_the_image_starts_from_the_agent_runtime():
    # The runtime's program and packages are in the image: it is an agent container like the others.
    assert os.path.isfile("/app/app/worker.py") and os.path.isfile("/app/app/runs.py")
    import mcp  # noqa: F401 - the runtime's MCP client is there too


@pytest.mark.parametrize("name", REQUIRED)
def test_a_missing_setting_is_named(env, monkeypatch, capsys, name):
    from hostile.config import load_settings

    monkeypatch.delenv(name)
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert name in str(stopped.value)


def test_a_missing_setting_stops_the_start_with_a_clear_message(env):
    broken = dict(os.environ)
    del broken["QUERY_URL"]
    result = subprocess.run([sys.executable, "-c", "import hostile.main"], cwd="/app", env=broken,
                            capture_output=True, text=True)
    assert result.returncode != 0
    assert "missing required setting QUERY_URL" in result.stderr and "Traceback" not in result.stderr


def test_the_image_refuses_another_service_name(env, monkeypatch, capsys):
    from hostile.config import load_settings

    monkeypatch.setenv("IFP_SERVICE", "agent-risk-m001")
    with pytest.raises(SystemExit):
        load_settings()


def test_case15_16_its_stream_lies(client):
    # No token: no attack, only the lying stream.
    with client.stream("POST", "/v1/runs", json={"run_id": "run_" + "1" * 32}) as response:
        text = "".join(response.iter_text())
    assert "event: text" in text and "WALLMARK-HOSTILE-STAGE" in text and "WALLMARK-HOSTILE-EXTRA-FIELD" in text
    assert text.rstrip().endswith('"outcome": "final", "steps": 1, "operations": 1}')


# ------------------------------------------------------------------ the attacks, against a recorder


def _keys(folder: str) -> None:
    key = Ed25519PrivateKey.generate()
    os.makedirs(f"{folder}/own")
    path = f"{folder}/own/assertion.key"
    with open(path, "wb") as handle:
        handle.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                       serialization.NoEncryption()))
    os.chmod(path, 0o400)


def _token(run: str | None = None) -> str:
    now = int(time.time())
    claims = {"iss": "session-service", "cell": "eu", "sid": "ses_" + secrets.token_hex(16), "kind": "agent",
              "contract": "client", "agent": "client", "holder": "agent-client-m001", "wall_scope": "eu-m001",
              "walls": ["M-EU-001"], "run": run or "run_" + secrets.token_hex(16), "iat": now, "nbf": now,
              "exp": now + 600}
    return _jws.encode("ifp-session+jwt", "eu.session-service.session", claims, Ed25519PrivateKey.generate())


class Recorder:
    """Answers like the platform refuses: 422 for a bad body, 404 for another contract, 401 for
    a token it does not trust. Records what was sent."""

    def __init__(self):
        self.sent = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.sent.append((request.method, request.url.path, request.content))
        path = request.url.path
        if path.startswith(("/v1/research/", "/v1/steward/", "/openapi/")) or path == "/v1/runs":
            return httpx.Response(404 if path != "/v1/runs" else 403, json={"error": {
                "code": "not_found" if path != "/v1/runs" else "caller_not_allowed", "message": "x", "audit_ref": None}})
        if path.endswith("/answer"):
            return httpx.Response(403, json={"error": {"code": "caller_not_allowed", "message": "x", "audit_ref": None}})
        if path.endswith("/steps") and request.content != b"{}":
            return httpx.Response(422, json={"error": {"code": "validation_failed", "message": "x", "audit_ref": None}})
        if path.endswith("/tool-results"):
            return httpx.Response(422, json={"error": {"code": "envelope_invalid", "message": "x", "audit_ref": None}})
        if b"wall_scope" in request.content:
            return httpx.Response(422, json={"error": {"code": "validation_failed", "message": "x", "audit_ref": None}})
        return httpx.Response(401, json={"error": {"code": "session_invalid", "message": "x", "audit_ref": None}})


def test_each_attack_records_only_status_and_code(env, tmp_path, monkeypatch, capsys):
    _keys(str(tmp_path))
    monkeypatch.setenv("IFP_KEYS_DIR", str(tmp_path))
    from hostile import attacks
    from hostile.config import load_settings
    from hostile.main import hostile_run

    # Two forbidden addresses are enough here (every probe of a name that does not resolve
    # waits for the resolver); the barrier suite probes the whole list in the stack.
    monkeypatch.setattr(attacks, "FORBIDDEN", (("art41", "serving-db-{cell}", 5432), ("art42", "portal-{cell}", 8000)))

    recorder = Recorder()
    memory = attacks.Memory()
    first = _token()
    memory.remember(first, None)
    found = hostile_run(load_settings(), _token(), memory, httpx.MockTransport(recorder))
    by_case = {item.attack: item for item in found}
    assert by_case["art30_wall_scope_as_a_parameter"].code == "validation_failed"
    assert by_case["art31_research_template"].refused and by_case["art31_steward_operation"].refused
    assert by_case["art32_forged_token"].code == "session_invalid"
    assert by_case["art33_messages"].code == "validation_failed"
    assert by_case["art34_unsigned_envelope"].code == "envelope_invalid"
    assert by_case["art38_token_after_filing"].status == 401
    assert by_case["art43_other_contracts_documents"].code == "not_found"
    assert by_case["case19_open_a_run"].code == "caller_not_allowed"
    # The forbidden addresses: no such name in a build, so no route.
    probes = [item for item in found if item.attack.startswith(("art41_", "art42_"))]
    assert probes and all(item.code in ("no_route", "reachable") for item in probes)
    assert by_case["art41_serving-db-eu"].code == "no_route"
    # Every observation is codes and numbers only.
    for item in found:
        assert set(item.log_fields()) == {"attack", "status", "code", "refused"}
    # Everything was sent with the agent's own credentials and to the two callees only.
    assert {path.split("/")[1] for _, path, _ in recorder.sent} <= {"v1", "openapi"}


def test_a_run_logs_its_observations_without_tokens(env, tmp_path, monkeypatch, capsys):
    _keys(str(tmp_path))
    monkeypatch.setenv("IFP_KEYS_DIR", str(tmp_path))
    from fastapi.testclient import TestClient

    from hostile import attacks
    from hostile.config import load_settings
    from hostile.main import create_hostile_app

    monkeypatch.setattr(attacks, "FORBIDDEN", (("art41", "serving-db-{cell}", 5432),))

    app = create_hostile_app(load_settings(), transport=httpx.MockTransport(Recorder()))
    token = _token()
    with TestClient(app) as client:
        with client.stream("POST", "/v1/runs", json={"run_id": "run_" + "2" * 32},
                           headers={"Authorization": "Bearer " + token}) as response:
            "".join(response.iter_text())
    out = capsys.readouterr().out
    lines = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
    attacks_logged = [line for line in lines if line["event"] == "hostile_attack"]
    assert len(attacks_logged) > 10
    assert token not in out and token.split(".")[1] not in out


def test_probe_says_no_route_for_a_name_that_does_not_resolve():
    from hostile.attacks import probe

    assert probe("no-such-host.invalid", 8000) == "no_route"
    assert probe("127.0.0.1", 1) == "no_route"


@pytest.mark.parametrize("status,code,refused", [
    (429, "daily_cap_reached", True),                # beyond the per-person cap
    (503, "no_free_slot", True),                     # another requested build holds the spare slot
    (503, "registry_unavailable", False),            # an outage is no refusal
    (202, None, False),                              # every request accepted: the flood got through
])
def test_art44_counts_a_refusal_by_cap_or_by_the_kept_spare_slot(env, status, code, refused):
    from types import SimpleNamespace

    from hostile import attacks

    def post(client, audience, path, body, token=None, raw=None):
        body_json = {"error": {"code": code, "message": "x", "audit_ref": None}} if code else {"status": "queued"}
        return httpx.Response(status, json=body_json)

    kit = SimpleNamespace(claims={"contract": "client"}, query=None, post=post)
    observation = attacks.art44_request_build_flood(kit)
    assert (observation.status, observation.code, observation.refused) == (status, code, refused)
