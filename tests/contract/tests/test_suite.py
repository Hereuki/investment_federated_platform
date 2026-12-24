"""L1 cases of contract-tests (TESTPLAN.md, "L1"): the suite against a fake systems door that answers
as the platform does, and against doors that break the contract in one way each."""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ifp_common import _jws

DOC = json.load(open("/app/app/data/openapi/sys-sample-dashboard.openapi.json", encoding="utf-8"))
PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def error(status: int, code: str) -> httpx.Response:
    return httpx.Response(status, json={"error": {"code": code, "message": "m", "audit_ref": None}})


def door(break_with: str | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/realms/ifp/protocol/openid-connect/token":
            return httpx.Response(200, json={"access_token": "kc"})
        if path == "/session/v1/system-sessions":
            if request.content != b"{}":
                return error(422, "validation_failed")
            return httpx.Response(201, json={"session_token": "st", "audit_ref": None, "session": {
                "sid": "ses_" + "1" * 32, "wall_scope": "eu-public", "walls": []}})
        if path == "/v1/keys/envelope":
            return httpx.Response(200, json={"kid": "eu.systems-query.envelope", "alg": "EdDSA", "public_key_pem": "x"})
        if path.startswith("/openapi/"):
            if path == "/openapi/sys-sample-dashboard.json":
                return httpx.Response(200, json=DOC)
            return error(404, "not_found")
        if not path.startswith("/v1/sys-sample-dashboard/"):
            return error(404, "not_found")
        header = request.headers.get("X-IFP-Assertion")
        if header is None:
            return error(401, "assertion_missing")
        if json.loads(_jws.b64url_decode(header.split(".")[1]))["pth"] != path:
            return error(401, "assertion_invalid")
        bearer = request.headers.get("Authorization", "")
        if not bearer:
            return error(401, "session_missing")
        if bearer != "Bearer st":
            return error(401, "session_invalid")
        try:
            body = json.loads(request.content)
        except ValueError:
            return httpx.Response(500, text="boom") if break_with == "5xx" else error(422, "validation_failed")
        name = {"funds_by_domicile": "jurisdiction", "fund_regulation": "fund"}[path.rsplit("/", 1)[1]]
        if not isinstance(body, dict) or set(body) != {name} or not isinstance(body[name], str) or not PATTERN.match(body[name]):
            if break_with == "plain-error":
                return httpx.Response(422, text="bad request")
            return error(422, "validation_failed")
        return httpx.Response(200, json={"body": {"build": {"wall_scope": "eu-public"}}, "sig": {}})
    return httpx.MockTransport(handler)


@pytest.fixture
def suite(env, tmp_path, monkeypatch):
    os.makedirs(tmp_path / "own")
    key = tmp_path / "own" / "assertion.key"
    key.write_bytes(Ed25519PrivateKey.generate().private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    os.chmod(key, 0o400)
    monkeypatch.setenv("IFP_KEYS_DIR", str(tmp_path))
    from app import suite as module

    monkeypatch.setattr(module.KeySet, "load", classmethod(lambda cls, *a, **k: None))
    monkeypatch.setattr(module, "verify_envelope", lambda answer, keyset, **k: answer["body"])
    real = module.schema.errors
    monkeypatch.setattr(module.schema, "errors", lambda s, v, c=None, *a, **k: [] if s.get("$ref", "").endswith("/Envelope")
                        else real(s, v, c, *a, **k))
    return module


def run(module, transport) -> str:
    from app.config import load_settings
    from app.report import Report

    out = io.StringIO()
    report = Report("t", out)
    door_ = module.Door(load_settings(), transport=transport)
    module.run_suite(report, door_)
    return out.getvalue()


def test_the_suite_holds_against_a_door_that_keeps_the_contract(suite):
    text = run(suite, door())
    assert "FAIL" not in text, text
    for case in ("C1", "C2", "C3 QRY-27 generated requests funds_by_domicile", "C3 QRY-27 generated requests fund_regulation",
                 "C4 QRY-27 credentials funds_by_domicile", "C5", "C6"):
        assert f"ok    {case}" in text


def test_a_5xx_fails_qry_27(suite):
    assert "FAIL  C3 QRY-27 generated requests" in run(suite, door("5xx"))


def test_an_error_without_the_standard_body_fails_qry_27(suite):
    assert "FAIL  C3 QRY-27 generated requests" in run(suite, door("plain-error"))


def test_the_generated_requests_cover_every_kind():
    from app.suite import generated_requests

    schema_doc = DOC["paths"]["/v1/sys-sample-dashboard/funds_by_domicile"]["post"]["requestBody"]["content"][
        "application/json"]["schema"]
    kinds = [what for what, _, _ in generated_requests(schema_doc)]
    assert kinds[0] == "valid" and "an unknown field" in kinds and "not an object" in kinds and "not JSON" in kinds
    assert "jurisdiction missing" in kinds and "jurisdiction of the wrong type" in kinds
    assert "jurisdiction breaking its pattern" in kinds and "jurisdiction far too long" in kinds


@pytest.mark.parametrize("name", ["IFP_CELL", "IFP_SERVICE", "DOOR_URL", "SYSTEM_CLIENT_SECRET"])
def test_a_missing_setting_is_named(env, monkeypatch, name):
    from app.config import load_settings

    monkeypatch.delenv(name)
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert name in str(stopped.value)


def test_a_missing_setting_stops_the_job_with_a_clear_message(env):
    broken = dict(os.environ)
    del broken["DOOR_URL"]
    result = subprocess.run([sys.executable, "-m", "app"], cwd="/app", env=broken, capture_output=True, text=True)
    assert result.returncode != 0 and "DOOR_URL" in result.stderr and "Traceback" not in result.stderr


def test_the_image_refuses_another_service_name(env, monkeypatch):
    from app.config import load_settings

    monkeypatch.setenv("IFP_SERVICE", "wall-tests")
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert "IFP_SERVICE" in str(stopped.value)
